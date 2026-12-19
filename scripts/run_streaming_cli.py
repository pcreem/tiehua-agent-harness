#!/usr/bin/env python
"""CLI 範例：使用 run_streaming 即時印出每個 Harness 節點的狀態快照。

預設僅顯示關鍵節點欄位；加上 --verbose 會顯示更詳細的判斷依據。
每個步驟都附帶 run_id、node、status、attempt、單步耗時與累計耗時，
並會在結尾印出執行摘要（最終狀態、答案、節點序列、總耗時）。

新增 --batch / --cases-file 模式：依序執行多個測試案例，模擬
前端使用者連續輸入問題後的真實流程（真實 agent + 真實 harness graph runner，
非假資料），並針對每個案例輸出工具呼叫、完整回答、狀態與
需求比對檢查結果。

關鍵字預分類（--prefilter 預設開啟）僅作為診斷參考，與 graph 內部的
intent_classification 節點是兩回事，輸出時會分開標示，避免混淆。
"""

import argparse
import json
import sys
import time
import uuid
from datetime import date, timedelta
from pathlib import Path

from dotenv import load_dotenv
load_dotenv(Path(__file__).resolve().parent.parent / ".env")

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from src.harness.graph import create_harness_graph_runner
from src.agent_core import create_agent
from src.harness.intent_classifier import IntentClassifier


DEFAULT_CASES = [
    {"id": "T1", "query": "我想知道台北市未來三天的天氣，並推薦 3 個適合的景點。", "expected_count": 3},
    {"id": "T2", "query": "台北今天會下雨嗎？", "expected_count": None},
    {"id": "T3", "query": "推薦北投三個景點", "expected_count": 3},
    {"id": "T4", "query": "北投除了溫泉之外還有什麼景點？", "expected_count": None},
    {"id": "T5", "query": "推薦台北十個景點", "expected_count": 10},
]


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


def run_single_query(query, run_id, max_retries=1, enable_safety=True):
    """Run one query through the real harness graph runner.

    Consumes the full streaming stream and returns (final_step, steps) so
    callers can inspect every Harness node status snapshot, not just the last one.
    """
    agent = create_agent()
    runner = create_harness_graph_runner(
        agent_fn=lambda s: agent.run_with_state(s),
        max_retries=max_retries,
        thread_id=run_id,
        enable_safety=enable_safety,
    )
    steps = []
    final_step = None
    for step in runner.run_streaming(query):
        steps.append(step)
        final_step = step
    return final_step, steps


def check_answer(query, answer, expected_count=None):
    """Run requirement_matching-style checks on the answer."""
    if not answer:
        return {"passed": False, "reason": "空回答", "details": {}}
    answer_l = answer.lower()
    details = {}

    today = date.today()
    wants_3_days = "未來三天" in query or "三天" in query
    if wants_3_days:
        dates = set()
        for i in range(3):
            d = today + timedelta(days=i)
            dates.add(d.isoformat())
            dates.add(f"{d.month}/{d.day}")
        details["有3天日期"] = any(d in answer for d in dates)

    is_weather_query = any(k in query for k in ["天氣", "下雨", "溫度", "降雨"])
    details["有天氣資訊"] = (not is_weather_query) or any(
        k in answer_l for k in ["溫度", "天氣", "降雨", "°c", "℃"]
    )

    import re
    numbered = re.findall(r'^\s*\d+\.\s+', answer, re.MULTILINE)
    details["景點編號數"] = len(numbered)
    if expected_count:
        details["景點數足夠"] = len(numbered) >= expected_count

    is_attraction_query = any(k in query for k in ["景點", "推薦"])
    advice_words = ["建議", "推薦", "提醒", "參考", "適合", "可考慮"]
    details["有旅遊建議"] = (not is_attraction_query) or any(w in answer for w in advice_words)

    details["無半室內推測"] = "半室內" not in answer
    details["無室內場館推測"] = "室內場館" not in answer
    details["無無關7天邀請"] = "查詢台北未來 7 天" not in answer

    all_pass = all(details.values())
    return {"passed": all_pass, "reason": "" if all_pass else "部分檢查未通過", "details": details}


