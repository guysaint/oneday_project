# llm_helper.py
import requests, json
from datetime import datetime, timedelta
from jsonschema import Draft7Validator
import re
PHONE_RE = re.compile(r'(?:\+82[-\s]?)?0\d{1,2}[-\s]?\d{3,4}[-\s]?\d{4}')
EMAIL_RE = re.compile(r'[\w\.-]+@[\w\.-]+\.\w+')

OLLAMA_URL = "http://localhost:11434/api/generate"
MODEL_NAME = "llama3:8b"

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
    """스키마 검증: (ok, [에러메시지...])"""
    errs = [e.message for e in VALIDATOR.iter_errors(j)]
    return (len(errs) == 0, errs)


# 허용 키만 남기기
ALLOWED_ROOT = {"schema_version","intent","confidence","fields","notes"}
ALLOWED_FIELDS = {"product","quantity","order_date","contact"}

def prune_extra_keys(j: dict) -> dict:
    j = {k: v for k, v in j.items() if k in ALLOWED_ROOT}
    if isinstance(j.get("fields"), dict):
        j["fields"] = {k: v for k, v in j["fields"].items() if k in ALLOWED_FIELDS}
    return j

def rebias_intent(j: dict, original_text: str) -> dict:
    txt = original_text.replace(" ", "")

    # 수량이 '명시적'인지 간단 판정 (숫자/한글수 + 단위 동시 등장)
    UNITS = ["개","박스","입","병","팩","캔","봉","포","세트"]
    KNUMS = ["한","두","세","네","다섯","여섯","일곱","여덟","아홉","열"]
    def has_explicit_qty(t: str) -> bool:
        return (any(u in t for u in UNITS)
                and (any(ch.isdigit() for ch in t) or any(k in t for k in KNUMS)))

    # 1) 컴플레인 신호 (우선순위 최고)
    COMPLAINT_CUES = [
        "환불","교환","반품","불만","클레임",
        "상했","상함","변질","곰팡","파손","깨짐",
        "샜","샐","누락","부족","지연","늦었",
        "터지","터져","터졌","터짐","오염","훼손"
    ]
    if any(c in txt for c in COMPLAINT_CUES):
        j["intent"] = "complaint"
        # 문장에 수량/납품일이 '명시'되지 않았다면 추정값 제거
        if not has_explicit_qty(txt):
            if "fields" in j:
                j["fields"]["quantity"] = None
        if "fields" in j:
            j["fields"]["order_date"] = None
        if not j.get("notes") or not any('\uac00' <= ch <= '\ud7a3' for ch in j["notes"]):
            j["notes"] = "불량/환불 관련 표현으로 불만으로 판단"
        return j

    # 2) 연락/통화만 요청 → other
    CONTACT_CUES = ["연락","통화","전화","콜백","답장","카톡주세요"]
    product_present = (j.get("fields") or {}).get("product") not in (None, "", "null")
    if (any(c in txt for c in CONTACT_CUES)
        and not product_present
        and not has_explicit_qty(txt)):
        j["intent"] = "other"
        if "fields" in j:
            j["fields"]["quantity"] = None
            j["fields"]["order_date"] = None
        if not j.get("notes") or not any('\uac00' <= ch <= '\ud7a3' for ch in j["notes"]):
            j["notes"] = "연락/통화 요청으로 기타로 판단"
        return j

    # 3) 주문 신호: '정중 요청 어미/표현'이 있을 때만 order
    REQUEST_CUES = ["주세요","주십시오","부탁","보내주","가져다주","출고해","납품해",
                    "넣어주","가능할까요","필요합니다","필요해요","주문"]
    if j.get("intent") != "order":
        if any(c in txt for c in REQUEST_CUES) and (product_present or has_explicit_qty(txt)):
            j["intent"] = "order"
            if not j.get("notes") or not any('\uac00' <= ch <= '\ud7a3' for ch in j["notes"]):
                j["notes"] = "정중한 요청과 수량/상품으로 주문으로 판단"
    return j




