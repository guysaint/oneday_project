# app_gradio.py
import json
from pathlib import Path
from datetime import datetime
import gradio as gr
import pandas as pd
import matplotlib.pyplot as plt

from llm_helper import (
    extract_json_ollama, prune_extra_keys, ensure_required_fields,
    normalize_result, rebias_intent, validate_json
)
import platform
from matplotlib import font_manager as fm
import matplotlib

def setup_korean_font():
    """시스템별로 사용 가능한 한글 폰트를 자동 선택."""
    try:
        system = platform.system()
        candidates = []
        if system == "Windows":
            candidates = ["Malgun Gothic", "맑은 고딕"]
        elif system == "Darwin":  # macOS
            candidates = ["AppleGothic"]
        else:  # Linux 등
            candidates = ["NanumGothic", "Noto Sans CJK KR", "Noto Sans KR"]

        available = {f.name for f in fm.fontManager.ttflist}
        for name in candidates:
            if name in available:
                matplotlib.rcParams["font.family"] = name
                break
        # 마이너스 기호 깨짐 방지
        matplotlib.rcParams["axes.unicode_minus"] = False
    except Exception:
        # 폰트가 하나도 없으면 기본 폰트(영문)로 진행
        pass

# <<< 파일 상단 어딘가에서 1회 호출 >>>
setup_korean_font()
# -------------------------------------------------------------------
# 공용 경로/유틸
# -------------------------------------------------------------------
LOG_PATH = Path("data/logs.jsonl")           # ← Path로 고정
LOG_PATH.parent.mkdir(parents=True, exist_ok=True)

def now_iso() -> str:
    return datetime.now().astimezone().isoformat()

