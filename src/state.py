"""Agent State Management

Centralized state container for the Agent Harness.
All execution flow revolves around this state object.
"""

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional
from datetime import datetime
import copy


@dataclass
class AgentState:
    """Centralized state for Agent Harness execution.

    All Harness execution flow revolves around this state object.
    """

    # Original user query
    query: str = ""

    # Conversation history (system, user, assistant, tool messages)
    messages: List[Dict[str, Any]] = field(default_factory=list)

    # Tool execution history
    tool_calls: List[Dict[str, Any]] = field(default_factory=list)
    tool_results: List[Dict[str, Any]] = field(default_factory=list)

    # Retrieved documents (for future RAG integration)
    retrieved_docs: List[Dict[str, Any]] = field(default_factory=list)

    # Final answer from LLM
    answer: Optional[str] = None

    # Evaluation result from Evaluator
    evaluation: Optional[Dict[str, Any]] = None

    # Structured feedback from Evaluator
    feedback: List[str] = field(default_factory=list)

    # Tool execution loop tracking (for max_tool_calls limit)
    tool_loop_count: int = 0

    # Error tracking
    last_error: Optional[Dict[str, Any]] = None

    # Formal version fields (P0)
    run_id: str = field(default_factory=lambda: "")
    attempt: int = 0
    max_retries: int = 1
    status: str = "running"  # running, passed, failed, fallback, rejected, review_pending
    metadata: Dict[str, Any] = field(default_factory=dict)

    # Execution status constants (taxonomy per product requirements).
    # SUCCESS        - 找到符合條件的景點，且回答有資料支持
    # PARTIAL_SUCCESS- 找到相關景點，但部分條件無法確認
    # NO_DATA        - 已完成合理搜尋，仍沒有符合條件的資料（不應進入無限 Retry）
    # TOOL_ERROR     - 資料庫連線失敗、SQL 錯誤或 Timeout（可依錯誤類型進行有限次 Retry）
    # BLOCKED        - 安全攔截（維持終端狀態，不進入 Retry）
    STATUS_SUCCESS = "success"
    STATUS_PARTIAL_SUCCESS = "partial_success"
    STATUS_NO_DATA = "no_data"
    STATUS_TOOL_ERROR = "tool_error"
    STATUS_BLOCKED = "blocked"
    STATUS_FAILED = "failed"
    STATUS_OUT_OF_SCOPE = "out_of_scope"
    STATUS_RUNNING = "running"

    # Safety fields
    safety_violations: List[Dict[str, Any]] = field(default_factory=list)

    # Human-in-the-loop review fields
    human_review_decision: Optional[str] = None  # approve | reject | unresolved
    review_status: str = "none"  # none, pending, approved, rejected, unresolved

    # Multilingual & Intent fields (P1)
    language: str = "zh-TW"          # Detected/selected language: zh-TW, en, ja
    user_intent: str = "unknown"     # Classified intent: weather, attraction, hotel, restaurant, event, transport, general, mixed
    intent_confidence: float = 0.0   # Confidence score for intent classification

    # Conversation memory for multi-turn dialogue (P2)
    conversation_memory: Dict[str, Any] = field(default_factory=dict)  # Summary & key entities
    conversation_turns: int = 0                               # Turn counter
    referenced_entities: List[str] = field(default_factory=list)  # Cities, attractions mentioned

    # Metadata
    created_at: str = field(default_factory=lambda: datetime.now().isoformat())
    updated_at: str = field(default_factory=lambda: datetime.now().isoformat())

    def update_timestamp(self):
        """Update the updated_at timestamp."""
        self.updated_at = datetime.now().isoformat()

    def add_message(self, role: str, content: str, **kwargs):
        """Add a message to conversation history."""
        msg = {"role": role, "content": content}
        msg.update(kwargs)
        self.messages.append(msg)
        self.update_timestamp()
        # Increment turn count for assistant messages
        if role == "assistant":
            self.conversation_turns += 1

    def update_conversation_memory(self, key: str, value: Any):
        """Update conversation memory with key-value pair (e.g., city, budget, preferences)."""
        self.conversation_memory[key] = value
        self.update_timestamp()

    def get_conversation_memory(self, key: str, default: Any = None) -> Any:
        """Get a value from conversation memory."""
        return self.conversation_memory.get(key, default)

    def add_referenced_entity(self, entity: str):
        """Add an entity (city, attraction name) to referenced entities list."""
        if entity and entity not in self.referenced_entities:
            self.referenced_entities.append(entity)
            self.update_timestamp()

    def get_memory_summary(self) -> str:
        """Get a human-readable summary of conversation memory for LLM context."""
        parts = []
        if self.conversation_turns > 0:
            parts.append(f"對話輪數：{self.conversation_turns}")
        if self.conversation_memory:
            mem_items = []
            for k, v in self.conversation_memory.items():
                mem_items.append(f"{k}：{v}")
            if mem_items:
                parts.append(f"已記錄資訊：{', '.join(mem_items)}")
        if self.referenced_entities:
            parts.append(f"提及過的地點/景點：{', '.join(self.referenced_entities)}")
        if not parts:
            return "（本次對話尚無歷史記憶）"
        return " | ".join(parts)

    def add_tool_call(self, name: str, arguments: Dict[str, Any], call_id: str):
        """Record a tool call."""
        self.tool_calls.append({
            "name": name,
            "arguments": arguments,
            "call_id": call_id,
            "timestamp": datetime.now().isoformat()
        })
        self.update_timestamp()

    def add_tool_result(self, name: str, arguments: Dict[str, Any], result: Dict[str, Any], call_id: str):
        """Record a tool execution result."""
        self.tool_results.append({
            "name": name,
            "arguments": arguments,
            "result": result,
            "call_id": call_id,
            "timestamp": datetime.now().isoformat()
        })
        self.update_timestamp()

    def set_answer(self, answer: str):
        """Set the final answer."""
        self.answer = answer
        self.update_timestamp()

    def set_evaluation(self, evaluation: Dict[str, Any]):
        """Set evaluation result."""
        self.evaluation = evaluation
        self.update_timestamp()

    def add_feedback(self, feedback: str):
        """Add structured feedback."""
        self.feedback.append(feedback)
        self.update_timestamp()

    def increment_tool_loop(self):
        """Increment tool execution loop counter."""
        self.tool_loop_count += 1
        self.update_timestamp()

    def increment_attempt(self):
        """Increment attempt counter for retry loop."""
        self.attempt += 1
        self.update_timestamp()

    def set_status(self, status: str):
        """Set execution status."""
        self.status = status
        self.update_timestamp()

    def set_error(self, error: Dict[str, Any]):
        """Record last error."""
        self.last_error = error
        self.update_timestamp()

    def get_tool_calls_by_name(self, name: str) -> List[Dict[str, Any]]:
        """Get all tool calls of a specific type."""
        return [tc for tc in self.tool_calls if tc["name"] == name]

    def get_latest_tool_result(self, name: str) -> Optional[Dict[str, Any]]:
        """Get the most recent result for a specific tool."""
        for tr in reversed(self.tool_results):
            if tr["name"] == name:
                return tr["result"]
        return None

    def get_tool_results(self, name: str) -> List[Dict[str, Any]]:
        """Get all results for a specific tool (newest first).

        Used to integrate results when the same tool is called multiple times
        (e.g. multi-intent or broad-search fallback), so earlier successful
        data is not lost.
        """
        return [
            tr["result"] for tr in reversed(self.tool_results)
            if tr["name"] == name
        ]

    def has_called_tool(self, name: str) -> bool:
        """Check if a specific tool has been called."""
        return any(tc["name"] == name for tc in self.tool_calls)

    def to_dict(self) -> Dict[str, Any]:
        """Convert state to dictionary (for serialization)."""
        return {
            "query": self.query,
            "messages": self.messages,
            "tool_calls": self.tool_calls,
            "tool_results": self.tool_results,
            "retrieved_docs": self.retrieved_docs,
            "answer": self.answer,
            "evaluation": self.evaluation,
            "feedback": self.feedback,
            "tool_loop_count": self.tool_loop_count,
            "retry_count": self.tool_loop_count,  # backward compat
            "last_error": self.last_error,
            "run_id": self.run_id,
            "attempt": self.attempt,
            "max_retries": self.max_retries,
            "status": self.status,
            "metadata": self.metadata,
            "language": self.language,
            "user_intent": self.user_intent,
            "intent_confidence": self.intent_confidence,
            "safety_violations": self.safety_violations,
            "human_review_decision": self.human_review_decision,
            "review_status": self.review_status,
            # Conversation memory fields
            "conversation_memory": self.conversation_memory,
            "conversation_turns": self.conversation_turns,
            "referenced_entities": self.referenced_entities,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "AgentState":
        """Create AgentState from dictionary."""
        # Support both tool_loop_count (new) and retry_count (legacy)
        tool_loop_count = data.get("tool_loop_count", data.get("retry_count", 0))
        state = cls(
            query=data.get("query", ""),
            messages=data.get("messages", []),
            tool_calls=data.get("tool_calls", []),
            tool_results=data.get("tool_results", []),
            retrieved_docs=data.get("retrieved_docs", []),
            answer=data.get("answer"),
            evaluation=data.get("evaluation"),
            feedback=data.get("feedback", []),
            tool_loop_count=data.get("tool_loop_count", data.get("retry_count", 0)),
            last_error=data.get("last_error"),
            run_id=data.get("run_id", ""),
            attempt=data.get("attempt", 0),
            max_retries=data.get("max_retries", 2),
            status=data.get("status", "running"),
            metadata=data.get("metadata", {}),
            language=data.get("language", "zh-TW"),
            user_intent=data.get("user_intent", "unknown"),
            intent_confidence=data.get("intent_confidence", 0.0),
            safety_violations=data.get("safety_violations", []),
            human_review_decision=data.get("human_review_decision"),
            review_status=data.get("review_status", "none"),
            conversation_memory=data.get("conversation_memory", {}),
            conversation_turns=data.get("conversation_turns", 0),
            referenced_entities=data.get("referenced_entities", []),
            created_at=data.get("created_at", datetime.now().isoformat()),
            updated_at=data.get("updated_at", datetime.now().isoformat()),
        )
        return state

    def copy(self) -> "AgentState":
        """Create a deep copy of the state."""
        return copy.deepcopy(self)


def initialize_state(query: str, max_retries: int = 1) -> AgentState:
    """Initialize a new AgentState with the user query.

    Args:
        query: The original user query
        max_retries: Maximum number of retries allowed

    Returns:
        Initialized AgentState with system prompt in messages
    """
    import uuid

    state = AgentState(
        query=query,
        max_retries=max_retries,
        run_id=str(uuid.uuid4())[:8],
        attempt=0,
        status="running",
        metadata={},
    )
    state.messages = []
    return state