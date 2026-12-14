"""Kilo AI LLM client implementation - using only specified Kilo models."""

import os
import logging
from typing import List, Optional
from openai import OpenAI

from .types import (
    LLMClient,
    LLMMessage,
    LLMResponse,
    LLMTool,
    LLMConfig,
)

logger = logging.getLogger(__name__)

_LLM_CALL_LOG = []


def get_llm_call_log():
    return list(_LLM_CALL_LOG)


def clear_llm_call_log():
    _LLM_CALL_LOG.clear()


KILO_MODELS = [
    "nvidia/nemotron-3.5-super-vl:free",
    "nvidia/nemotron-3-ultra-550b-a55b:free",
    "kilo-auto/free",
]


class KiloClient(LLMClient):
    def __init__(self, config: LLMConfig):
        self.config = config
        self.client = OpenAI(
            api_key=config.kilo_api_key or config.api_key,
            base_url=config.base_url or "https://ai-gateway.kilo.ai/api/v1",
            timeout=config.timeout,
            max_retries=0,
        )
        self._model = config.model
        self._kilo_api_key = config.kilo_api_key or os.getenv("KILO_API_KEY")

    def _get_client_for_model(self, model: str):
        return self.client

    def complete(
        self,
        messages: List[LLMMessage],
        tools: List = None,
        temperature: float = 0.3,
        max_tokens: Optional[int] = None,
        tool_choice: str = "auto",
    ) -> "LLMResponse":
        from src.llm.types import LLMResponse

        openai_messages = [msg.to_dict() for msg in messages]

        openai_tools = None
        if tools:
            openai_tools = [tool.to_dict() for tool in tools]

        kwargs = {
            "model": self._model,
            "messages": openai_messages,
            "temperature": temperature,
            "timeout": self.config.timeout,
        }
        if max_tokens is not None:
            kwargs["max_tokens"] = max_tokens
        if openai_tools:
            kwargs["tools"] = openai_tools
            kwargs["tool_choice"] = tool_choice

        try:
            response = self.client.chat.completions.create(**kwargs)

            if not response.choices or not response.choices[0].message:
                raise RuntimeError(f"LLM 回傳異常 (無 choices 或 message): {response}")

            message = response.choices[0].message

            tool_calls = []
            if message.tool_calls:
                for tc in message.tool_calls:
                    tool_calls.append({
                        "id": tc.id,
                        "type": tc.type,
                        "function": {
                            "name": tc.function.name,
                            "arguments": tc.function.arguments,
                        }
                    })

            return LLMResponse(
                content=message.content,
                tool_calls=tool_calls,
                finish_reason=response.choices[0].finish_reason,
                model=response.model,
                usage={
                    "prompt_tokens": response.usage.prompt_tokens if response.usage else 0,
                    "completion_tokens": response.usage.completion_tokens if response.usage else 0,
                    "total_tokens": response.usage.total_tokens if response.usage else 0,
                },
                raw=response,
            )

        except Exception as e:
            raise RuntimeError(f"LLM API 呼叫失敗: {e}")

    def get_model_name(self) -> str:
        return self._model


def create_llm_client(
    model: str = None,
    api_key: str = None,
    base_url: str = None,
    timeout: float = 30.0,
    max_retries: int = 0,
    temperature: float = 0.3,
    max_tokens: int = 1024,
    kilo_api_key: str = None,
) -> "KiloClient":
    from src.llm.types import LLMConfig

    config = LLMConfig(
        model=model or os.getenv("KILO_MODEL", "nvidia/nemotron-3.5-super-vl:free"),
        base_url=base_url or os.getenv("KILO_BASE_URL", "https://ai-gateway.kilo.ai/api/v1"),
        api_key=api_key or os.getenv("KILO_API_KEY"),
        timeout=timeout,
        max_retries=max_retries,
        temperature=temperature,
        max_tokens=max_tokens,
        kilo_api_key=kilo_api_key,
    )

    if not config.api_key:
        raise ValueError("KILO_API_KEY not set")

    return KiloClient(config)
