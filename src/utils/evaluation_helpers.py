"""
Shared evaluation helper functions for chat.py and dashboard/app.py
"""

import math
import json
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List


def is_valid_score(value: Any) -> bool:
    """Check if a value is a valid numeric score (not bool, NaN, or infinite).
    
    Expects score in range [0.0, 1.0] for evaluation scores.
    """
    if isinstance(value, bool):
        return False
    if not isinstance(value, (int, float)):
        return False
    try:
        score = float(value)
    except (ValueError, OverflowError):
        return False
    return math.isfinite(score) and 0.0 <= score <= 1.0


def is_valid_retry(value: Any) -> bool:
    """Check if a value is a valid retry count (non-negative integer).
    
    Rejects non-integer floats (e.g., 1.5) and negative values.
    """
    if isinstance(value, bool):
        return False
    if not isinstance(value, (int, float)):
        return False
    if isinstance(value, float) and math.isnan(value):
        return False
    if isinstance(value, float) and not value.is_integer():
        return False
    return int(value) >= 0


def normalize_status(value: Any) -> str:
    """Normalize status value to lowercase string.
    
    Maps common status variants to standard keys:
    - "passed" -> "pass"
    - "failed" -> "fail"
    Non-string values become "unknown". Empty strings become "unknown".
    """
    if not isinstance(value, str):
        return "unknown"
    value = value.strip().lower()
    if value == "passed":
        return "pass"
    if value == "failed":
        return "fail"
    return value if value else "unknown"


def safe_text(value: Any, default: str = "unknown") -> str:
    """Safely convert value to stripped string with default for non-strings/empty."""
    if not isinstance(value, str) or not value.strip():
        return default
    return value.strip()


def safe_list(value: Any) -> list:
    """Safely return a list from a value, returning [] if not a list."""
    return value if isinstance(value, list) else []


