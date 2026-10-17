"""Unit tests for dashboard app.py data validation and processing functions."""

import pytest
import math
import json
from pathlib import Path
import tempfile
import os

# Import functions from app
import sys
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dashboard.app import (
    is_valid_score,
    is_valid_retry,
    is_valid_safety_violations,
    normalize_status,
    safe_text,
    safe_list,
    calculate_summary,
    apply_filters,
    load_evaluation_data,
)


class TestIsValidScore:
    """Tests for score validation."""

    def test_valid_float_score(self):
        assert is_valid_score(0.5) is True

    def test_valid_int_score_as_float(self):
        assert is_valid_score(1) is True
        assert is_valid_score(0) is True

    def test_boolean_rejected(self):
        assert is_valid_score(True) is False
        assert is_valid_score(False) is False

    def test_nan_rejected(self):
        assert is_valid_score(float("nan")) is False

    def test_infinity_rejected(self):
        assert is_valid_score(float("inf")) is False
        assert is_valid_score(float("-inf")) is False

    def test_non_numeric_rejected(self):
        assert is_valid_score("0.5") is False
        assert is_valid_score(None) is False
        assert is_valid_score([]) is False

    def test_out_of_range_rejected(self):
        assert is_valid_score(-0.1) is False
        assert is_valid_score(1.1) is False

    def test_boundary_values(self):
        assert is_valid_score(0.0) is True
        assert is_valid_score(1.0) is True


class TestIsValidRetry:
    """Tests for retry count validation."""

    def test_valid_integer(self):
        assert is_valid_retry(0) is True
        assert is_valid_retry(1) is True
        assert is_valid_retry(5) is True

    def test_valid_float_integer(self):
        assert is_valid_retry(1.0) is True
        assert is_valid_retry(0.0) is True

    def test_boolean_rejected(self):
        assert is_valid_retry(True) is False
        assert is_valid_retry(False) is False

    def test_negative_rejected(self):
        assert is_valid_retry(-1) is False

    def test_non_integer_float_rejected(self):
        assert is_valid_retry(1.5) is False
        assert is_valid_retry(2.7) is False

    def test_nan_rejected(self):
        assert is_valid_retry(float("nan")) is False

    def test_infinity_rejected(self):
        assert is_valid_retry(float("inf")) is False

    def test_non_numeric_rejected(self):
        assert is_valid_retry("1") is False
        assert is_valid_retry(None) is False


class TestNormalizeStatus:
    """Tests for status normalization."""

    def test_normalizes_passed_to_pass(self):
        assert normalize_status("passed") == "pass"
        assert normalize_status("Passed") == "pass"
        assert normalize_status("PASSED") == "pass"

    def test_normalizes_failed_to_fail(self):
        assert normalize_status("failed") == "fail"
        assert normalize_status("Failed") == "fail"

    def test_pass_unchanged(self):
        assert normalize_status("pass") == "pass"
        assert normalize_status("fail") == "fail"

    def test_other_statuses_lowercased(self):
        assert normalize_status("error") == "error"
        assert normalize_status("REVIEW") == "review"

    def test_non_string_returns_unknown(self):
        assert normalize_status(123) == "unknown"
        assert normalize_status(None) == "unknown"
        assert normalize_status(True) == "unknown"

    def test_empty_string_returns_unknown(self):
        assert normalize_status("") == "unknown"
        assert normalize_status("   ") == "unknown"

    def test_strips_whitespace(self):
        assert normalize_status(" pass ") == "pass"


class TestSafeText:
    """Tests for safe_text function."""

    def test_valid_string(self):
        assert safe_text("hello") == "hello"

    def test_strips_whitespace(self):
        assert safe_text("  hello  ") == "hello"

    def test_non_string_returns_default(self):
        assert safe_text(123) == "unknown"
        assert safe_text(None) == "unknown"

    def test_empty_string_returns_default(self):
        assert safe_text("") == "unknown"
        assert safe_text("   ") == "unknown"

    def test_custom_default(self):
        assert safe_text("", default="N/A") == "N/A"
        assert safe_text(123, default="fallback") == "fallback"


class TestSafeList:
    """Tests for safe_list function."""

    def test_valid_list(self):
        assert safe_list([1, 2, 3]) == [1, 2, 3]

    def test_non_list_returns_empty(self):
        assert safe_list("hello") == []
        assert safe_list(None) == []
        assert safe_list({"a": 1}) == []


