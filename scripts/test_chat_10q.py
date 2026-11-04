"""Simulate 10 user queries through HarnessRunner, like chat.py does."""

import os
import sys
import time
import json
import argparse
from pathlib import Path

# Ensure project root is on path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dotenv import load_dotenv
load_dotenv()

# Initialize observability (same as main.py lifespan)
from src.observability import setup_logging, init_tracing, shutdown_tracing
setup_logging(level="INFO")
init_tracing(
    service_name="taiwan-tourism-agent-harness-test",
    otlp_endpoint=os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT"),
    enable_console=os.getenv("OTEL_ENABLE_CONSOLE", "").lower() == "true",
)

from src.harness.runner import HarnessRunner
from src.llm.client import clear_llm_call_log, get_llm_call_log

# Delay between questions in seconds (to avoid rate limits)
QUESTION_DELAY = 60

QUESTIONS = [
    "台東明天天氣如何？",
    "台東有什麼推薦的景點？",
    "台東適合親子遊玩的地方有哪些？",
    "花蓮有哪些自然景觀？",
    "高雄有什麼美食餐厅？",
    "台北市下雨天適合去哪？",
    "台南的歷史古蹟有哪些？",
    "澎湖有什麼活動可以參加？",
    "台中市的公園有哪些？",
    "台灣南部有哪些适合看海的景點？",
]


def main():
    runner = HarnessRunner(max_retries=0)
    results = []

    for i, q in enumerate(QUESTIONS, 1):
        print(f"\n{'='*60}")
        print(f"Q{i}: {q}")
        print(f"{'='*60}")

        start = time.time()
        clear_llm_call_log()
        try:
            result = runner.run(q)
            elapsed = time.time() - start

            # Aggregate LLM call counts by caller component
            from collections import Counter
            caller_counts = Counter(c["caller"].split(":")[0] for c in get_llm_call_log())
            llm_calls = dict(caller_counts)

            print(f"  Status: {result.status}")
            print(f"  Success: {result.success}")
            print(f"  Retries: {result.retry_count}")
            print(f"  Duration: {elapsed:.2f}s")
            print(f"  Tool calls: {[tc['name'] for tc in result.tool_calls]}")
            print(f"  Answer: {result.final_answer[:200]}...")

            results.append({
                "question": q,
                "status": result.status,
                "success": result.success,
                "retry_count": result.retry_count,
                "duration_s": round(elapsed, 2),
                "tool_calls": [tc["name"] for tc in result.tool_calls],
                "answer_preview": result.final_answer[:200],
                "llm_calls": llm_calls,
            })
        except Exception as e:
            elapsed = time.time() - start
            print(f"  ERROR: {type(e).__name__}: {e}")

            results.append({
                "question": q,
                "status": "error",
                "success": False,
                "error": str(e),
                "duration_s": round(elapsed, 2),
                "llm_calls": dict(__import__("collections").Counter(c["caller"].split(":")[0] for c in get_llm_call_log())),
            })

        # Delay between questions to avoid rate limits
        if i < len(QUESTIONS):
            print(f"\n⏳ 等待 {QUESTION_DELAY} 秒后开始下一个问题...")
            time.sleep(QUESTION_DELAY)

    # Summary
    print(f"\n{'='*60}")
    print("SUMMARY")
    print(f"{'='*60}")
    passed = sum(1 for r in results if r.get("status") == "passed")
    failed = sum(1 for r in results if r.get("status") == "failed")
    fallback = sum(1 for r in results if r.get("status") == "fallback")
    errors = sum(1 for r in results if r.get("status") == "error")
    total_time = sum(r.get("duration_s", 0) for r in results)

    print(f"  Total: {len(results)}")
    print(f"  Passed: {passed}")
    print(f"  Failed: {failed}")
    print(f"  Fallback: {fallback}")
    print(f"  Errors: {errors}")
    print(f"  Total time: {total_time:.2f}s")

    # Save results
    out_path = Path(__file__).resolve().parent.parent / "test_chat_10q_results.json"
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(results, f, ensure_ascii=False, indent=2, default=str)
    print(f"\nResults saved to: {out_path}")

    shutdown_tracing()


if __name__ == "__main__":
    main()