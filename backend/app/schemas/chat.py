"""Chat and conversation schemas."""

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field


class ChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=5000, description="使用者訊息")
    conversation_id: str | None = Field(default=None, description="對話 ID")
    language: str = Field(default="zh-TW", description="回應語言")
    role: str = Field(default="local_guide", description="AI 角色（local_guide / professional_cs / cultural_expert）")
    output_format: str = Field(default="markdown_output", description="輸出格式（markdown_output / structured_text / json_output）")
    prompt_strategy: str = Field(default="minimal", description="提示詞策略（minimal / rule_based / react）")


class ChatResponse(BaseModel):
    conversation_id: str
    run_id: str
    status: str
    answer: str
    structured_data: dict[str, Any] = Field(default_factory=dict)
    execution: dict[str, Any] = Field(default_factory=dict)


class ConversationBase(BaseModel):
    title: str | None = None


class ConversationCreate(ConversationBase):
    session_id: str | None = None


class ConversationResponse(ConversationBase):
    id: str
    session_id: str
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class MessageBase(BaseModel):
    role: str
    content: str


class MessageResponse(MessageBase):
    id: str
    conversation_id: str
    created_at: datetime

    model_config = {"from_attributes": True}


class ConversationDetailResponse(ConversationResponse):
    messages: list[MessageResponse] = Field(default_factory=list)
