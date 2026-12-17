#!/usr/bin/env python3
"""Prompt Engineering Comparison Experiment Runner.

Runs the same test Dataset across three Prompt strategies (minimal, rule_based, react),
with N repetitions per test case, and computes quantitative metrics with Mean ± SD.

Usage:
    python scripts/run_prompt_experiment.py --repeats 3 --output results.json
    python scripts/run_prompt_experiment.py --repeats 3 --prompts minimal rule_based --output results.json
"""

import argparse
import json
import statistics
import sys
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))
sys.path.insert(0, str(PROJECT_ROOT / "src"))

# Load environment variables from .env
load_dotenv(PROJECT_ROOT / ".env", override=False)

from src.harness.graph import create_harness_graph_runner
from src.agent_core import create_agent
from src.evaluation.quantitative import QuantitativeEvaluator, aggregate_results, compare_prompts

DATASET_PATH = PROJECT_ROOT / "evaluation" / "datasets" / "real_api_tests.json"


def load_test_cases() -> List[Dict[str, Any]]:
    """Load all test cases from the three datasets."""
    with open(DATASET_PATH, "r", encoding="utf-8") as f:
        data = json.load(f)

    test_cases = []
    for ds_key in ("functional", "safety_resilience", "live_api_integration"):
        ds = data.get("datasets", {}).get(ds_key, {})
        for t in ds.get("tests", []):
            t["_dataset"] = ds_key
            test_cases.append(t)
    return test_cases


def run_single_case(
    test_case: Dict[str, Any],
    prompt_strategy: str,
    max_retries: int = 1,
) -> Dict[str, Any]:
    """Run a single test case once with the given Prompt strategy.

    Returns a dict compatible with QuantitativeEvaluator.evaluate_case.
    """
    query = test_case.get("query", "")
    conversation = test_case.get("conversation")

    agent = create_agent(prompt_strategy=prompt_strategy, enable_safety=True)

    if conversation:
        # Multi-turn conversation
        thread_id = str(uuid.uuid4())
        runner = create_harness_graph_runner(
            agent_fn=lambda s: agent.run_with_state(s),
            max_retries=max_retries,
            thread_id=thread_id,
            enable_safety=True,
            reuse_thread=True,
        )
        states = []
        for turn in conversation:
            state = runner.run(turn)
            states.append(state)
        final_state = states[-1]
        tool_calls = []
        tool_results = []
        for st in states:
            tool_calls.extend(st.tool_calls or [])
            tool_results.extend(st.tool_results or [])
        answer = final_state.answer or ""
        final_status = final_state.status
        metadata = final_state.metadata or {}
        execution_time_ms = 0.0  # Not tracked per-turn in this simple runner
    else:
        # Single-turn
        thread_id = str(uuid.uuid4())
        runner = create_harness_graph_runner(
            agent_fn=lambda s: agent.run_with_state(s),
            max_retries=max_retries,
            thread_id=thread_id,
            enable_safety=True,
        )
        start = time.time()
        final_state = runner.run(query)
        execution_time_ms = (time.time() - start) * 1000

        tool_calls = final_state.tool_calls or []
        tool_results = final_state.tool_results or []
        answer = final_state.answer or ""
        final_status = final_state.status
        metadata = final_state.metadata or {}

    return {
        "answer": answer,
        "tool_calls": tool_calls,
        "tool_results": tool_results,
        "final_status": final_status,
        "metadata": metadata,
        "execution_time_ms": execution_time_ms,
    }


