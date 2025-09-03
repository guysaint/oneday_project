import requests, json

def extract_json_ollama(text: str):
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
  "notes": "<간단한 근거 또는 빈 문자열>"
}}

문장: "{text}"
JSON만 출력:
""".strip()

    r = requests.post(
        "http://localhost:11434/api/generate",
        json={
            "model": "llama3:8b",
            "prompt": prompt,
            "stream": False,
            "format": "json"   # ★ JSON 강제
        },
        timeout=60
    )
    r.raise_for_status()
    # Ollama는 {"response":"<JSON 문자열>"} 형태로 감싸서 줍니다.
    data = r.json()
    return json.loads(data["response"])

if __name__ == "__main__":
    j = extract_json_ollama("매일우유 1L 다섯 개 오늘 주문합니다.")
    print(j)
