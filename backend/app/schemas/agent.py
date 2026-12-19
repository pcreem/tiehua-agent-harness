"""Agent Lab schemas."""

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field


class EvaluationItem(BaseModel):
    name: str
    passed: bool
    score: float | None = None
    reason: str | None = None


class EvaluationResult(BaseModel):
    status: str
    items: list[EvaluationItem]
    retry_recommended: bool
    hard_fail: bool = False


class RunStatus(str):
    PENDING = "pending"
    RUNNING = "running"
    EVALUATING = "evaluating"
    RETRYING = "retrying"
    PASSED = "passed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class AgentRunResponse(BaseModel):
    run_id: str
    conversation_id: str | None = None
    status: str
    evaluation_status: str | None = None
    evaluation_score: float | None = None
    prompt_strategy: str | None = None
    test_case_id: str | None = None
    query: str
    answer: str = ""
    tool_calls: list[dict[str, Any]] = Field(default_factory=list)
    tool_results: list[dict[str, Any]] = Field(default_factory=list)
    evaluation: EvaluationResult | None = None
    retry_count: int = 0
    duration_ms: int = 0
    created_at: datetime


class AgentRunListResponse(BaseModel):
    items: list[AgentRunResponse]
    total: int


class AgentMetricsResponse(BaseModel):
    total_runs: int
    success_rate: float
    average_duration_ms: float
    average_tool_calls: float
    retry_rate: float
    fallback_rate: float
    error_rate: float
    tool_usage: dict[str, int]
    status_distribution: dict[str, int]
    intent_distribution: dict[str, int]


class TraceEventResponse(BaseModel):
    id: str
    run_id: str
    sequence: int
    event_type: str
    node_name: str | None = None
    payload: dict[str, Any] | None = None
    timestamp: datetime
    duration_ms: int | None = None

    model_config = {"from_attributes": True}


class ToolExecutionResponse(BaseModel):
    id: str
    run_id: str
    tool_name: str
    input: str | None = None
    output: str | None = None
    status: str
    error_code: str | None = None
    duration_ms: int | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None

    model_config = {"from_attributes": True}


class EvaluationResponse(BaseModel):
    id: str
    run_id: str
    status: str
    score: float | None = None
    result: list[dict[str, Any]] | None = None
    hard_fail: bool = False
    retry_recommended: bool = False
    created_at: datetime

    model_config = {"from_attributes": True}


class AgentTestRunRequest(BaseModel):
    query: str = Field(..., min_length=1, max_length=5000, description="測試查詢")
    language: str = Field(default="zh-TW", description="回應語言")


class AgentTestRunResponse(BaseModel):
    run_id: str
    status: str
    conversation_id: str | None = None
