# llm_helper.py
import os, json, re
from datetime import datetime, timedelta
from jsonschema import Draft7Validator

# --------------------
# 백엔드 설정
# --------------------
BACKEND      = os.getenv("LLM_BACKEND", "hf")  # "hf" or "ollama"
HF_MODEL_ID  = os.getenv("HF_MODEL_ID", "Qwen/Qwen2.5-7B-Instruct")
HF_TOKEN     = os.getenv("HF_TOKEN")           # Space Secrets에 저장
OLLAMA_URL   = os.getenv("OLLAMA_URL", "http://localhost:11434/api/generate")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "llama3:8b")

# --------------------
# 공통 프롬프트 빌더
# --------------------
def build_prompt(text: str) -> str:
    today = datetime.now().date().isoformat()
    return f"""
너는 의도 분류 및 구조화 도우미다. 아래 스키마에 맞는 JSON '한 개'만 출력한다.
- 스키마 외 텍스트/코드블록/추가 프로퍼티 금지. 모든 필드는 반드시 포함. 값이 없으면 null.
- notes는 한국어 1문장(8~30자). 빈 문자열 금지.
- 날짜는 today/내일 등 상대표현 금지. YYYY-MM-DD만.
- 한글 수량(예 '다섯 개')은 정수로 변환.
- 의도 우선순위: complaint > order > inquiry > praise > other.
- '환불/교환/반품/불만/클레임/상했/파손/누락/부족/지연/터져' 등은 complaint.
- '연락/통화/전화/콜백/답장'만 있고 상품·수량·납품요청이 없으면 other.
- 주문이 아닌 경우 order_date는 null.
- 추정 금지: 문장에 명시되지 않은 수량/날짜/연락처는 null.
- 오늘은 {today} (KST) 이다.

의도 후보: ["order","inquiry","complaint","praise","other"]
스키마:
{{
  "schema_version": "1.0",
  "intent": "<의도 후보 중 1개>",
  "confidence": <0.0~1.0>,
  "fields": {{
    "product": "<상품명 또는 null>",
    "quantity": "<정수 또는 null>",
    "order_date": "<YYYY-MM-DD 또는 null>",
    "contact": "<연락처 또는 null>"
  }},
  "notes": "<한국어 1문장>"
}}

문장: "{text}"
JSON만 출력:
""".strip()

# --------------------
# HF Inference API 백엔드
# --------------------
def extract_json_hf(text: str) -> dict | None:
    from huggingface_hub import InferenceClient
    client = InferenceClient(model=HF_MODEL_ID, token=HF_TOKEN)
    prompt = build_prompt(text)
    # text_generation으로 JSON만 받도록 강하게 프롬프트
    out = client.text_generation(prompt, max_new_tokens=512, temperature=0.1)
    # JSON만 추출(방어적)
    s = out.strip()
    if "```" in s:
        s = s.split("```json")[-1].split("```")[0].strip()
    # 가장 바깥 { ... } 덩어리 추출
    m = re.search(r"\{.*\}", s, re.S)
    if not m:
        return None
    try:
        return json.loads(m.group(0))
    except Exception:
        return None

# --------------------
# Ollama 백엔드(로컬)
# --------------------
import requests
def extract_json_ollama(text: str) -> dict | None:
    prompt = build_prompt(text)
    r = requests.post(
        OLLAMA_URL,
        json={"model": OLLAMA_MODEL, "prompt": prompt, "stream": False, "format": "json"},
        timeout=60
    )
    r.raise_for_status()
    data = r.json()
    try:
        return json.loads(data["response"])
    except Exception:
        return None

# --------------------
# 통합 엔트리포인트
# --------------------
def extract_json(text: str) -> dict | None:
    if BACKEND.lower() == "ollama":
        return extract_json_ollama(text)
    return extract_json_hf(text)

# --------------------
# 후처리/검증 (이전 그대로)
# --------------------
ALLOWED_ROOT   = {"schema_version","intent","confidence","fields","notes"}
ALLOWED_FIELDS = {"product","quantity","order_date","contact"}
REQUIRED_FIELDS = ["product","quantity","order_date","contact"]

def prune_extra_keys(j: dict) -> dict:
    j = {k: v for k, v in j.items() if k in ALLOWED_ROOT}
    if isinstance(j.get("fields"), dict):
        j["fields"] = {k: v for k, v in j["fields"].items() if k in ALLOWED_FIELDS}
    return j

def ensure_required_fields(j: dict) -> dict:
    j.setdefault("fields", {})
    for k in REQUIRED_FIELDS:
        j["fields"].setdefault(k, None)
    return j

PHONE_RE = re.compile(r'(?:\+82[-\s]?)?0\d{1,2}[-\s]?\d{3,4}[-\s]?\d{4}')
EMAIL_RE = re.compile(r'[\w\.-]+@[\w\.-]+\.\w+')

