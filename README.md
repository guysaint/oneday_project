
# 의도 분류 Gradio 앱

의견(자연어)을 입력하면 로컬 LLM이 JSON을 추출·정규화하고, 로그를 기반으로 대시보드(의도 분포, 일별 추세, 상위 상품)를 시각화하는 간단한 데모입니다.

> 메인 엔트리: `app_gradio.py`

---

## ✨ 주요 기능

* **의견 → JSON 추출**: `llm_helper.py`를 통해 의도(`intent`), 신뢰도(`confidence`), 필드(`product`, `quantity`)를 파싱
* **스키마 검증**: 필수 필드 보정/검증 결과를 UI로 즉시 표시
* **로그 적재**: `data/logs.jsonl` 에 입력/결과를 JSON Lines 형식으로 저장
* **대시보드**: 원형 차트(의도 분포), 일자별 추세, 상품 TOP N 막대 그래프
* **한글 폰트 자동 설정**: OS별 가용 폰트를 탐지하여 Matplotlib에 적용
* **자동 새로고침**: 5초 간격(`gr.Timer`)으로 대시보드 갱신(버전에 따라 `demo.load(..., every=5)`로 대체)

---

## 🧱 요구 사항

* Python 3.9+
* 라이브러리: `gradio`, `pandas`, `matplotlib`
* (선택) Linux에서 한글폰트: `NanumGothic` 또는 `Noto Sans KR` 등

```bash
pip install -U gradio pandas matplotlib
```

> **LLM 연동**은 `llm_helper.py` 내부에서 처리합니다(자세한 내용은 아래 참조).

---

## 📦 프로젝트 구조

```
.
├─ app_gradio.py          # Gradio UI 및 플로우(이 저장소의 메인)
├─ llm_helper.py          # LLM 연동/전처리/검증 유틸 (사용자 환경에 맞게 구현 필요)
└─ data/
   └─ logs.jsonl          # JSON Lines 로그(자동 생성)
```

---

## 🚀 실행 방법

### 로컬 실행

```bash
python app_gradio.py
```

* 기본적으로 브라우저가 열리며, `share=True`가 켜져 있으면 gradio.live 공유 URL이 표시될 수 있습니다.
* 방화벽/VPN/프록시 환경에서는 공유 URL이 생성되지 않을 수 있습니다(트러블슈팅 항목 참고).

### Hugging Face Spaces 배포-현재 실행 불가능(Gugging Face에서 모델 불러오기 실패)

1. Space를 **Gradio** 타입으로 생성하고 저장소를 업로드합니다.
2. `app_gradio.py`의 마지막 런처를 아래처럼 바꾸는 것을 권장합니다.

```python
if __name__ == "__main__":
    demo.launch(server_name="0.0.0.0")  # Spaces에선 share=True 불필요
```

3. 배포 후 Space의 고유 URL이 곧 공개 링크입니다.

---

## 🧩 UI 사용법

### 1) 분류 탭

* **의견 입력**: 자연어 텍스트 입력(예: `매일우유 1L 다섯 개 내일 부탁드립니다.`)
* **로그 저장** 체크: 결과를 `data/logs.jsonl`에 적재
* **분류 실행**: 요약(label), JSON, 스키마 통과 여부(VALID), 검증 에러 노출

### 2) 대시보드 탭

* **기간 드롭다운**: 최근 7/30일 또는 전체 집계
* **새로고침** 버튼 / 5초 자동 갱신
* 그래프

  * **의도 분포(원형)**
  * **일자별 의도 추세(선)**
  * **주문 수량 TOP N(막대)**

---

## 🗃️ 로그 포맷(JSON Lines)

`data/logs.jsonl`에 한 줄당 하나의 JSON이 저장됩니다.

예시:

```json
{
  "ts": "2025-09-03T10:23:45.123+09:00",
  "input": "매일우유 1L 다섯 개 내일 부탁드립니다.",
  "result": {
    "intent": "order",
    "confidence": 0.92,
    "fields": {
      "product": "매일우유 1L",
      "quantity": 5
    }
  },
  "valid": true,
  "errors": []
}
```

