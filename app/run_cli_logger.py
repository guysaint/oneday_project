# run_cli_logger.py
import os, json
from datetime import datetime
from llm_helper import (
    extract_json_ollama,
    prune_extra_keys,
    ensure_required_fields,  # 앞서 추가했던 함수
    normalize_result,
    rebias_intent,
    validate_json,           # 앞서 추가했던 함수
)

LOG_PATH = "data/logs.jsonl"

def now_iso():
    return datetime.now().astimezone().isoformat()  # 예: 2025-09-03T10:12:34+09:00

def append_log(record: dict):
    os.makedirs(os.path.dirname(LOG_PATH), exist_ok=True)
    with open(LOG_PATH, "a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")

def main():
    print("의견을 입력하세요. (엔터만 누르면 종료)")
    while True:
        try:
            text = input("> ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if not text:
            break

        j = extract_json_ollama(text)
        if not j:
            print("⛔ LLM이 JSON을 반환하지 않아 스킵합니다.")
            continue

        # 후처리 파이프라인
        j = prune_extra_keys(j)
        j = ensure_required_fields(j)
        j = normalize_result(j)
        j = rebias_intent(j, text)

        ok, errs = validate_json(j)
        record = {
            "ts": now_iso(),
            "input": text,
            "result": j,
            "valid": ok,
            "errors": errs,
        }
        append_log(record)

        print(f"✓ 저장: intent={j['intent']} | conf={j['confidence']:.2f} "
              f"| product={j['fields']['product']} | qty={j['fields']['quantity']} "
              f"| valid={ok}")

    print(f"\n로그 파일: {LOG_PATH}")

if __name__ == "__main__":
    main()
