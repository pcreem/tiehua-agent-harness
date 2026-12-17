"""Chat service - orchestrates Agent Harness execution and persistence."""

import asyncio
import json
import time
import uuid
from typing import Any, Callable, Optional, Optional

from app.core.logging import get_logger
from app.repositories.agent_run_repository import AgentRunRepository
from app.repositories.conversation_repository import ConversationRepository
from app.schemas.agent import EvaluationItem
from app.schemas.chat import ChatRequest, ChatResponse
from src.geo.location_resolver import resolver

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
            result = await asyncio.to_thread(self._run_agent, req.message, conversation_id, req.language, req.role, req.output_format, req.prompt_strategy, _emit)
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
            result = {}

        # Persist assistant message
        self.conversation_repo.add_message(conversation_id, "assistant", answer)

        # Evaluation status comes from the evaluator result, NOT from execution status.
        # Execution status (status) and evaluation status (eval_status) are independent:
        #   - Execution: passed/failed/blocked/out_of_scope/no_data/fallback
        #   - Evaluation: passed/failed/review
        eval_status = self._eval_status_from_evaluation(evaluation_raw, status)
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
            tool_calls=json.dumps(tool_calls, ensure_ascii=False),
            tool_results=json.dumps(tool_results, ensure_ascii=False),
        )
        db.add(run)
        db.commit()

        # Persist trace events + tool executions + evaluation
        self._persist_trace(db, run_id, tool_calls, tool_results, status)
        self._persist_evaluation(db, run_id, evaluation_raw, eval_status)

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
                "execution_path": result.get("execution_path", []),
            },
        )

    def _run_agent(
        self,
        query: str,
        conversation_id: str,
        language: str,
        role: str = "local_guide",
        output_format: str = "markdown_output",
        prompt_strategy: str = "minimal",
        emit: Optional[Callable[[dict], None]] = None,
    ) -> dict[str, Any]:
        import json as _json

        from src.agent_core.agent_core import AgentCore
        from src.state import AgentState
        from src.harness.graph import HarnessGraphRunner, create_harness_graph_runner
        from src.evaluation.deterministic import evaluate as deterministic_evaluate

        run_id = str(uuid.uuid4())

        agent = AgentCore(prompt_strategy=prompt_strategy)

        def _fallback_build_answer(state: AgentState) -> AgentState:
            """Build a non-empty, language-appropriate answer for the fallback path."""
            answer = agent._build_fallback_answer(state)
            if not answer or not answer.strip():
                if state.language == "en":
                    answer = "Sorry, I'm unable to generate an answer right now. Please try again later."
                elif state.language == "ja":
                    answer = "申し訳ありません。現在回答を生成できません。しばらく経ってからもう一度お試しください。"
                else:
                    answer = "抱歉，目前無法產生回答，請稍後再試。"
            state.set_answer(answer)
            state.add_message("assistant", answer)
            return state

        def _json_safe(obj: Any) -> Any:
            """將物件遞歸轉為 JSON 可序列化的純 Python 結構。"""
            if obj is None or isinstance(obj, (str, int, float, bool)):
                return obj
            if isinstance(obj, dict):
                return {str(k): _json_safe(v) for k, v in obj.items()}
            if isinstance(obj, (list, tuple)):
                return [_json_safe(v) for v in obj]
            if hasattr(obj, "model_dump"):
                return _json_safe(obj.model_dump())
            if hasattr(obj, "to_dict"):
                return _json_safe(obj.to_dict())
            if hasattr(obj, "__dict__"):
                return _json_safe(obj.__dict__)
            return str(obj)

        def _emit(event_type: str, **payload) -> None:
            if emit is not None:
                emit({"event": event_type, "payload": _json_safe(payload)})

        _emit("run_started", run_id=run_id)

        def agent_fn(state: AgentState) -> AgentState:
            # 設定 Prompt 組合所需的 metadata（role / output_format / conversation_id / language）
            state.metadata["role"] = role or "local_guide"
            state.metadata["output_format"] = output_format or "markdown_output"
            state.metadata["conversation_id"] = conversation_id
            state.language = language or "zh-TW"
            # 重試時清空之前的工具結果與答案，讓 Agent 在回饋下重新執行
            if state.attempt > 0:
                state.tool_calls = []
                state.tool_results = []
                state.answer = None

            # 載入前一輪的對話記憶與歷史訊息，支援多輪對話。
            # run() 已將本輪使用者訊息寫入資料庫，因此資料庫最後一筆即為本輪訊息，
            # 其之前的訊息才是需還原到 state 的歷史對話（讓 LLM 能看到之前的推薦清單）。
            if conversation_id:
                try:
                    prev_messages = self.conversation_repo.list_messages(
                        conversation_id, limit=20, offset=0
                    )
                    history = prev_messages[:-1] if len(prev_messages) > 1 else []
                    system_msg = state.messages[0] if state.messages else {
                        "role": "system", "content": ""
                    }
                    rest = state.messages[1:]  # 保留本輪使用者訊息於最後
                    rebuilt = [system_msg]
                    for msg in history:
                        msg_role = getattr(msg, "role", None)
                        content = getattr(msg, "content", None)
                        if msg_role is None and isinstance(msg, dict):
                            msg_role = msg.get("role")
                            content = msg.get("content")
                        if msg_role in ("user", "assistant") and content:
                            # Only ground last_city in user messages; assistant
                            # answers can mention cities incidentally (or
                            # hallucinate them) and should not corrupt context.
                            if msg_role != "user":
                                rebuilt.append({"role": msg_role, "content": content})
                                continue
                            ctx = resolver.resolve(content)
                            if ctx and ctx.city:
                                state.conversation_memory["last_city"] = ctx.city
                                if ctx.city not in state.referenced_entities:
                                    state.referenced_entities.append(ctx.city)
                            rebuilt.append({"role": msg_role, "content": content})
                    rebuilt.extend(rest)
                    state.messages = rebuilt
                    state.update_timestamp()
                except Exception:
                    pass

            return agent.run_with_state(state)

        harness_runner = create_harness_graph_runner(
            agent_fn=agent_fn,
            evaluator_fn=deterministic_evaluate,
            max_retries=1,
            enable_safety=True,
            enable_safety_llm_judge=False,
            thread_id=run_id,
            fallback_fn=_fallback_build_answer,
        )

        final_state = None
        prev_node: Optional[str] = None
        node_attempts: dict[str, int] = {}
        final_execution_path: list[str] = []

        for step in harness_runner.run_streaming(query, thread_id=run_id):
            current_node = step.get("current_node")
            agent_state = step.get("agent_state")
            if agent_state is not None:
                final_state = agent_state
            execution_path = step.get("execution_path", [])
            if execution_path:
                final_execution_path = execution_path
            retry_decision = step.get("retry_decision")

            # 節點切換時 emit 節點生命週期事件，讓前端可即時繪製執行流程
            if current_node and current_node != prev_node:
                # 跳過 LangGraph 初始節點 "start"，不對前端曝光
                if current_node == "start":
                    prev_node = current_node
                    continue
                if prev_node and prev_node != "start":
                    node_payload: dict[str, Any] = {"node": prev_node, "attempt": node_attempts.get(prev_node, 0)}
                    # 根據節點類型補充詳細資料，讓前端可即時顯示節點詳情
                    # 使用 agent_state（當前 step 的 state），因為 final_state 只在迴圈結束後才被設定
                    cur_state = agent_state if agent_state else final_state
                    if prev_node == "language_detection":
                        node_payload["language"] = cur_state.language if cur_state else None
                    elif prev_node == "intent_classification":
                        node_payload["user_intent"] = cur_state.user_intent if cur_state else None
                        node_payload["intent_confidence"] = cur_state.intent_confidence if cur_state else None
                        node_payload["city"] = (
                            (cur_state.conversation_memory or {}).get("last_city")
                            if cur_state
                            else None
                        )
                    elif prev_node in ("safety_input_check", "safety_output_check"):
                        node_payload["safety_violations"] = _json_safe(getattr(cur_state, "safety_violations", [])) if cur_state else []
                    elif prev_node == "agent_execution":
                        node_payload["tool_calls"] = _json_safe([
                            {"id": tc.get("id", ""), "name": tc.get("name", ""), "arguments": tc.get("arguments", {})}
                            for tc in getattr(cur_state, "tool_calls", [])
                        ]) if cur_state else []
                        node_payload["tool_results"] = _json_safe([
                            {"name": tr.get("name", ""), "arguments": tr.get("arguments", {}), "result": tr.get("result", {})}
                            for tr in getattr(cur_state, "tool_results", [])
                        ]) if cur_state else []
                    elif prev_node == "evaluation":
                        node_payload["evaluation"] = _json_safe(getattr(cur_state, "evaluation", None)) if cur_state else None
                    elif prev_node == "error_classification":
                        # 錯誤分類結果儲存在 graph state（errors），而非 AgentState；
                        # 從 AgentState 讀取會取得空列表，導致前端僅顯示「已分類」。
                        node_payload["errors"] = _json_safe(step.get("errors", []))
                    elif prev_node == "feedback_builder":
                        node_payload["feedback"] = _json_safe(getattr(cur_state, "feedback", [])) if cur_state else []
                    logger.debug(
                        "node_completed node=%s attempt=%s payload=%s",
                        prev_node,
                        node_attempts.get(prev_node, 0),
                        node_payload,
                    )
                    _emit("node_completed", **node_payload)
                if current_node != "finalize":
                    attempt = getattr(agent_state, "attempt", 0) if agent_state else 0
                    node_attempts[current_node] = attempt
                    _emit("node_started", node=current_node, attempt=attempt)
                prev_node = current_node

            # 重試決策事件（retry / stop / fallback）
            if retry_decision is not None:
                decision_val = retry_decision.value if hasattr(retry_decision, "value") else str(retry_decision)
                attempt = getattr(agent_state, "attempt", 0) if agent_state else 0
                retry_payload: dict[str, Any] = {
                    "decision": decision_val,
                    "attempt": attempt,
                    "node": current_node,
                }
                # 補充決策原因與回饋資訊
                if hasattr(retry_decision, "reason") and retry_decision.reason:
                    retry_payload["reason"] = str(retry_decision.reason)
                if hasattr(retry_decision, "feedback") and retry_decision.feedback:
                    retry_payload["feedback"] = str(retry_decision.feedback)
                if hasattr(agent_state, "evaluation") and agent_state.evaluation:
                    ev = getattr(agent_state, "evaluation", None)
                    if isinstance(ev, dict):
                        # 優先使用 evaluation 的 feedback 訊息
                        fb = ev.get("feedback") or []
                        if fb:
                            retry_payload["reason"] = "; ".join(str(x) for x in fb if x)
                        elif ev.get("criteria"):
                            failed_criteria = [
                                c.get("criterion", c.get("name", ""))
                                for c in ev["criteria"]
                                if not c.get("passed", False)
                            ]
                            if failed_criteria:
                                retry_payload["reason"] = f"評估未通過：{', '.join(failed_criteria)}"
                        # fallback 時補上重試耗盡與錯誤分類摘要，方便前端與資料庫查詢
                        if decision_val == "fallback":
                            error_msgs = []
                            step_errors = step.get("errors", []) if isinstance(step, dict) else []
                            for e in step_errors:
                                msg = e.get("message") if isinstance(e, dict) else getattr(e, "message", None)
                                if msg:
                                    error_msgs.append(str(msg))
                            if not error_msgs and ev.get("error_type"):
                                error_msgs.append(ev.get("error_type"))
                            if not error_msgs and ev.get("status"):
                                error_msgs.append(f"status={ev.get('status')}")
                            retry_payload["reason"] = (
                                f"重試耗盡 (max_retries={getattr(agent_state, 'max_retries', '?')})"
                                + (f"; 錯誤：{'; '.join(error_msgs)}" if error_msgs else "")
                            )
                _emit("retry_decision", **retry_payload)

        # 最後一個節點 (finalize) 完成
        if prev_node:
            node_payload: dict[str, Any] = {"node": prev_node, "attempt": node_attempts.get(prev_node, 0)}
            if prev_node == "language_detection":
                node_payload["language"] = final_state.language if final_state else None
            elif prev_node == "intent_classification":
                node_payload["user_intent"] = final_state.user_intent if final_state else None
                node_payload["intent_confidence"] = final_state.intent_confidence if final_state else None
                node_payload["city"] = (
                    (final_state.conversation_memory or {}).get("last_city")
                    if final_state
                    else None
                )
            elif prev_node in ("safety_input_check", "safety_output_check"):
                node_payload["safety_violations"] = _json_safe(getattr(final_state, "safety_violations", [])) if final_state else []
            elif prev_node == "agent_execution":
                node_payload["tool_calls"] = _json_safe([
                    {"id": tc.get("id", ""), "name": tc.get("name", ""), "arguments": tc.get("arguments", {})}
                    for tc in getattr(final_state, "tool_calls", [])
                ]) if final_state else []
                node_payload["tool_results"] = _json_safe([
                    {"name": tr.get("name", ""), "arguments": tr.get("arguments", {}), "result": tr.get("result", {})}
                    for tr in getattr(final_state, "tool_results", [])
                ]) if final_state else []
            elif prev_node == "evaluation":
                node_payload["evaluation"] = _json_safe(getattr(final_state, "evaluation", None)) if final_state else None
            elif prev_node == "error_classification":
                node_payload["errors"] = _json_safe(getattr(final_state, "errors", [])) if final_state else []
            elif prev_node == "feedback_builder":
                node_payload["feedback"] = _json_safe(getattr(final_state, "feedback", [])) if final_state else []
            logger.debug(
                "node_completed(node_final) node=%s attempt=%s payload=%s",
                prev_node,
                node_attempts.get(prev_node, 0),
                node_payload,
            )
            _emit("node_completed", **node_payload)

        if final_state is None:
            raise RuntimeError("Harness streaming produced no final state")

        status = getattr(final_state, "status", "passed")
        answer = final_state.answer or ""

        tool_calls = _json_safe([
            {"id": tc.get("id", ""), "name": tc.get("name", ""), "arguments": tc.get("arguments", {})}
            for tc in final_state.tool_calls
        ])
        tool_results = _json_safe([
            {"name": tr.get("name", ""), "arguments": tr.get("arguments", {}), "result": tr.get("result", {})}
            for tr in final_state.tool_results
        ])

        # 發送 SSE 工具事件（供前端即時顯示）
        for tc in tool_calls:
            _emit("tool_started", name=tc.get("name"), arguments=tc.get("arguments"))
        for tr in tool_results:
            _emit("tool_completed", name=tr.get("name"), result=tr.get("result"))

        evaluation_raw = _json_safe(getattr(final_state, "evaluation", None))
        if isinstance(evaluation_raw, dict):
            evaluation_raw["evaluator"] = "deterministic"
        _emit("evaluation", status=status, items=evaluation_raw)

        structured = ChatService._extract_structured_data(tool_results)
        structured["safety_violations"] = _json_safe(getattr(final_state, "safety_violations", []))
        structured["prompt_version"] = _json_safe(final_state.metadata.get("prompt_version", {}))
        structured["user_intent"] = final_state.user_intent
        structured["intent_confidence"] = final_state.intent_confidence
        structured["language"] = final_state.language

        return {
            "run_id": final_state.run_id or run_id,
            "status": status,
            "answer": answer,
            "retry_count": getattr(final_state, "attempt", 0),
            "tool_calls": tool_calls,
            "tool_results": tool_results,
            "evaluation": evaluation_raw,
            "execution_path": final_execution_path,
            "structured_data": _json_safe(structured),
        }

    @staticmethod
    def _eval_status_from_evaluation(evaluation_raw: Optional[dict], execution_status: str) -> str:
        """Derive evaluation status from the evaluator result, not from execution status.

        Evaluation statuses: passed, failed, review.
        Execution statuses: passed, failed, blocked, out_of_scope, no_data, fallback.
        These are independent dimensions.
        """
        if isinstance(evaluation_raw, dict):
            raw_status = evaluation_raw.get("status")
            if raw_status in ("pass", "passed"):
                return "passed"
            if raw_status in ("fail", "failed"):
                return "failed"
            if raw_status in ("review", "insufficient_evidence", "unknown"):
                return "review"
        # No evaluator result available (e.g. safety block skipped evaluation).
        # Derive conservatively from execution status only when needed.
        if execution_status in ("failed", "fallback"):
            return "failed"
        # blocked / out_of_scope / no_data / passed without evaluation: assume correct behaviour
        return "passed"

    @staticmethod
    def _extract_structured_data(tool_results: list) -> dict[str, Any]:
        data = {"attraction_ids": [], "weather": None, "transport": None, "hotels": None, "restaurants": None}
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
                        "daily_forecast": result.get("daily_forecast"),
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
            elif name == "search_hotels":
                if result.get("success"):
                    data["hotels"] = {
                        "city": result.get("city"),
                        "count": result.get("count"),
                        "results": result.get("results", []),
                    }
            elif name == "search_restaurants":
                if result.get("success"):
                    data["restaurants"] = {
                        "city": result.get("city"),
                        "count": result.get("count"),
                        "results": result.get("results", []),
                    }
        return data

    def _persist_trace(self, db, run_id: str, tool_calls: list, tool_results: list, status: str = "completed") -> None:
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
                input=json.dumps(tr.get("arguments") or {}, ensure_ascii=False),
                output=json.dumps(tr.get("result") or {}, ensure_ascii=False),
                status="success" if (isinstance(tr.get("result"), dict) and tr.get("result", {}).get("success")) else "failed",
            ))
        add("run_completed", payload={"run_id": run_id, "status": status})
        db.commit()

    def _persist_evaluation(self, db, run_id: str, evaluation_raw: dict[str, Any] | None, eval_status: str, hard_fail: bool = False) -> None:
        from app.models.evaluation import Evaluation
        items = []
        retry_recommended = False
        score = None
        if isinstance(evaluation_raw, dict):
            # 新版 evaluate() 回傳結構：{"status", "score", "criteria_results", "feedback", "retry", "metadata"}
            criteria_results = evaluation_raw.get("criteria_results", []) or []
            items = [
                {
                    "name": cr.get("criterion", ""),
                    "passed": bool(cr.get("passed", False)),
                    "score": cr.get("score"),
                    "reason": cr.get("message", ""),
                }
                for cr in criteria_results
            ]
            score = evaluation_raw.get("score")
            retry_recommended = bool(evaluation_raw.get("retry", False))
            # 從 metadata 取得 hard_fail 標記
            metadata = evaluation_raw.get("metadata", {}) or {}
            if metadata.get("hard_fail"):
                hard_fail = True
        # 舊版相容：如果有 items 鍵，優先使用
        if not items and isinstance(evaluation_raw, dict):
            items = evaluation_raw.get("items", []) or []
        eval_items = [EvaluationItem(**it) for it in items] if items else []
        db.add(Evaluation(
            run_id=run_id,
            status=eval_status,
            score=score,
            result=json.dumps([it.model_dump() for it in eval_items], ensure_ascii=False) if eval_items else None,
            hard_fail=hard_fail,
            retry_recommended=retry_recommended,
        ))
        db.commit()
