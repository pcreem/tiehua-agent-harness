"""Shared types for Harness Graph."""

from typing import Optional, List, TypedDict
from src.state import AgentState
from src.errors.models import ClassifiedError
from src.harness.retry import RetryDecision


class HarnessGraphState(TypedDict):
    """LangGraph state schema - extends AgentState with graph-specific fields.

    agent_state holds the authoritative AgentState (status, attempt, answer, ...).
    The remaining fields are graph-level bookkeeping used by nodes and routers.
    """

    agent_state: AgentState
    evaluation_result: Optional[dict]
    errors: List[ClassifiedError]
    retry_decision: Optional[RetryDecision]
    current_node: str
    execution_path: List[str]

    # Safety routing signals set by the input/output safety nodes.
    # One of: "allow" | "block" | "error" | None
    safety_action: Optional[str]
    # Structured safety decision metadata (violations, severity, actions) for auditing.
    safety_decision: Optional[dict]

    # Per-node safety decisions (one of: "allow" | "block" | "error" | None).
    input_safety_decision: Optional[dict]
    output_safety_decision: Optional[dict]
    human_review_decision: Optional[dict]
