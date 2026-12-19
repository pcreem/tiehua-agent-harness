"""Agent Core behaviour tests.

Covers P0/P1 correctness areas:
- attraction keyword hit-ratio filtering (not all-required)
- tool-result usability validation
- language code consistency
- multi-intent result integration (no result lost)
- retry lifecycle (no duplicate tool execution)
- empty / duplicate result handling
- language switching
"""

from typing import Any, Dict, List
from unittest.mock import Mock

import pytest

from src.agent_core.agent_core import (
    AgentCore,
    RequiredToolsTracker,
    ToolResultValidator,
)
from src.agent_core.language_manager import LanguageManager, language_manager
from src.state import AgentState, initialize_state
from src.llm.types import LLMResponse


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

class FakeLLMClient:
    """LLM client that returns canned responses from a queue."""

    def __init__(self, responses: List[LLMResponse]):
        self._responses = list(responses)
        self.calls: List[Any] = []

    def get_model_name(self) -> str:
        return "test-model"

    def complete(self, messages, tools=None, temperature=0.3, max_tokens=None,
                 tool_choice="auto") -> LLMResponse:
        self.calls.append((messages, tools))
        if not self._responses:
            return LLMResponse(content="", tool_calls=[], finish_reason="stop")
        return self._responses.pop(0)


def _tool_call(name: str, arguments: Dict[str, Any], call_id: str = "call_1") -> Dict[str, Any]:
    import json
    return {
        "id": call_id,
        "type": "function",
        "function": {"name": name, "arguments": json.dumps(arguments, ensure_ascii=False)},
    }


def make_agent(llm_responses: List[LLMResponse], tool_results: Dict[str, Dict[str, Any]]):
    """Build an AgentCore with a fake LLM client and a fake tool executor."""
    llm_client = FakeLLMClient(llm_responses)
    agent = AgentCore(llm_client=llm_client, api_key="test-key", max_tool_calls=4)

    def fake_execute(name: str, args: Dict[str, Any]) -> Dict[str, Any]:
        result = dict(tool_results.get(name, {"success": False, "error_type": "unknown_tool"}))
        result["city"] = result.get("city", "台北市")
        return result

    agent._tool_executor.execute = Mock(side_effect=fake_execute)  # type: ignore[method-assign]
    return agent, llm_client


def weather_result(city: str = "台北市") -> Dict[str, Any]:
    return {
        "success": True,
        "city": city,
        "temperature": 26,
        "weather_description": "晴朗",
        "precipitation_probability": 30,
        "source": "open-meteo",
        "daily_forecast": [],
    }


def attraction_result(results: List[Dict[str, Any]], city: str = "台北市") -> Dict[str, Any]:
    return {
        "success": True,
        "city": city,
        "category": "",
        "results": results,
        "metadata": {"searched_districts": ["士林區"]},
    }


ATTRACTIONS = [
    {
        "name": "士林官邸",
        "district": "士林區",
        "description": "前總統官邸，園區廣闊，適合散步。",
        "tags": ["官邸", "歷史"],
    },
    {
        "name": "圓山公園",
        "district": "士林區",
        "description": "鄰近圓山捷運站，適合親子野餐。",
        "tags": ["公園", "親子"],
    },
]


# ---------------------------------------------------------------------------
# P0-2: keyword hit-ratio filtering
# ---------------------------------------------------------------------------

def test_filter_attractions_does_not_require_all_keywords():
    """At least half of keywords must match (not all)."""
    results = [{"name": "A", "district": "士林區", "description": "親子公園", "tags": []}]
    # Two keywords, only one present -> should still match (1 of 2 >= 1 required).
    filtered = RequiredToolsTracker.filter_attractions(
        results, ["士林區"], None, "親子 博物館"
    )
    assert len(filtered) == 1

    # Neither keyword present -> no match.
    filtered = RequiredToolsTracker.filter_attractions(
        results, ["士林區"], None, "餐廳 美食"
    )
    assert len(filtered) == 0


def test_filter_attractions_district_and_category():
    results = [
        {"name": "A", "district": "士林區", "category": "溫泉類", "description": "溫泉", "tags": []},
        {"name": "B", "district": "信義區", "category": "溫泉類", "description": "溫泉", "tags": []},
    ]
    filtered = RequiredToolsTracker.filter_attractions(results, ["士林區"], "溫泉類", None)
    assert len(filtered) == 1
    assert filtered[0]["name"] == "A"


# ---------------------------------------------------------------------------
# P1-9 / Validator: usability
# ---------------------------------------------------------------------------

def test_validator_weather_usable():
    assert ToolResultValidator.is_usable("get_weather", weather_result()) is True
    assert ToolResultValidator.is_usable("get_weather", {"success": True, "city": ""}) is False
    assert ToolResultValidator.is_usable("get_weather", {"success": False}) is False


def test_validator_attraction_usable():
    assert ToolResultValidator.is_usable("search_attractions", attraction_result(ATTRACTIONS)) is True
    assert ToolResultValidator.is_usable("search_attractions", {"success": True, "results": []}) is False


# ---------------------------------------------------------------------------
# P1-8: language consistency
# ---------------------------------------------------------------------------

def test_resolve_language_matches_language_manager():
    """Standard codes are stable across resolve() calls (instance & class)."""
    lm = LanguageManager()
    for code in ["zh-TW", "en", "ja", "zh-CN"]:
        assert lm.resolve(code) == language_manager.resolve(code)
    # Unknown falls back to default.
    assert lm.resolve("xx") == "zh-TW"
    # detect_language returns a standard resolvable code.
    assert lm.resolve(LanguageManager.detect_language("台北天氣")) == "zh-TW"
    assert lm.resolve(LanguageManager.detect_language("hello")) == "en"


