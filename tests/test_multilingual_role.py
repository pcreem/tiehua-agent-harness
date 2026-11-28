"""Regression tests for multilingual + role answer synthesis.

Covers the fix for: the common tool-success path ignored the UI-selected
language/role and always synthesised with a fixed Traditional Chinese
在地導遊 prompt. These tests exercise AgentCore directly with a mocked LLM
client so no network is required.
"""

import json
from unittest.mock import MagicMock, patch

import pytest

from src.agent_core.agent_core import AgentCore
from src.llm.types import LLMMessage, LLMResponse
from src.state import AgentState


def _mock_client(captured: dict, content: str = "模擬的答案"):
    """Mock LLM client that records the messages it receives."""
    client = MagicMock()
    client.get_model_name.return_value = "mock-model"

    def complete(messages, tools=None, temperature=0.3, max_tokens=None, tool_choice="auto"):
        captured["system_prompt"] = None
        captured["user_query"] = None
        for m in messages:
            if getattr(m, "role", None) == "system":
                captured["system_prompt"] = m.content
            elif getattr(m, "role", None) == "user":
                captured["user_query"] = m.content
        return LLMResponse(content=content, tool_calls=[], finish_reason="stop", model="mock-model")

    client.complete.side_effect = complete
    return client


def _state(query: str, language: str, role: str, with_tools: bool = True) -> AgentState:
    state = AgentState(query=query, language=language, metadata={"role": role})
    state.add_message("user", query)
    if with_tools:
        state.add_tool_call(
            "get_weather", {"city": "Taipei", "language": language}, "call_1"
        )
        state.add_tool_result(
            "get_weather",
            {"city": "Taipei"},
            {
                "success": True,
                "city": "Taipei",
                "temperature": 26,
                "weather_description": "多雲",
                "precipitation_probability": 30,
            },
            "call_1",
        )
        state.add_tool_call(
            "search_attractions",
            {"city": "Taipei", "category": "sightseeing", "language": language},
            "call_2",
        )
        state.add_tool_result(
            "search_attractions",
            {"city": "Taipei"},
            {
                "success": True,
                "city": "Taipei",
                "category": "sightseeing",
                "results": [
                    {"name": "臺北 101", "district": "信義區"},
                    {"name": "中正紀念堂", "district": "中正區"},
                ],
            },
            "call_2",
        )
    return state


LANGUAGE_MARKER = {"zh-TW": "繁體中文", "en": "English", "ja": "日本語"}
ROLE_MARKER = {
    "local_guide": "在地導遊",
    "professional_cs": "專業客服",
    "cultural_expert": "文化專家",
}


@pytest.mark.parametrize("role", ["local_guide", "professional_cs", "cultural_expert"])
@pytest.mark.parametrize("language", ["zh-TW", "en", "ja"])
def test_synthesize_answer_honours_language_and_role(role, language):
    captured = {}
    agent = AgentCore(api_key="test-key", llm_client=_mock_client(captured))

    state = _state("What is the weather in Taipei and what attractions should I visit?", language, role)
    answer = agent._synthesize_answer(state)

    assert answer and answer.strip(), f"empty answer for role={role} language={language}"
    system_prompt = captured["system_prompt"] or ""
    assert LANGUAGE_MARKER[language] in system_prompt, (
        f"language directive missing for {language}: {system_prompt[:200]}"
    )
    assert ROLE_MARKER[role] in system_prompt, (
        f"role missing for {role}: {system_prompt[:200]}"
    )
    assert "全文不得使用其他語言" in system_prompt or "最終回答語言" in system_prompt


def test_synthesize_answer_no_tool_data_returns_localized_message():
    for language, start in [
        ("zh-TW", "抱歉"),
        ("en", "Sorry"),
        ("ja", "申し訳"),
    ]:
        agent = AgentCore(api_key="test-key", llm_client=_mock_client({}, content="unused"))
        state = _state(" Taipei weather ", language, "local_guide", with_tools=False)
        # Drop any tool results to simulate empty context
        state.tool_results = []
        state.tool_calls = []
        answer = agent._synthesize_answer(state)
        assert answer.startswith(start), f"unexpected localized message for {language}: {answer!r}"


def test_tool_language_arg_is_forced_from_state():
    """The LLM-called tool path must override `language` with state.language."""
    captured_args = {}

    def fake_execute_tool(name, args):
        captured_args[name] = args
        return {"success": True, "city": "Taipei", "temperature": 26}

    responses = [
        LLMResponse(
            content="查天氣",
            tool_calls=[
                {
                    "id": "call_1",
                    "type": "function",
                    "function": {"name": "get_weather", "arguments": "{}"},
                }
            ],
            finish_reason="tool_calls",
            model="mock",
        ),
        LLMResponse(content="最終回答", tool_calls=[], finish_reason="stop", model="mock"),
    ]
    mock_client = MagicMock()
    mock_client.get_model_name.return_value = "mock"
    mock_client.complete.side_effect = responses

    agent = AgentCore(api_key="test-key", llm_client=mock_client, max_tool_calls=2)
    with patch.object(agent, "_execute_tool", side_effect=fake_execute_tool):
        state = AgentState(query=" Taipei weather ", language="ja", metadata={"role": "local_guide"})
        state.add_message("user", state.query)
        result = agent.run_with_state(state)

    assert "get_weather" in captured_args, captured_args
    assert captured_args["get_weather"].get("language") == "ja", captured_args
    assert result.answer and result.answer.strip()
