# test_step3.py
from llm_helper import extract_json_ollama, normalize_result

text = "매일우유 1L 다섯 개 오늘 주문합니다."
j = extract_json_ollama(text)
print("RAW:", j)

if j:
    j = normalize_result(j)
    print("NORM:", j)
else:
    print("⛔ LLM이 JSON을 반환하지 않았습니다.")