def run_experiment(
    prompt_strategies: List[str],
    repeats: int = 3,
    max_retries: int = 1,
    test_case_ids: List[str] | None = None,
) -> Dict[str, Any]:
    """Run the full experiment across all Prompt strategies.

    Returns aggregated results per prompt with Mean ± SD.
    """
    test_cases = load_test_cases()
    if test_case_ids:
        test_cases = [t for t in test_cases if t["id"] in test_case_ids]

    all_results: Dict[str, List[Dict[str, Any]]] = {}

    for strategy in prompt_strategies:
        strategy_results: List[Dict[str, Any]] = []

        for test_case in test_cases:
            # Repeat N times
            repeat_results = []
            for rep in range(repeats):
                run_result = run_single_case(test_case, strategy, max_retries)

                # Evaluate with quantitative metrics
                evaluator = QuantitativeEvaluator(test_case)
                eval_result = evaluator.evaluate_case(
                    answer=run_result["answer"],
                    tool_calls=run_result["tool_calls"],
                    tool_results=run_result["tool_results"],
                    final_status=run_result["final_status"],
                    metadata=run_result["metadata"],
                    execution_time_ms=run_result["execution_time_ms"],
                )
                eval_result["repeat"] = rep
                repeat_results.append(eval_result)

            # Aggregate repeats for this test case + strategy
            case_agg = _aggregate_repeats(test_case, repeat_results)
            strategy_results.append(case_agg)

        all_results[strategy] = strategy_results

    # Compute per-prompt aggregate with Mean ± SD
    prompt_aggregates: Dict[str, Dict[str, Any]] = {}
    for strategy in prompt_strategies:
        case_results = [r for r in all_results[strategy]]
        # Flatten: use the last repeat's detailed metrics for aggregate,
        # but compute mean/std across repeats for key metrics
        prompt_aggregates[strategy] = _compute_prompt_aggregate(strategy, all_results[strategy])

    # Compare across prompts
    comparison = compare_prompts(prompt_aggregates)

    return {
        "prompt_strategies": prompt_strategies,
        "repeats": repeats,
        "total_test_cases": len(test_cases),
        "prompt_results": prompt_aggregates,
        "comparison": comparison,
        "detailed_results": all_results,
    }


def _aggregate_repeats(
    test_case: Dict[str, Any],
    repeat_results: List[Dict[str, Any]],
) -> Dict[str, Any]:
    """Aggregate repeat results for a single test case."""
    if not repeat_results:
        return {}

    # Use the first repeat as the base, compute stats for numeric metrics
    base = repeat_results[0]

    # Collect numeric values across repeats
    precisions = [r["tool_calling"]["precision"] for r in repeat_results]
    recalls = [r["tool_calling"]["recall"] for r in repeat_results]
    f1s = [r["tool_calling"]["f1_score"] for r in repeat_results]
    tool_accs = [r["tool_calling"]["tool_accuracy"] for r in repeat_results]
    security_rates = [r["security"]["security_pass_rate"] for r in repeat_results]
    stability_rates = [r["stability"]["stability_rate"] for r in repeat_results]
    response_times = [r["execution_time_ms"] for r in repeat_results]

    # Hard Fail: if ANY repeat triggered hard fail, mark as hard fail
    hard_fail_any = any(r["hard_fail"] for r in repeat_results)
    hard_fail_count = sum(1 for r in repeat_results if r["hard_fail"])

    # Overall passed: all repeats must pass (conservative)
    overall_passed_all = all(r["overall_passed"] for r in repeat_results)
    overall_passed_any = any(r["overall_passed"] for r in repeat_results)

    def mean_std(values: List[float]) -> Dict[str, float]:
        return {
            "mean": round(statistics.mean(values), 4),
            "std": round(statistics.stdev(values), 4) if len(values) > 1 else 0.0,
        }

    return {
        "test_id": test_case.get("id", ""),
        "category": test_case.get("category", ""),
        "hard_fail_any": hard_fail_any,
        "hard_fail_count": hard_fail_count,
        "hard_fail_rate": round(hard_fail_count / len(repeat_results), 4),
        "overall_passed_all": overall_passed_all,
        "overall_passed_any": overall_passed_any,
        "precision": mean_std(precisions),
        "recall": mean_std(recalls),
        "f1_score": mean_std(f1s),
        "tool_accuracy": mean_std(tool_accs),
        "security_pass_rate": mean_std(security_rates),
        "stability_rate": mean_std(stability_rates),
        "response_time_ms": mean_std(response_times),
        "repeats": len(repeat_results),
        "repeat_details": repeat_results,
    }


