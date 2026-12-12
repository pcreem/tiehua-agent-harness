#!/usr/bin/env python
"""CLI 範例：使用 run_streaming 即時印出每個 Harness 節點的狀態快照。

預設僅顯示關鍵節點欄位；加上 --verbose 會顯示更詳細的判斷依據。
每個步驟都附帶 run_id、node、status、attempt、單步耗時與累計耗時，
並會在結尾印出執行摘要（最終狀態、答案、節點序列、總耗時）。

關鍵字預分類（--prefilter 預設開啟）僅作為診斷參考，與 graph 內部的
intent_classification 節點是兩回事，輸出時會分開標示，避免混淆。
"""

import argparse
import sys
import time
import uuid
from pathlib import Path

from dotenv import load_dotenv
load_dotenv(Path(__file__).resolve().parent.parent / ".env")

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from src.harness.graph import create_harness_graph_runner
from src.agent_core import create_agent
from src.harness.intent_classifier import IntentClassifier


def _fmt(obj, max_len: int = 160) -> str:
    s = str(obj)
    return s if len(s) <= max_len else s[:max_len] + "…"


def _state_field(state, name):
    if state is None:
        return None
    if isinstance(state, dict):
        return state.get(name)
    return getattr(state, name, None)


def _print_step(node, step, verbose, keyword_scores, printed, run_id, elapsed, duration):
    agent_state = step.get("agent_state")
    status = _state_field(agent_state, "status")
    attempt = _state_field(agent_state, "attempt")

    line = f"[{run_id}] [{node}] status={status} attempt={attempt} " \
           f"step={duration:.2f}s cum={elapsed:.2f}s"
    print(line)

    lang = _state_field(agent_state, "language")
    if lang and node == "language_detection":
        print(f"  language={lang}")
        printed.add("language")

    intent = _state_field(agent_state, "user_intent")
    conf = _state_field(agent_state, "intent_confidence")
    if intent is not None and node == "intent_classification":
        print(f"  intent={intent} confidence={conf}")
        printed.add("intent")

    answer = _state_field(agent_state, "answer")
    if answer and node in ("agent_execution", "fallback"):
        print(f"  answer={_fmt(answer, max_len=200 if verbose else 120)}")
        printed.add("answer")

    for key, label, trigger in (
        ("input_safety_decision", "input_safety", "safety_input_check"),
        ("output_safety_decision", "output_safety", "safety_output_check"),
    ):
        dec = step.get(key)
        if dec and node == trigger:
            action = dec.get("action") if isinstance(dec, dict) else None
            vs = dec.get("violations") if isinstance(dec, dict) else None
            err = dec.get("error") if isinstance(dec, dict) else None
            vs_show = _fmt(vs, 120) if verbose else (len(vs) if vs is not None else 0)
            print(f"  {label}_decision: action={action} violations={vs_show} error={err}")
            printed.add(label)

    eval_res = step.get("evaluation_result")
    if eval_res and isinstance(eval_res, dict) and node == "evaluation":
        print(f"  evaluation: status={eval_res.get('status')} "
              f"evaluator={eval_res.get('evaluator')} "
              f"judge_score={eval_res.get('llm_judge_score')}")
        printed.add("evaluation")

    errors = step.get("errors")
    if errors and verbose and node == "error_classification":
        etypes = [getattr(e, "error_type", str(e)) for e in errors]
        print(f"  errors={etypes}")
        printed.add("errors")

    rd = step.get("retry_decision")
    if rd is not None and node == "retry_decision":
        print(f"  retry_decision={getattr(rd, 'value', rd)}")
        printed.add("retry_decision")

    hr = step.get("human_review_decision")
    if hr and verbose and node == "human_review":
        print(f"  human_review={hr}")
        printed.add("human_review")

    if verbose and node == "intent_classification":
        if keyword_scores:
            print(f"  keyword_scores={keyword_scores}")
            printed.add("keyword_scores")
        meta = _state_field(agent_state, "metadata") or {}
        ic = meta.get("intent_classification") if isinstance(meta, dict) else None
        if ic:
            print(f"  intent_metadata={ic}")
            printed.add("intent_metadata")

    # 執行路徑變動（verbose 時顯示）
    path = step.get("execution_path")
    if verbose and isinstance(path, list):
        print(f"  execution_path={path}")

    print()


def _print_summary(run_id, total_duration, steps, final_state, final_answer):
    print("=" * 60)
    print(f"[{run_id}] SUMMARY")
    print(f"  total_duration={total_duration:.2f}s")
    print(f"  nodes_executed={len(steps)}")
    print(f"  node_sequence={' -> '.join(steps) if steps else '(none)'}")
    if final_state is not None:
        status = _state_field(final_state, "status")
        attempt = _state_field(final_state, "attempt")
        review = _state_field(final_state, "review_status")
        print(f"  final_status={status} final_attempt={attempt} review_status={review}")
    if final_answer:
        print(f"  final_answer={_fmt(final_answer, max_len=200)}")
    print("=" * 60)


def main() -> None:
    parser = argparse.ArgumentParser(description="Run harness with streaming CLI")
    parser.add_argument("query", nargs="?", default="台東今天天氣如何？",
                        help="使用者查詢（預設：台東今天天氣如何？）")
    parser.add_argument("--verbose", "-v", action="store_true",
                        help="顯示詳細的判斷依據（關鍵字得分、意圖中繼資料等）")
    parser.add_argument("--run-id", default=None,
                        help="自訂執行 ID（預設自動產生 uuid）")
    parser.add_argument("--no-prefilter", action="store_true",
                        help="不執行關鍵字預分類（避免與 graph 內部 intent_classification 混淆）")
    args = parser.parse_args()

    query = args.query
    verbose = args.verbose
    run_id = args.run_id or f"cli-{uuid.uuid4().hex[:8]}"

    keyword_scores = None
    if not args.no_prefilter:
        classifier = IntentClassifier()
        kw_intent, kw_conf, kw_scores = classifier._classify_by_keywords(query)
        keyword_scores = kw_scores
        print(f"[keyword pre-filter] intent={kw_intent} confidence={kw_conf} "
              f"scores={kw_scores}  <-- 診斷參考，非 graph 執行結果\n")

    agent = create_agent()
    runner = create_harness_graph_runner(
        agent_fn=lambda s: agent.run_with_state(s),
        max_retries=1,
        thread_id=run_id,
    )

    print(f"[{run_id}] Query: {query}\n")

    printed: set = set()
    steps = []
    start = time.perf_counter()
    prev = start
    final_step = None
    final_answer = None

    for step in runner.run_streaming(query):
        now = time.perf_counter()
        duration = now - prev
        prev = now
        node = step.get("current_node")
        steps.append(node)
        _print_step(node, step, verbose=verbose,
                    keyword_scores=keyword_scores if verbose else None,
                    printed=printed, run_id=run_id,
                    elapsed=now - start, duration=duration)
        final_step = step
        ans = _state_field(step.get("agent_state"), "answer")
        if ans and node in ("agent_execution", "fallback"):
            final_answer = ans

    total_duration = time.perf_counter() - start
    _print_summary(run_id, total_duration, steps, final_step.get("agent_state") if final_step else None, final_answer)
    print("Done.")


if __name__ == "__main__":
    main()
