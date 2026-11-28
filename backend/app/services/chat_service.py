"""Chat service - orchestrates Agent Harness execution and persistence."""

import asyncio
import json
import time
import uuid
from typing import Any, Callable, Optional

from app.core.logging import get_logger
from app.repositories.agent_run_repository import AgentRunRepository
from app.repositories.conversation_repository import ConversationRepository
from app.schemas.agent import EvaluationItem
from app.schemas.chat import ChatRequest, ChatResponse

logger = get_logger("services.chat")


class ChatService:
    def __init__(self, conversation_repo: ConversationRepository, agent_run_repo: AgentRunRepository):
        self.conversation_repo = conversation_repo
        self.agent_run_repo = agent_run_repo

    async def run(
        self,
        db,
        req: ChatRequest,
        emit: Optional[Callable[[dict], None]] = None,
    ) -> ChatResponse:
        conversation_id = req.conversation_id or str(uuid.uuid4())

        from app.models.session import Session
        from app.models.conversation import Conversation

        # Reuse existing conversation's session, or create a new one
        conv = db.get(Conversation, conversation_id)
        if conv is not None:
            sess = db.get(Session, conv.session_id)
            if sess is None:
                sess = Session(id=conv.session_id)
                db.add(sess)
                db.commit()
        else:
            session_id = str(uuid.uuid4())
            sess = Session(id=session_id)
            db.add(sess)
            db.commit()
            db.refresh(sess)
            conv = Conversation(id=conversation_id, session_id=session_id, title=req.message[:30])
            db.add(conv)
            db.commit()
            db.refresh(conv)

        def _emit(event: dict) -> None:
            if emit is not None:
                emit(event)

        # Persist user message
        self.conversation_repo.add_message(conversation_id, "user", req.message)

        # Run the agent harness (off the event loop)
        start = time.time()
        try:
            result = await asyncio.to_thread(self._run_agent, req.message, conversation_id, req.language, _emit)
            status = result.get("status", "passed")
            answer = result.get("answer", "")
            run_id = result.get("run_id", str(uuid.uuid4()))
            retry_count = result.get("retry_count", 0)
            duration_ms = int((time.time() - start) * 1000)
            tool_calls = result.get("tool_calls", [])
            tool_results = result.get("tool_results", [])
            evaluation_raw = result.get("evaluation")
        except Exception as exc:  # noqa: BLE001
            logger.error("chat_agent_failed", error=str(exc))
            status = "failed"
            answer = f"抱歉，服務暫時發生問題：{exc}"
            run_id = str(uuid.uuid4())
            retry_count = 0
            duration_ms = int((time.time() - start) * 1000)
            tool_calls = []
            tool_results = []
            evaluation_raw = None

        # Persist assistant message
        self.conversation_repo.add_message(conversation_id, "assistant", answer)

        # Persist agent run
        eval_status = "passed" if status == "passed" else "failed"
        from app.models.agent_run import AgentRun
        run = AgentRun(
            id=run_id,
            conversation_id=conversation_id,
            status=status,
            query=req.message,
            started_at=__import__("datetime").datetime.utcnow(),
            completed_at=__import__("datetime").datetime.utcnow(),
            duration_ms=duration_ms,
            retry_count=retry_count,
            evaluation_status=eval_status,
        )
        db.add(run)
        db.commit()

        # Persist trace events + tool executions + evaluation
        self._persist_trace(db, run_id, tool_calls, tool_results)
        self._persist_evaluation(db, run_id, evaluation_raw, status)

        structured_data = result.get("structured_data", {}) if isinstance(result, dict) else {}

        return ChatResponse(
            conversation_id=conversation_id,
            run_id=run_id,
            status=status,
            answer=answer,
            structured_data=structured_data,
            execution={
                "tool_calls": tool_calls,
                "tool_results": tool_results,
                "retry_count": retry_count,
                "duration_ms": duration_ms,
            },
        )

    @staticmethod
    def _run_agent(
        query: str,
        conversation_id: str,
        language: str,
        emit: Optional[Callable[[dict], None]] = None,
    ) -> dict[str, Any]:
        from src.agent_core.agent_core import AgentCore
        from src.state import AgentState

        state = AgentState(
            query=query,
            language=language,
        )
        state.metadata["conversation_id"] = conversation_id
        agent = AgentCore()

        def _emit(event_type: str, **payload) -> None:
            if emit is not None:
                emit({"event": event_type, "payload": payload})

        _emit("run_started", run_id=state.metadata.get("run_id", str(uuid.uuid4())))
        final_state = agent.run_with_state(state)
        final_state.set_status("passed")

        tool_calls = [
            {"id": tc.get("id", ""), "name": tc.get("name", ""), "arguments": tc.get("arguments", {})}
            for tc in final_state.tool_calls
        ]
        for tc in tool_calls:
            _emit("tool_started", name=tc.get("name"), arguments=tc.get("arguments"))

        tool_results = [
            {"name": tr.get("name", ""), "arguments": tr.get("arguments", {}), "result": tr.get("result", {})}
            for tr in final_state.tool_results
        ]
        for tr in tool_results:
            _emit("tool_completed", name=tr.get("name"), result=tr.get("result"))

        structured = ChatService._extract_structured_data(tool_results)

        status = getattr(final_state, "status", "passed")
        _emit("evaluation", status=status, items=getattr(final_state, "evaluation", None))

        return {
            "run_id": final_state.run_id or str(uuid.uuid4()),
            "status": status,
            "answer": final_state.answer or "",
            "retry_count": getattr(final_state, "attempt", 0),
            "tool_calls": tool_calls,
            "tool_results": tool_results,
            "evaluation": final_state.evaluation,
            "structured_data": structured,
        }

    @staticmethod
    def _extract_structured_data(tool_results: list) -> dict[str, Any]:
        data = {"attraction_ids": [], "weather": None, "transport": None}
        for tr in tool_results:
            name = tr.get("name", "")
            result = tr.get("result", {})
            if not isinstance(result, dict):
                result = {}
            if name == "search_attractions":
                for r in result.get("results", []):
                    if r.get("id"):
                        data["attraction_ids"].append(r["id"])
            elif name == "get_weather":
                if result.get("success"):
                    data["weather"] = {
                        "city": result.get("city"),
                        "temperature": result.get("temperature"),
                        "weather_description": result.get("weather_description"),
                        "precipitation_probability": result.get("precipitation_probability"),
                        "data_time": result.get("data_time"),
                    }
            elif name == "get_transport_info":
                if result.get("success"):
                    data["transport"] = {
                        "origin": result.get("origin"),
                        "destination": result.get("destination"),
                        "mode": result.get("mode"),
                        "distance_km": result.get("distance_km"),
                        "duration_min": result.get("duration_min"),
                    }
        return data

    def _persist_trace(self, db, run_id: str, tool_calls: list, tool_results: list) -> None:
        from datetime import datetime

        from app.models.tool_execution import ToolExecution
        from app.models.trace_event import TraceEvent

        seq = 0
        def add(event_type, node_name=None, payload=None):
            nonlocal seq
            seq += 1
            db.add(TraceEvent(
                run_id=run_id, sequence=seq, event_type=event_type,
                node_name=node_name,
                payload=json.dumps(payload, ensure_ascii=False) if payload is not None else None,
                timestamp=datetime.utcnow(),
            ))

        add("run_started", payload={"run_id": run_id})
        for tc in tool_calls:
            add("tool_started", node_name=tc.get("name"), payload={"input": tc.get("arguments")})
        for tr in tool_results:
            name = tr.get("name")
            add("tool_completed", node_name=name, payload={"output": tr.get("result"), "success": tr.get("result", {}).get("success") if isinstance(tr.get("result"), dict) else None})
            db.add(ToolExecution(
                run_id=run_id, tool_name=name,
                input=str(tr.get("arguments")), output=str(tr.get("result")),
                status="success" if (isinstance(tr.get("result"), dict) and tr.get("result", {}).get("success")) else "failed",
            ))
        add("run_completed", payload={"run_id": run_id, "status": "completed"})
        db.commit()

    def _persist_evaluation(self, db, run_id: str, evaluation_raw: dict[str, Any] | None, status: str) -> None:
        from app.models.evaluation import Evaluation
        items = []
        retry_recommended = False
        if isinstance(evaluation_raw, dict):
            items = evaluation_raw.get("items", []) or []
            retry_recommended = bool(evaluation_raw.get("retry_recommended", False))
        eval_items = [EvaluationItem(**it) for it in items] if items else []
        db.add(Evaluation(
            run_id=run_id,
            status="passed" if status == "passed" else "failed",
            result=json.dumps([it.model_dump() for it in eval_items], ensure_ascii=False) if eval_items else None,
            retry_recommended=retry_recommended,
        ))
        db.commit()