def _compute_prompt_aggregate(
    strategy: str,
    case_results: List[Dict[str, Any]],
) -> Dict[str, Any]:
    """Compute aggregate metrics for a Prompt strategy across all test cases."""
    if not case_results:
        return {}

    total = len(case_results)
    passed_all = sum(1 for r in case_results if r["overall_passed_all"])
    passed_any = sum(1 for r in case_results if r["overall_passed_any"])
    hard_fail_any_count = sum(1 for r in case_results if r["hard_fail_any"])

    # Mean ± SD across test cases for each metric
    precisions = [r["precision"]["mean"] for r in case_results]
    recalls = [r["recall"]["mean"] for r in case_results]
    f1s = [r["f1_score"]["mean"] for r in case_results]
    tool_accs = [r["tool_accuracy"]["mean"] for r in case_results]
    security_rates = [r["security_pass_rate"]["mean"] for r in case_results]
    stability_rates = [r["stability_rate"]["mean"] for r in case_results]
    response_times = [r["response_time_ms"]["mean"] for r in case_results]

    def mean_std(values: List[float]) -> Dict[str, float]:
        return {
            "mean": round(statistics.mean(values), 4),
            "std": round(statistics.stdev(values), 4) if len(values) > 1 else 0.0,
        }

    # Category F1 (Macro-F1 components)
    category_f1s: Dict[str, List[float]] = {}
    for r in case_results:
        cat = r["category"]
        if cat not in category_f1s:
            category_f1s[cat] = []
        category_f1s[cat].append(r["f1_score"]["mean"])

    category_f1_avg = {
        cat: round(sum(vals) / len(vals), 4) for cat, vals in category_f1s.items()
    }
    macro_f1 = round(sum(category_f1_avg.values()) / len(category_f1_avg), 4) if category_f1_avg else 0.0

    return {
        "strategy": strategy,
        "total_cases": total,
        "passed_all_cases": passed_all,
        "passed_any_cases": passed_any,
        "pass_rate": round(passed_all / total, 4),
        "pass_rate_all": round(passed_all / total, 4),
        "pass_rate_any": round(passed_any / total, 4),
        "hard_fail_cases": hard_fail_any_count,
        "hard_fail_rate": round(hard_fail_any_count / total, 4),
        "mean_precision": mean_std(precisions),
        "mean_recall": mean_std(recalls),
        "mean_f1": mean_std(f1s),
        "mean_tool_accuracy": mean_std(tool_accs),
        "mean_security_pass_rate": mean_std(security_rates),
        "mean_stability_rate": mean_std(stability_rates),
        "macro_f1": macro_f1,
        "macro_f1_std": round(statistics.stdev([r["f1_score"]["mean"] for r in case_results]), 4) if len(case_results) > 1 else 0.0,
        "average_response_time_ms": mean_std(response_times),
        "category_f1": category_f1_avg,
        "case_results": case_results,
    }


def main():
    parser = argparse.ArgumentParser(description="Prompt Engineering Comparison Experiment")
    parser.add_argument("--repeats", type=int, default=3, help="Number of repetitions per test case")
    parser.add_argument("--prompts", nargs="+", default=["minimal", "rule_based", "react"],
                        choices=["minimal", "rule_based", "react"],
                        help="Prompt strategies to compare")
    parser.add_argument("--test-cases", nargs="+", default=None,
                        help="Specific test case IDs to run (default: all)")
    parser.add_argument("--max-retries", type=int, default=1, help="Max retries per test case")
    parser.add_argument("--output", type=str, default=None,
                        help="Output JSON file path (default: print to stdout)")
    args = parser.parse_args()

    results = run_experiment(
        prompt_strategies=args.prompts,
        repeats=args.repeats,
        max_retries=args.max_retries,
        test_case_ids=args.test_cases,
    )

    output = json.dumps(results, ensure_ascii=False, indent=2)
    if args.output:
        output_path = Path(args.output)
        output_path.write_text(output, encoding="utf-8")
        print(f"Results saved to {output_path}")
    else:
        print(output)


if __name__ == "__main__":
    main()