def run_batch(cases, verbose=False, enable_safety=True):
    """Run multiple test cases sequentially through the real agent harness."""
    results = []
    for case in cases:
        cid = case["id"]
        query = case["query"]
        expected_count = case.get("expected_count")
        run_id = f"batch-{cid}-{uuid.uuid4().hex[:6]}"

        print(f"\n{'=' * 70}")
        print(f"[{cid}] {query}")
        print(f"{'=' * 70}")

        try:
            final_step, steps = run_single_query(query, run_id, max_retries=1, enable_safety=enable_safety)
            agent_state = final_step.get("agent_state") if final_step else None
            status = _state_field(agent_state, "status") if agent_state else "unknown"
            answer = _state_field(agent_state, "answer") if agent_state else ""
            tool_calls = agent_state.tool_calls if agent_state else []
            tool_results = agent_state.tool_results if agent_state else []

            print(f"狀態: {status}")
            print(f"工具呼叫: {[tc.get('name') for tc in tool_calls]}")
            if verbose:
                for tc in tool_calls:
                    print(f"  呼叫: {tc.get('name')} args={_fmt(tc.get('args'))}")
                for tr in tool_results:
                    print(f"  回傳: {tr.get('name')} -> {_fmt(tr.get('result'))}")
            print(f"\n--- 回答 ---\n{answer}\n--- 結束 ---\n")

            chk = check_answer(query, answer, expected_count)
            results.append({"id": cid, "passed": chk["passed"], "details": chk["details"],
                            "status": status, "answer": answer})
            print(f"檢查結果: {'PASS' if chk['passed'] else 'FAIL'}")
            for k, v in chk["details"].items():
                print(f"  [{'PASS' if v else 'FAIL'}] {k}: {v}")
        except Exception as exc:
            print(f"執行失敗: {exc}")
            results.append({"id": cid, "passed": False, "reason": str(exc), "details": {},
                            "status": "error", "answer": ""})

    print(f"\n{'=' * 70}")
    print("整體結果摘要")
    print(f"{'=' * 70}")
    for r in results:
        print(f"  [{'PASS' if r.get('passed') else 'FAIL'}] {r['id']}")
    print("=" * 70)
    return results


def main() -> None:
    parser = argparse.ArgumentParser(description="Run harness with streaming CLI")
    parser.add_argument("query", nargs="?", default=None,
                        help="使用者查詢（單一查詢模式，預設：台東今天天氣如何？）")
    parser.add_argument("--batch", action="store_true",
                        help="批次整合測試模式：依序執行預設五個測試案例")
    parser.add_argument("--cases-file", default=None,
                        help="自訂測試案例 JSON 檔（覆蓋預設五個案例）")
    parser.add_argument("--verbose", "-v", action="store_true",
                        help="顯示詳細的判斷依據（關鍵字得分、意圖中繼資料等）")
    parser.add_argument("--run-id", default=None,
                        help="自訂執行 ID（單一查詢模式預設自動產生 uuid）")
    parser.add_argument("--no-prefilter", action="store_true",
                        help="不執行關鍵字預分類（避免與 graph 內部 intent_classification 混淆）")
    args = parser.parse_args()

    if args.batch:
        cases = DEFAULT_CASES
        if args.cases_file:
            with open(args.cases_file, "r", encoding="utf-8") as f:
                cases = json.load(f)
        run_batch(cases, verbose=args.verbose)
        return

    query = args.query or "台東今天天氣如何？"
    verbose = args.verbose
    run_id = args.run_id or f"cli-{uuid.uuid4().hex[:8]}"

    keyword_scores = None
    if not args.no_prefilter:
        classifier = IntentClassifier()
        kw_intent, kw_conf, kw_scores = classifier._classify_by_keywords(query)
        keyword_scores = kw_scores
        print(f"[keyword pre-filter] intent={kw_intent} confidence={kw_conf} "
              f"scores={kw_scores}  <-- 診斷參考，非 graph 執行結果\n")

    final_step, steps = run_single_query(query, run_id)

    printed: set = set()
    node_sequence = []
    start = time.perf_counter()
    prev = start
    for step in steps:
        now = time.perf_counter()
        duration = now - prev
        elapsed = now - start
        node = step.get("current_node") or "(start)"
        _print_step(node, step, verbose, keyword_scores, printed, run_id, elapsed, duration)
        node_sequence.append(node)
        prev = now

    agent_state = final_step.get("agent_state") if final_step else None
    final_answer = _state_field(agent_state, "answer") if agent_state else ""
    total_duration = time.perf_counter() - start
    _print_summary(run_id, total_duration, node_sequence, agent_state, final_answer)

    chk = check_answer(query, final_answer)
    print(f"檢查結果: {'PASS' if chk['passed'] else 'FAIL'}")
    for k, v in chk["details"].items():
        print(f"  [{'PASS' if v else 'FAIL'}] {k}: {v}")

    print("Done.")


if __name__ == "__main__":
    main()