class TestCalculateSummary:
    """Tests for summary calculation."""

    def test_empty_reports(self):
        assert calculate_summary([]) == {}

    def test_basic_summary(self):
        reports = [
            {"status": "pass", "score": 0.9, "retry_count": 0, "category": "weather"},
            {"status": "fail", "score": 0.3, "retry_count": 1, "category": "weather"},
            {"status": "pass", "score": 1.0, "retry_count": 0, "category": "attractions"},
        ]
        summary = calculate_summary(reports)
        assert summary["total_runs"] == 3
        assert summary["passed"] == 2
        assert summary["failed"] == 1
        assert summary["errors"] == 0
        assert summary["pass_rate"] == pytest.approx(200 / 3, rel=0.01)
        assert summary["avg_score"] == pytest.approx(0.733, rel=0.01)
        assert summary["avg_retry"] == pytest.approx(1 / 3, rel=0.01)

    def test_status_normalization_in_summary(self):
        """Verify 'passed' is normalized to 'pass' and not double-counted."""
        reports = [
            {"status": "passed"},
            {"status": "pass"},
        ]
        summary = calculate_summary(reports)
        assert summary["passed"] == 2
        assert "passed" not in summary["status_counts"]

    def test_invalid_scores_excluded(self):
        reports = [
            {"status": "pass", "score": 0.8},
            {"status": "pass", "score": True},  # bool should be rejected
            {"status": "pass", "score": float("nan")},  # NaN should be rejected
            {"status": "pass", "score": float("inf")},  # infinity should be rejected
            {"status": "pass", "score": 1.5},  # out of range
            {"status": "pass", "score": -0.1},  # out of range
        ]
        summary = calculate_summary(reports)
        assert summary["valid_scores_count"] == 1
        assert summary["avg_score"] == 0.8

    def test_invalid_retry_counts_excluded(self):
        reports = [
            {"status": "pass", "retry_count": 0},
            {"status": "pass", "retry_count": True},  # bool rejected
            {"status": "pass", "retry_count": 1.5},  # non-integer float rejected
            {"status": "pass", "retry_count": -1},  # negative rejected
            {"status": "pass", "retry_count": 2},
        ]
        summary = calculate_summary(reports)
        assert summary["valid_retry_count"] == 2
        assert summary["avg_retry"] == pytest.approx(1.0)

    def test_safety_violations_counted(self):
        reports = [
            {"status": "pass", "safety_violations": []},
            {"status": "pass", "safety_violations": [
                {"type": "PII", "severity": "high", "message": "data leak"}
            ]},
            {"status": "pass", "safety_violations": [
                {"type": "PII", "severity": "high", "message": "data leak"},
                {"type": "prompt_injection", "severity": "critical", "message": "injection"}
            ]},
        ]
        summary = calculate_summary(reports)
        assert summary["safety_violations"] == 3
        assert summary["reports_with_safety_data"] == 3
        assert summary["reports_with_violations"] == 2
        assert summary["violation_types"] == {"PII": 2, "prompt_injection": 1}
        assert summary["violation_severities"] == {"high": 2, "critical": 1}

    def test_non_dict_reports_skipped(self):
        reports = [
            {"status": "pass"},
            "invalid",
            123,
            None,
        ]
        summary = calculate_summary(reports)
        assert summary["total_runs"] == 1
        assert summary["passed"] == 1

    def test_tool_usage_counted(self):
        reports = [
            {"status": "pass", "tool_calls": [
                {"name": "get_weather", "arguments": {"city": "Taitung"}},
                {"name": "get_weather", "arguments": {"city": "Taipei"}},
            ]},
            {"status": "pass", "tool_calls": [
                {"name": "search_attractions", "arguments": {"city": "Taitung"}},
            ]},
            {"status": "pass", "tool_calls": "invalid"},
        ]
        summary = calculate_summary(reports)
        assert summary["tool_usage"] == {"get_weather": 2, "search_attractions": 1}

    def test_tool_with_no_name_excluded(self):
        reports = [
            {"status": "pass", "tool_calls": [
                {"name": "get_weather"},
                {"arguments": {}},  # no name
                {"name": ""},  # empty name
                {"name": "unknown"},  # should be excluded
            ]},
        ]
        summary = calculate_summary(reports)
        assert summary["tool_usage"] == {"get_weather": 1}

    def test_llm_judge_counted(self):
        reports = [
            {"status": "pass", "evaluator": "llm_judge"},
            {"status": "pass", "evaluator": "deterministic"},
            {"status": "pass"},
        ]
        summary = calculate_summary(reports)
        assert summary["llm_judge_reports"] == 1