# -------------------------------------------------------------------
# 로그 → DF 로딩 & 차트 함수
# -------------------------------------------------------------------
def load_logs_df() -> pd.DataFrame:
    if not LOG_PATH.exists():
        return pd.DataFrame(columns=["ts","intent","confidence","product","quantity","valid","date"])
    rows = []
    with LOG_PATH.open(encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            d = json.loads(line)
            res = d.get("result", {}) or {}
            fields = res.get("fields", {}) or {}
            rows.append({
                "ts": d.get("ts"),
                "intent": res.get("intent"),
                "confidence": res.get("confidence"),
                "product": fields.get("product"),
                "quantity": fields.get("quantity"),
                "valid": d.get("valid", True),
            })
    df = pd.DataFrame(rows)
    if df.empty:
        df["date"] = pd.to_datetime([]).date
        return df
    df["date"] = pd.to_datetime(df["ts"]).dt.date
    # 수량은 숫자로 강제 (None/문자 → NaN → 0)
    df["quantity"] = pd.to_numeric(df["quantity"], errors="coerce").fillna(0).astype(int)
    return df

def plot_intent_pie(df: pd.DataFrame):
    fig = plt.figure()
    if df.empty:
        plt.title("데이터가 아직 없어요")
        return fig
    counts = df["intent"].value_counts()
    # 색상 지정하지 않음(기본 팔레트 사용)
    plt.pie(counts.values, labels=counts.index, autopct="%1.1f%%", startangle=90)
    plt.title("의도 분포 (원형)")
    plt.tight_layout()
    return fig

def plot_daily_trend(df: pd.DataFrame, window_days: int | None = None):
    fig = plt.figure()
    if df.empty:
        plt.title("데이터가 아직 없어요")
        return fig
    dff = df.copy()
    if window_days:
        cutoff = pd.Timestamp.today().date() - pd.Timedelta(days=window_days-1)
        dff = dff[dff["date"] >= cutoff]
    if dff.empty:
        plt.title("선택 기간에 데이터가 없어요")
        return fig
    piv = dff.pivot_table(index="date", columns="intent", values="ts", aggfunc="count").fillna(0.0)
    piv.sort_index(inplace=True)
    for col in piv.columns:
        plt.plot(piv.index.astype(str), piv[col], marker="o", label=col)
    plt.title("일자별 의도 추세")
    plt.xlabel("날짜"); plt.ylabel("건수")
    plt.xticks(rotation=45); plt.legend()
    plt.tight_layout()
    return fig

def plot_top_products(df: pd.DataFrame, topn: int = 10):
    fig = plt.figure()
    if df.empty:
        plt.title("데이터가 아직 없어요")
        return fig
    dfo = df[(df["intent"] == "order") & df["product"].notna()]
    if dfo.empty:
        plt.title("주문 데이터가 아직 없어요")
        return fig
    s = dfo.groupby("product")["quantity"].sum().sort_values(ascending=False).head(topn)
    plt.bar(s.index, s.values)
    plt.title("주문 수량 TOP N")
    plt.xticks(rotation=45, ha="right")
    plt.tight_layout()
    return fig

def refresh_dashboard(period: str):
    df = load_logs_df()
    window = None if period == "전체" else int(period)
    return (plot_intent_pie(df),
            plot_daily_trend(df, window),
            plot_top_products(df))

# -------------------------------------------------------------------
# 분류 + 로그 저장
# -------------------------------------------------------------------
def classify_and_log(text: str, save_log: bool):
    if not text.strip():
        return "입력 없음", "", False, ""
    j = extract_json_ollama(text)
    if not j:
        return "LLM JSON 실패", "", False, ""
    j = prune_extra_keys(j)
    j = ensure_required_fields(j)
    j = normalize_result(j)
    j = rebias_intent(j, text)
    ok, errs = validate_json(j)
    if save_log:
        LOG_PATH.write_text("", encoding="utf-8") if not LOG_PATH.exists() else None
        with LOG_PATH.open("a", encoding="utf-8") as f:
            f.write(json.dumps({"ts": now_iso(), "input": text, "result": j,
                                "valid": ok, "errors": errs}, ensure_ascii=False) + "\n")
    label = f"intent={j['intent']} | conf={j['confidence']:.2f} | valid={ok}"
    details = json.dumps(j, ensure_ascii=False, indent=2)
    errtxt = "\n".join(errs) if not ok else ""
    return label, details, ok, errtxt

# -------------------------------------------------------------------
# Gradio UI
# -------------------------------------------------------------------
with gr.Blocks(title="의견·의도 분류기") as demo:
    gr.Markdown("### 의견 → 의도 분류 + JSON 추출 (로컬 LLM)")

    with gr.Tabs():
        # --- 분류 탭 ---
        with gr.Tab("분류"):
            with gr.Row():
                inp = gr.Textbox(label="의견 입력", lines=3, placeholder="예) 매일우유 1L 다섯 개 내일 부탁드립니다.")
            with gr.Row():
                save = gr.Checkbox(label="로그 저장(data/logs.jsonl)", value=True)
                btn = gr.Button("분류 실행")
            out_label = gr.Label(label="요약")
            out_json = gr.Code(label="JSON", language="json")
            out_ok = gr.Checkbox(label="VALID (스키마 통과)", interactive=False)
            out_errs = gr.Textbox(label="검증 에러", lines=3)
            btn.click(classify_and_log, [inp, save], [out_label, out_json, out_ok, out_errs])

        # --- 대시보드 탭 ---
        with gr.Tab("대시보드"):
            gr.Markdown("#### 로그 기반 시각화 (data/logs.jsonl)")
            with gr.Row():
                period = gr.Dropdown(choices=["7","30","전체"], value="7", label="기간(일)")
                btn_refresh = gr.Button("새로고침")
            plot1 = gr.Plot(label="의도 분포")
            plot2 = gr.Plot(label="일자별 의도 추세")
            plot3 = gr.Plot(label="주문 수량 TOP N")
            btn_refresh.click(refresh_dashboard, [period], [plot1, plot2, plot3])

            # --- 자동 갱신(5초마다) ---
            try:
                timer = gr.Timer(5.0)  # 5초 간격
                timer.tick(refresh_dashboard, inputs=[period], outputs=[plot1, plot2, plot3])
            except Exception:
                # Gradio 버전에 Timer가 없으면, 페이지 로드시 주기적 갱신으로 대체
                demo.load(refresh_dashboard, inputs=[period], outputs=[plot1, plot2, plot3], every=5)

if __name__ == "__main__":
    #demo.queue()
    #demo.launch(server_port=7860, inbrowser=True, share=True)
     demo.launch(share=True, inbrowser=True, server_name="0.0.0.0")