def extract_json_ollama(text: str) -> dict | None:
    prompt = f"""
너는 의도 분류 및 구조화 도우미다. 아래 스키마에 맞는 JSON '한 개'만 출력하라.
스키마 외 텍스트 금지. 숫자는 숫자로. 한글 수량(예: '다섯 개')은 정수로 변환.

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
  "notes": "<빈 문자열 금지, 간단 근거 1문장(8~30자)>"
}}

오늘은 {datetime.now().date().isoformat()} (KST) 이다.
문장: "{text}"
JSON만 출력:
""".strip()

    r = requests.post(
        OLLAMA_URL,
        json={"model": MODEL_NAME, "prompt": prompt, "stream": False, "format": "json"},
        timeout=60
    )
    r.raise_for_status()
    data = r.json()
    try:
        return json.loads(data["response"])
    except Exception:
        return None

def normalize_result(j: dict, today=None) -> dict:
    today = today or datetime.now().date()

    # order_date 정규화
    od = (j.get("fields") or {}).get("order_date")
    if isinstance(od, str):
        s = od.strip().lower()
        if s in {"today", "오늘"}:
            j["fields"]["order_date"] = today.isoformat()
        elif s in {"tomorrow", "내일"}:
            j["fields"]["order_date"] = (today + timedelta(days=1)).isoformat()
        elif s == "모레":
            j["fields"]["order_date"] = (today + timedelta(days=2)).isoformat()
        else:
            try:
                datetime.strptime(s, "%Y-%m-%d")
            except Exception:
                j["fields"]["order_date"] = None

    # notes 비었으면 기본값
    notes = j.get("notes")
    if not notes or not str(notes).strip():
        intent = j.get("intent", "other")
        defaults = {
            "order": "수량·상품이 명시되어 주문 의도 분명함",
            "inquiry": "정보 요청 표현으로 문의 성격",
            "complaint": "문제 제기·환불 요청 등 불만 표현",
            "praise": "감사/긍정 표현으로 칭찬 분류",
            "other": "의도가 모호하여 기타로 분류"
        }
        j["notes"] = defaults.get(intent, "의도가 모호하여 기타로 분류")
    # contact 검증: 명시적 전화/이메일만 인정, 아니면 null
    c = (j.get("fields") or {}).get("contact")
    if c:
        s = str(c)
        if not (PHONE_RE.search(s) or EMAIL_RE.search(s)):
            j["fields"]["contact"] = None
    # (추가) 주문이 아니면 날짜는 의미 없으니 비움
    if j.get("intent") != "order" and "fields" in j:
        j["fields"]["order_date"] = None
    return j
    
    

# llm_helper.py 상단 유틸들 근처에 추가
REQUIRED_FIELDS = ["product","quantity","order_date","contact"]

def ensure_required_fields(j: dict) -> dict:
    j.setdefault("fields", {})
    for k in REQUIRED_FIELDS:
        j["fields"].setdefault(k, None)
    return j

def ensure_korean_notes(j: dict) -> dict:
    notes = (j.get("notes") or "").strip()
    has_kr = any('\uac00' <= ch <= '\ud7a3' for ch in notes)
    if not has_kr:
        fallback = {
            "order": "정중한 요청과 수량으로 주문으로 판단",
            "inquiry": "정보 요청 표현이 있어 문의로 판단",
            "complaint": "문제 제기가 있어 불만으로 판단",
            "praise": "감사·칭찬 표현으로 칭찬으로 판단",
            "other": "의도가 모호하여 기타로 판단"
        }
        j["notes"] = fallback.get(j.get("intent","other"), "의도가 모호하여 기타로 판단")
    return j


if __name__ == "__main__":
    #text = "우유가 상했어요 환불해주세요."
    text = "사장님 지금 발주 가능한가요?"
    #text = "배달에 문제가 있었는데 잘 대처해주셔서 감사합니다."
    #text = "지금 통화가 힘들어요 이따가 연락드려도 될까요?"
    #text = "담당자분 통화 가능하실 때 연락 주세요."
    j = extract_json_ollama(text)
    j = normalize_result(j)
    j = ensure_korean_notes(j)  # ★ 한국어 notes 강제
    j = prune_extra_keys(j)      # 허용 키만 남김
    j = ensure_required_fields(j) # ★ 빠진 필드 null로 채움
    j = normalize_result(j)      # today/내일 보정 + 빈 notes 기본값
    j = rebias_intent(j, text)   # 정중 주문 → order 보정

    ok, errors = validate_json(j)
    print("FINAL:", j)
    print("VALID:", ok)
    if not ok:
        print("ERRORS:", errors)