def calculate_summary(reports: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Calculate summary statistics from a list of reports.
    
    Args:
        reports: List of evaluation report dictionaries
        
    Returns:
        Dictionary with summary statistics. Returns empty dict for empty input.
    """
    if not reports:
        return {}

    status_counts: Dict[str, int] = {}
    scores: List[float] = []
    retry_counts: List[int] = []
    tool_usage: Dict[str, int] = {}
    violation_types: Dict[str, int] = {}
    violation_severities: Dict[str, int] = {}
    safety_violations = 0
    reports_with_safety_data = 0
    reports_with_violations = 0
    llm_judge_reports = 0

    for report in reports:
        if not isinstance(report, dict):
            continue

        # Count statuses (normalize various status formats)
        status = normalize_status(report.get("status"))
        status_counts[status] = status_counts.get(status, 0) + 1

        # Collect valid scores
        score = report.get("score")
        if is_valid_score(score):
            scores.append(float(score))

        # Collect valid retry counts
        retry = report.get("retry_count")
        if is_valid_retry(retry):
            retry_counts.append(int(retry))

        # Count tool usage
        for tc in safe_list(report.get("tool_calls")):
            if isinstance(tc, dict):
                tool = tc.get("name")
                if isinstance(tool, str) and tool and tool != "unknown":
                    tool_usage[tool] = tool_usage.get(tool, 0) + 1

        # Count safety violations
        sv = report.get("safety_violations")
        if is_valid_safety_violations(sv):
            reports_with_safety_data += 1
            for v in sv:
                if isinstance(v, dict):
                    safety_violations += 1
                    vtype = safe_text(v.get("type"))
                    violation_types[vtype] = violation_types.get(vtype, 0) + 1
                    severity = safe_text(v.get("severity"), default="unknown").lower()
                    violation_severities[severity] = violation_severities.get(severity, 0) + 1

            if len([v for v in sv if isinstance(v, dict)]) > 0:
                reports_with_violations += 1

        # Count LLM Judge reports
        if report.get("evaluator") == "llm_judge":
            llm_judge_reports += 1

    total = sum(1 for r in reports if isinstance(r, dict))

    return {
        "total_runs": total,
        "status_counts": status_counts,
        "passed": status_counts.get("pass", 0),
        "failed": status_counts.get("fail", 0),
        "errors": status_counts.get("error", 0),
        "unknown": status_counts.get("unknown", 0),
        "review": status_counts.get("review", 0),
        "pass_rate": status_counts.get("pass", 0) / total * 100 if total > 0 else 0,
        "avg_score": sum(scores) / len(scores) if scores else 0,
        "avg_retry": sum(retry_counts) / len(retry_counts) if retry_counts else 0,
        "tool_usage": tool_usage,
        "safety_violations": safety_violations,
        "reports_with_safety_data": reports_with_safety_data,
        "reports_with_violations": reports_with_violations,
        "reports_without_safety_data": total - reports_with_safety_data,
        "llm_judge_reports": llm_judge_reports,
        "violation_types": violation_types,
        "violation_severities": violation_severities,
        "valid_scores_count": len(scores),
        "valid_retry_count": len(retry_counts),
    }


def apply_filters(
    reports: List[Dict], status_filter: List[str], category_filter: List[str]
) -> List[Dict]:
    """Apply status and category filters to reports.
    
    Args:
        reports: List of evaluation reports
        status_filter: List of status values to include (empty = all)
        category_filter: List of category values to include (empty = all)
        
    Returns:
        Filtered list of reports
    """
    if not reports:
        return []

    normalized_statuses = {normalize_status(s) for s in status_filter} if status_filter else set()

    filtered = []
    for report in reports:
        if not isinstance(report, dict):
            continue

        # Apply status filter
        status = normalize_status(report.get("status"))
        if normalized_statuses and status not in normalized_statuses:
            continue

        # Apply category filter
        category = report.get("category", "unknown")
        if category_filter and category not in category_filter:
            continue

        filtered.append(report)

    return filtered


def load_evaluation_data(data_dir: str) -> Dict[str, Any]:
    """Load evaluation reports from JSON files in a directory.
    
    Args:
        data_dir: Directory containing evaluation JSON reports
        
    Returns:
        Dictionary with reports list and summary statistics
    """
    reports_dir = Path(data_dir)
    if not reports_dir.exists():
        return {"reports": [], "summary": {}}

    reports: List[Dict[str, Any]] = []

    for report_file in reports_dir.glob("*.json"):
        try:
            with open(report_file, "r", encoding="utf-8") as f:
                report = json.load(f)

            if not isinstance(report, dict):
                # In a real implementation, we would use st.warning here
                # But since this is a utility module, we'll just skip silently
                continue

            if "results" in report and isinstance(report.get("results"), list):
                # This is a batch/aggregate report - unpack individual results
                batch_meta = {k: v for k, v in report.items() if k != "results"}
                for i, result in enumerate(report["results"]):
                    if isinstance(result, dict):
                        item = result.copy()
                        # Merge batch metadata if not present in individual result
                        for k, v in batch_meta.items():
                            if k not in item:
                                item[k] = v
                        item["_file"] = report_file.name
                        item["_mtime"] = datetime.fromtimestamp(report_file.stat().st_mtime)
                        item["_batch_index"] = i
                        reports.append(item)
            else:
                # Single report
                report_copy = report.copy()
                report_copy["_file"] = report_file.name
                report_copy["_mtime"] = datetime.fromtimestamp(report_file.stat().st_mtime)
                reports.append(report_copy)

        except json.JSONDecodeError:
            # Skip invalid JSON files
            continue
        except Exception:
            # Skip files that can't be loaded
            continue

    return {"reports": reports, "summary": calculate_summary(reports) if reports else {}}


def safe_get_tool_calls(tool_calls: Any) -> List[Dict]:
    """Safely extract tool calls from result state.
    
    Handles: list of dicts, Pydantic models, dataclasses, objects with __dict__
    """
    if not isinstance(tool_calls, (list, tuple)):
        return []

    safe_calls = []

    for tc in tool_calls:
        tc_dict = _extract_dict(tc)

        # Handle function field - could be dict, string, or other
        function = tc_dict.get("function")
        if isinstance(function, dict):
            func_dict = function
        elif function is not None:
            # Could be string or object - extract dict representation
            func_dict = _extract_dict(function)
        else:
            func_dict = {}

        # Extract name: prefer top-level name, then function.name
        name = tc_dict.get("name") or func_dict.get("name") or "unknown"

        # Extract arguments: prefer top-level, then function.arguments
        arguments = tc_dict.get("arguments")
        if arguments is None:
            arguments = func_dict.get("arguments", {})

        # Ensure arguments is a dict
        if not isinstance(arguments, dict):
            arguments = _extract_dict(arguments) if arguments is not None else {}

        safe_calls.append({
            "name": name,
            "arguments": arguments,
            "call_id": tc_dict.get("call_id") or tc_dict.get("id", "")
        })

    return safe_calls


def safe_get_tool_results(tool_results: Any) -> List[Dict]:
    """Safely extract tool results from result state.
    
    Handles: list of dicts, Pydantic models, dataclasses, objects with __dict__
    """
    if not isinstance(tool_results, (list, tuple)):
        return []
    safe_results = []
    for tr in tool_results:
        tr_dict = _extract_dict(tr)
        safe_results.append({
            "name": tr_dict.get("name", "unknown"),
            "arguments": tr_dict.get("arguments", {}),
            "result": tr_dict.get("result", {}),
            "call_id": tr_dict.get("call_id", tr_dict.get("id", ""))
        })
    return safe_results


def _extract_dict(obj: Any) -> Dict:
    """Extract dictionary from various object types (dict, Pydantic model, dataclass, etc.)."""
    if isinstance(obj, dict):
        return obj
    # Pydantic v2 models
    if hasattr(obj, 'model_dump'):
        try:
            return obj.model_dump()
        except Exception:
            pass
    # Pydantic v1 models
    if hasattr(obj, 'dict'):
        try:
            return obj.dict()
        except Exception:
            pass
    # Dataclasses
    if hasattr(obj, '__dataclass_fields__'):
        try:
            import dataclasses
            return dataclasses.asdict(obj)
        except Exception:
            pass
    # Objects with __dict__
    if hasattr(obj, '__dict__'):
        try:
            return vars(obj)
        except Exception:
            pass
    # Fallback: try to get attributes
    result = {}
    for attr in ['name', 'arguments', 'result', 'call_id', 'id', 'function']:
        if hasattr(obj, attr):
            result[attr] = getattr(obj, attr)
    return result if result else {"raw": str(obj)}


def is_valid_safety_violations(value: Any) -> bool:
    """Check if safety_violations is a valid list."""
    return isinstance(value, list)