# ---------------------------------------------------------------------------
# P0-3: multi-intent result integration (no result lost)
# ---------------------------------------------------------------------------

def test_multi_intent_integrates_both_tool_results():
    """Weather + attraction results are both reflected in the answer."""
    weather_call = _tool_call("get_weather", {"city": "台北市", "forecast_days": 3})
    attraction_call = _tool_call("search_attractions", {"city": "台北市", "district": "士林區"})
    llm_responses = [
        LLMResponse(tool_calls=[weather_call, attraction_call]),
        LLMResponse(content="綜合回答", tool_calls=[], finish_reason="stop"),
    ]
    agent, llm_client = make_agent(
        llm_responses,
        {
            "get_weather": weather_result(),
            "search_attractions": attraction_result(ATTRACTIONS),
        },
    )
    state = initialize_state("台北天氣與士林區景點")
    state.metadata["user_language"] = "zh-TW"
    agent.run_with_state(state)

    # Both tools executed.
    names = [tr["name"] for tr in state.tool_results]
    assert "get_weather" in names
    assert "search_attractions" in names

    # Answer is synthesized from tool data (not the direct mock text).
    assert "士林官邸" in state.answer or "圓山公園" in state.answer
    assert "晴朗" in state.answer or "26" in state.answer


def test_multi_intent_weather_only_when_attraction_fails():
    """If attraction returns empty, weather result is still used (not lost)."""
    llm_responses = [
        LLMResponse(tool_calls=[_tool_call("get_weather", {"city": "台北市"})]),
        LLMResponse(content="天氣回答", tool_calls=[], finish_reason="stop"),
    ]
    agent, _ = make_agent(
        llm_responses,
        {
            "get_weather": weather_result(),
            "search_attractions": {"success": True, "results": [], "metadata": {}},
        },
    )
    state = initialize_state("台北天氣")
    agent.run_with_state(state)
    assert "晴朗" in state.answer or "26" in state.answer


# ---------------------------------------------------------------------------
# P0-4: retry lifecycle - no duplicate execution
# ---------------------------------------------------------------------------

def test_retry_executes_each_tool_at_most_once():
    """A successful tool is not re-executed by the retry path."""
    exec_counts: Dict[str, int] = {"get_weather": 0, "search_attractions": 0}

    def counting_execute(name: str, args: Dict[str, Any]) -> Dict[str, Any]:
        exec_counts[name] += 1
        return weather_result() if name == "get_weather" else attraction_result(ATTRACTIONS)

    agent = AgentCore(
        llm_client=FakeLLMClient([
            LLMResponse(tool_calls=[_tool_call("get_weather", {})]),
            LLMResponse(content="回答", tool_calls=[], finish_reason="stop"),
        ]),
        api_key="test-key",
        max_tool_calls=4,
    )
    agent._tool_executor.execute = Mock(side_effect=counting_execute)  # type: ignore[method-assign]
    state = initialize_state("台北天氣")
    agent.run_with_state(state)
    assert exec_counts["get_weather"] == 1


# ---------------------------------------------------------------------------
# P2-15: empty results -> fallback
# ---------------------------------------------------------------------------

def test_empty_tool_results_uses_fallback():
    """All tools fail/empty -> fallback message, not a crash."""
    agent = AgentCore(
        llm_client=FakeLLMClient([
            LLMResponse(content="", tool_calls=[], finish_reason="stop"),
        ]),
        api_key="test-key",
        max_tool_calls=4,
    )
    # Tool returns empty/unusable -> tracker unmet -> fallback.
    agent._tool_executor.execute = Mock(  # type: ignore[method-assign]
        side_effect=lambda name, args: {"success": True, "results": []}
        if name == "search_attractions" else {"success": False}
    )
    state = initialize_state("士林區景點")
    agent.run_with_state(state)
    assert state.answer is not None and len(state.answer) > 0


# ---------------------------------------------------------------------------
# P2-15: duplicate results dedup
# ---------------------------------------------------------------------------

def test_duplicate_attraction_results_deduped():
    """Same attraction returned twice is shown once."""
    dup = ATTRACTIONS + [dict(ATTRACTIONS[0])]
    llm_responses = [
        LLMResponse(tool_calls=[_tool_call("search_attractions", {})]),
        LLMResponse(content="回答", tool_calls=[], finish_reason="stop"),
    ]
    agent, _ = make_agent(
        llm_responses,
        {"search_attractions": attraction_result(dup)},
    )
    state = initialize_state("士林區景點")
    agent.run_with_state(state)
    # Dedup by name: 士林官邸 appears once.
    count = state.answer.count("士林官邸")
    assert count == 1


# ---------------------------------------------------------------------------
# P2-15: language switching
# ---------------------------------------------------------------------------

def test_language_switching_sets_resolved_code():
    """user_language metadata is resolved to a standard code."""
    agent = AgentCore(
        llm_client=FakeLLMClient([LLMResponse(content="x", tool_calls=[], finish_reason="stop")]),
        api_key="test-key",
    )
    state = initialize_state("hello")
    state.metadata["user_language"] = "en"
    agent._resolve_language(state)
    assert state.language == "en"

    state2 = initialize_state("你好")
    state2.metadata["user_language"] = "ja"
    agent._resolve_language(state2)
    assert state2.language == "ja"

    # Auto-detect Chinese.
    state3 = initialize_state("台北天氣")
    agent._resolve_language(state3)
    assert state3.language == "zh-TW"