def normalize_result(j: dict, today=None) -> dict:
    today = today or datetime.now().date()
    od = (j.get("fields") or {}).get("order_date")
    if isinstance(od, str):
        s = od.strip().lower()
        if s in {"today","오늘"}:
            j["fields"]["order_date"] = today.isoformat()
        elif s in {"tomorrow","내일"}:
            j["fields"]["order_date"] = (today + timedelta(days=1)).isoformat()
        else:
            try:
                datetime.strptime(s, "%Y-%m-%d")
            except Exception:
                j["fields"]["order_date"] = None
    c = (j.get("fields") or {}).get("contact")
    if c and not (PHONE_RE.search(str(c)) or EMAIL_RE.search(str(c))):
        j["fields"]["contact"] = None
    if j.get("intent") != "order" and "fields" in j:
        j["fields"]["order_date"] = None
    notes = (j.get("notes") or "").strip()
    if not any('\uac00' <= ch <= '\ud7a3' for ch in notes):
        fallback = {
            "order": "정중한 요청과 수량으로 주문으로 판단",
            "inquiry": "정보 요청 표현이 있어 문의로 판단",
            "complaint": "환불/불량 표현으로 불만으로 판단",
            "praise": "긍정/감사 표현으로 칭찬으로 판단",
            "other": "연락/기타 요청으로 기타로 판단"
        }
        j["notes"] = fallback.get(j.get("intent","other"), "의도가 모호하여 기타로 판단")
    return j

def _has_kr(s: str) -> bool:
    return any('\uac00' <= ch <= '\ud7a3' for ch in s)

def rebias_intent(j: dict, original_text: str) -> dict:
    txt = original_text.replace(" ","")
    UNITS = ["개","박스","입","병","팩","캔","봉","포","세트"]
    KNUMS = ["한","두","세","네","다섯","여섯","일곱","여덟","아홉","열"]
    def has_explicit_qty(t: str) -> bool:
        return (any(u in t for u in UNITS)
                and (any(ch.isdigit() for ch in t) or any(k in t for k in KNUMS)))

    COMPLAINT_CUES = ["환불","교환","반품","불만","클레임","상했","상함","변질",
                      "곰팡","파손","깨짐","샜","샐","누락","부족","지연","늦었",
                      "터지","터져","터졌","터짐","오염","훼손"]
    if any(c in txt for c in COMPLAINT_CUES):
        j["intent"] = "complaint"
        if not has_explicit_qty(txt) and "fields" in j:
            j["fields"]["quantity"] = None
        if "fields" in j:
            j["fields"]["order_date"] = None
        if not _has_kr(j.get("notes","")):
            j["notes"] = "불량/환불 관련 표현으로 불만으로 판단"
        return j

    CONTACT_CUES = ["연락","통화","전화","콜백","답장","카톡주세요"]
    product_present = (j.get("fields") or {}).get("product") not in (None, "", "null")
    if any(c in txt for c in CONTACT_CUES) and not product_present and not has_explicit_qty(txt):
        j["intent"] = "other"
        if "fields" in j:
            j["fields"]["quantity"] = None
            j["fields"]["order_date"] = None
        if not _has_kr(j.get("notes","")):
            j["notes"] = "연락/통화 요청으로 기타로 판단"
        return j

    REQUEST_CUES = ["주세요","주십시오","부탁","보내주","가져다주","출고해",
                    "납품해","넣어주","가능할까요","필요합니다","필요해요","주문"]
    if j.get("intent") != "order":
        if any(c in txt for c in REQUEST_CUES) and (product_present or has_explicit_qty(txt)):
            j["intent"] = "order"
            if not _has_kr(j.get("notes","")):
                j["notes"] = "주문/납품 요청과 수량/상품으로 주문으로 판단"
    return j

SCHEMA = {
  "type": "object",
  "properties": {
    "schema_version": {"const": "1.0"},
    "intent": {"enum": ["order","inquiry","complaint","praise","other"]},
    "confidence": {"type": "number", "minimum": 0, "maximum": 1},
    "fields": {
      "type": "object",
      "properties": {
        "product": {"type": ["string","null"]},
        "quantity": {"type": ["integer","null"]},
        "order_date": {"type": ["string","null"]},
        "contact": {"type": ["string","null"]}
      },
      "required": ["product","quantity","order_date","contact"],
      "additionalProperties": False
    },
    "notes": {"type": "string", "minLength": 5}
  },
  "required": ["schema_version","intent","confidence","fields","notes"],
  "additionalProperties": False
}
VALIDATOR = Draft7Validator(SCHEMA)

def validate_json(j: dict):
    errs = [e.message for e in VALIDATOR.iter_errors(j)]
    return (len(errs) == 0, errs)