> 대시보드는 이 로그를 DataFrame으로 변환해 집계합니다. 수량은 숫자로 강제 변환(`NaN→0, int`)되며 `date` 컬럼은 `ts`에서 파생됩니다.

---

## 🤖 `llm_helper.py`에 기대하는 인터페이스

아래 함수들이 `app_gradio.py`에서 임포트됩니다. 사용자 환경(로컬 LLM/Ollama/HF Inference 등)에 맞게 구현해 주세요.

* `extract_json_ollama(text: str) -> dict | None`

  * 입력 텍스트를 LLM에 전달해 JSON 객체를 추출합니다.
* `prune_extra_keys(j: dict) -> dict`

  * 정의되지 않은 불필요 키 제거
* `ensure_required_fields(j: dict) -> dict`

  * 누락된 필수 필드 보정(기본값 등)
* `normalize_result(j: dict) -> dict`

  * 값 표준화(의도 라벨 케이스 통일, 타입 캐스팅 등)
* `rebias_intent(j: dict, raw_text: str) -> dict`

  * 추가 규칙/휴리스틱으로 의도 리바이어스
* `validate_json(j: dict) -> tuple[bool, list[str]]`

  * 스키마 검증 결과(통과 여부, 에러 목록)

### 최소 JSON 스키마(예시)

```json
{
  "intent": "order",
  "confidence": 0.0,
  "fields": {"product": null, "quantity": null}
}
```

* `intent`: 문자열(예: `order`, `cancel`, `inquiry` 등 자유롭게 정의)
* `confidence`: 0.0 \~ 1.0
* `fields.product`: 문자열 또는 null
* `fields.quantity`: 정수 또는 null

---

## 🖼️ 한글 폰트

* OS별 후보를 자동으로 탐지해 `matplotlib.rcParams["font.family"]`에 적용합니다.

  * **Windows**: `Malgun Gothic(맑은 고딕)`
  * **macOS**: `AppleGothic`
  * **Linux**: `NanumGothic`, `Noto Sans CJK KR`, `Noto Sans KR`
* 마이너스 기호 깨짐 방지: `axes.unicode_minus = False`
* Linux에서 글자가 □ 로 나온다면 한글 폰트를 설치해 주세요.

---

## 🛠️ 개발 팁

* **의도 라벨/필드 확장**: `llm_helper.py`와 대시보드 집계(피벗)만 일치하면 쉽게 확장 가능
* **로그 위치 변경**: 상단 상수 `LOG_PATH = Path("data/logs.jsonl")`를 환경/인자화해 운영 경로로 전환 가능
* **성능/비용**: 로컬 LLM 사용 시 속도, 모델 용량을 환경에 맞게 선택

---

## ❗ 트러블슈팅

* **공유 링크가 생성되지 않음(로컬)**: 방화벽/VPN/프록시가 gradio.live 터널을 막을 수 있습니다. `gradio`를 최신화하고, 필요 시 ngrok/Cloudflare Tunnel 등 외부 터널 사용을 고려하세요.
* **Spaces에서 공유 링크?**: Spaces 고유 URL이 공개 링크입니다. `share=True`는 필요하지 않습니다.
* **대시보드가 빈 그래프**: 로그가 없거나, 기간 필터에 데이터가 없을 때입니다. 입력 후 `로그 저장` 켠 상태로 실행하세요.
* **한글 깨짐**: Linux에 한글 폰트를 설치하고 앱을 재시작하세요.
* **`gr.Timer`가 없음**: 사용하는 Gradio 버전에 따라 `Timer` 지원이 없을 수 있어 예외 처리로 `demo.load(..., every=5)`가 자동 대체됩니다.

---

## 🔐 주의(개인정보)

* `data/logs.jsonl`에는 사용자가 입력한 원문이 저장됩니다. 개인정보/민감정보가 포함될 수 있으니 저장·배포 시 정책을 준수하세요.

---

## 🧪 예시 프롬프트

```
매일우유 1L 다섯 개 내일 부탁드립니다.
이번 달 초코우유 판매량 추이가 어떤가요?
주문을 취소하고 싶어요. 어제 요청한 것 말입니다.
```

---