class TestApplyFilters:
    """Tests for report filtering."""

    def test_empty_reports(self):
        assert apply_filters([], ["pass"], ["weather"]) == []

    def test_no_filters_returns_all(self):
        reports = [{"status": "pass"}, {"status": "fail"}, {"status": "error"}]
        result = apply_filters(reports, [], [])
        assert len(result) == 3

    def test_status_filter(self):
        reports = [
            {"status": "pass"},
            {"status": "fail"},
            {"status": "error"},
        ]
        result = apply_filters(reports, ["pass"], [])
        assert len(result) == 1
        assert result[0]["status"] == "pass"

    def test_status_filter_normalizes(self):
        """Filter should handle 'passed' -> 'pass' normalization."""
        reports = [
            {"status": "passed"},
            {"status": "pass"},
            {"status": "fail"},
        ]
        result = apply_filters(reports, ["pass"], [])
        assert len(result) == 2
        assert all(normalize_status(r.get("status")) == "pass" for r in result)

    def test_category_filter(self):
        reports = [
            {"status": "pass", "category": "weather"},
            {"status": "pass", "category": "attractions"},
            {"status": "pass", "category": "weather"},
        ]
        result = apply_filters(reports, [], ["weather"])
        assert len(result) == 2
        assert all(r["category"] == "weather" for r in result)

    def test_combined_filters(self):
        reports = [
            {"status": "pass", "category": "weather"},
            {"status": "fail", "category": "weather"},
            {"status": "pass", "category": "attractions"},
        ]
        result = apply_filters(reports, ["pass"], ["weather"])
        assert len(result) == 1
        assert result[0]["status"] == "pass"
        assert result[0]["category"] == "weather"

    def test_non_dict_reports_filtered_out(self):
        reports = [
            {"status": "pass"},
            "invalid",
            None,
        ]
        result = apply_filters(reports, [], [])
        assert len(result) == 1


class TestLoadEvaluationData:
    """Tests for loading evaluation data from directories."""

    def test_nonexistent_directory(self):
        result = load_evaluation_data("/nonexistent/path/that/does/not/exist")
        assert result["reports"] == []
        assert result["summary"] == {}

    def test_load_valid_reports(self, tmp_path):
        # Create test reports
        report1 = {"id": "1", "query": "test1", "status": "pass", "score": 0.9, "category": "weather"}
        report2 = {"id": "2", "query": "test2", "status": "fail", "score": 0.5, "category": "weather"}

        with open(tmp_path / "report1.json", "w") as f:
            json.dump(report1, f)
        with open(tmp_path / "report2.json", "w") as f:
            json.dump(report2, f)

        result = load_evaluation_data(str(tmp_path))
        assert len(result["reports"]) == 2
        assert result["summary"]["total_runs"] == 2
        assert result["summary"]["passed"] == 1
        assert result["summary"]["failed"] == 1

    def test_invalid_json_skipped(self, tmp_path):
        # Valid report
        report1 = {"id": "1", "status": "pass", "score": 0.9}
        with open(tmp_path / "valid.json", "w") as f:
            json.dump(report1, f)

        # Invalid JSON
        with open(tmp_path / "invalid.json", "w") as f:
            f.write("{invalid json content")

        result = load_evaluation_data(str(tmp_path))
        assert len(result["reports"]) == 1

    def test_batch_report_unpacked(self, tmp_path):
        """Test that batch reports with 'results' array are properly unpacked."""
        batch_report = {
            "total": 2,
            "passed": 2,
            "failed": 0,
            "results": [
                {"id": "weather-001", "query": "test1", "status": "passed", "score": 1.0},
                {"id": "weather-002", "query": "test2", "status": "error", "error": "broken pipe"},
            ],
        }

        with open(tmp_path / "batch.json", "w") as f:
            json.dump(batch_report, f)

        result = load_evaluation_data(str(tmp_path))
        assert len(result["reports"]) == 2
        # "passed" should be normalized to "pass"
        statuses = [normalize_status(r.get("status")) for r in result["reports"]]
        assert statuses.count("pass") == 1
        assert statuses.count("error") == 1

    def test_non_dict_root_skipped(self, tmp_path):
        with open(tmp_path / "array.json", "w") as f:
            json.dump([1, 2, 3], f)

        with open(tmp_path / "valid.json", "w") as f:
            json.dump({"id": "1", "status": "pass"}, f)

        result = load_evaluation_data(str(tmp_path))
        assert len(result["reports"]) == 1


class TestFilteredSummaryConsistency:
    """Test that filtered data summary is consistent with filtered reports."""

    def test_filtered_data_summary_matches_filtered_reports(self):
        reports = [
            {"status": "pass", "score": 0.9, "category": "weather"},
            {"status": "fail", "score": 0.3, "category": "weather"},
            {"status": "pass", "score": 1.0, "category": "attractions"},
        ]

        # Filter to only weather category
        filtered = apply_filters(reports, [], ["weather"])
        summary = calculate_summary(filtered)

        assert summary["total_runs"] == 2
        assert summary["passed"] == 1
        assert summary["failed"] == 1
        assert summary["pass_rate"] == 50.0

    def test_empty_filtered_summary(self):
        reports = [{"status": "pass", "category": "weather"}]
        filtered = apply_filters(reports, [], ["attractions"])
        summary = calculate_summary(filtered)
        assert summary == {}


class TestEmptyResultHandling:
    """Test handling of empty filtered results and invalid reports."""

    def test_calculate_summary_empty(self):
        result = calculate_summary([])
        assert result == {}

    def test_apply_filters_empty_all(self):
        result = apply_filters([], [], [])
        assert result == []

    def test_apply_filters_no_match(self):
        reports = [{"status": "pass", "category": "weather"}]
        result = apply_filters(reports, ["fail"], ["weather"])
        assert result == []


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
