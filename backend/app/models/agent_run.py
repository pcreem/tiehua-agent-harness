"""Agent run model."""

import uuid
import json
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.connection import Base


class AgentRun(Base):
    """A single Agent harness execution."""

    __tablename__ = "agent_runs"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: uuid.uuid4().hex)
    conversation_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("conversations.id", ondelete="SET NULL"), nullable=True
    )
    status: Mapped[str] = mapped_column(String(32), nullable=False)  # pending|running|evaluating|retrying|passed|failed|cancelled
    query: Mapped[str] = mapped_column(Text, default="", nullable=False)
    started_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    retry_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    evaluation_status: Mapped[str | None] = mapped_column(String(32), nullable=True)
    prompt_strategy: Mapped[str | None] = mapped_column(String(32), nullable=True)  # minimal / rule_based / react
    test_case_id: Mapped[str | None] = mapped_column(String(64), nullable=True)     # 對應測試案例 ID
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    answer: Mapped[str] = mapped_column(Text, default="", nullable=False)           # 最終回答文字（供 Agent Lab 詳情檢視）
    tool_calls: Mapped[list] = mapped_column(Text, default="[]", nullable=False)
    tool_results: Mapped[list] = mapped_column(Text, default="[]", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)

    conversation = relationship("Conversation", back_populates="agent_runs")
    trace_events = relationship("TraceEvent", back_populates="run", cascade="all, delete-orphan")
    tool_executions = relationship("ToolExecution", back_populates="run", cascade="all, delete-orphan")
    evaluations = relationship("Evaluation", back_populates="run", cascade="all, delete-orphan")

    @property
    def tool_calls_parsed(self) -> list:
        try:
            return json.loads(self.tool_calls) if self.tool_calls else []
        except (json.JSONDecodeError, TypeError):
            return []

    @property
    def tool_results_parsed(self) -> list:
        try:
            return json.loads(self.tool_results) if self.tool_results else []
        except (json.JSONDecodeError, TypeError):
            return []
