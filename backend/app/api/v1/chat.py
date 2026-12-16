"""Chat API v1 - REST + SSE streaming (spec 12, 13)."""

import asyncio
import json
import uuid

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse

from app.core.dependencies import get_db
from app.repositories.agent_run_repository import AgentRunRepository
from app.repositories.conversation_repository import ConversationRepository
from app.schemas.chat import ChatRequest, ChatResponse
from app.services.chat_service import ChatService

router = APIRouter()


def _chat_service(db):
    return ChatService(ConversationRepository(db), AgentRunRepository(db))


@router.post("", response_model=ChatResponse)
async def chat(req: ChatRequest, db=Depends(get_db)):
    """一般對話 - 透過 Agent Harness 執行並持久化"""
    if not req.message or not req.message.strip():
        raise HTTPException(status_code=400, detail="訊息不可為空")
    return await _chat_service(db).run(db, req)


@router.post("/stream")
async def chat_stream(req: ChatRequest, db=Depends(get_db)):
    """串流對話（SSE） - 將 Agent 執行事件逐則推送給前端"""
    if not req.message or not req.message.strip():
        raise HTTPException(status_code=400, detail="訊息不可為空")

    svc = _chat_service(db)
    queue: asyncio.Queue[dict | None] = asyncio.Queue()
    loop = asyncio.get_running_loop()

    def emit(event: dict) -> None:
        asyncio.run_coroutine_threadsafe(queue.put(event), loop)

    async def event_generator():
        run_id = str(uuid.uuid4())
        try:
            run_task = asyncio.create_task(svc.run(db, req, emit=emit))

            # Drain events while the agent task is still running
            while not run_task.done():
                try:
                    event = await asyncio.wait_for(queue.get(), timeout=0.5)
                except asyncio.TimeoutError:
                    continue

                if event is None:
                    break

                event_type = event.get("event", "message")
                payload = event.get("payload", {})

                if event_type == "run_started":
                    rid = payload.get("run_id") or run_id
                    run_id = rid
                    yield f"event: run_started\ndata: {json.dumps({'run_id': run_id, 'status': 'running'}, ensure_ascii=False)}\n\n"
                elif event_type == "tool_started":
                    yield f"event: tool_start\ndata: {json.dumps({'name': payload.get('name'), 'arguments': payload.get('arguments', {})}, ensure_ascii=False)}\n\n"
                elif event_type == "tool_completed":
                    yield f"event: tool_end\ndata: {json.dumps({'name': payload.get('name'), 'result': payload.get('result')}, ensure_ascii=False)}\n\n"
                elif event_type == "evaluation":
                    yield f"event: evaluation\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"
                elif event_type == "node_started":
                    yield f"event: node_started\ndata: {json.dumps({'node': payload.get('node'), 'attempt': payload.get('attempt', 0)}, ensure_ascii=False)}\n\n"
                elif event_type == "node_completed":
                    # 轉發完整的節點詳情 payload（errors/feedback/evaluation 等），
                    # 讓前端流程監控面板能顯示實質的錯誤分類與回饋內容，而不只是節點名稱。
                    yield f"event: node_completed\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"
                elif event_type == "retry_decision":
                    yield f"event: retry_decision\ndata: {json.dumps({'decision': payload.get('decision'), 'attempt': payload.get('attempt', 0), 'node': payload.get('node')}, ensure_ascii=False)}\n\n"

            # Drain any remaining events queued after the task finished
            while True:
                try:
                    event = queue.get_nowait()
                except asyncio.QueueEmpty:
                    break
                if event is None:
                    break
                event_type = event.get("event", "message")
                payload = event.get("payload", {})
                if event_type == "run_started":
                    rid = payload.get("run_id") or run_id
                    run_id = rid
                    yield f"event: run_started\ndata: {json.dumps({'run_id': run_id, 'status': 'running'}, ensure_ascii=False)}\n\n"
                elif event_type == "tool_started":
                    yield f"event: tool_start\ndata: {json.dumps({'name': payload.get('name'), 'arguments': payload.get('arguments', {})}, ensure_ascii=False)}\n\n"
                elif event_type == "tool_completed":
                    yield f"event: tool_end\ndata: {json.dumps({'name': payload.get('name'), 'result': payload.get('result')}, ensure_ascii=False)}\n\n"
                elif event_type == "evaluation":
                    yield f"event: evaluation\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"
                elif event_type == "node_started":
                    yield f"event: node_started\ndata: {json.dumps({'node': payload.get('node'), 'attempt': payload.get('attempt', 0)}, ensure_ascii=False)}\n\n"
                elif event_type == "node_completed":
                    # 轉發完整的節點詳情 payload（errors/feedback/evaluation 等），
                    # 讓前端流程監控面板能顯示實質的錯誤分類與回饋內容，而不只是節點名稱。
                    yield f"event: node_completed\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"
                elif event_type == "retry_decision":
                    yield f"event: retry_decision\ndata: {json.dumps({'decision': payload.get('decision'), 'attempt': payload.get('attempt', 0), 'node': payload.get('node')}, ensure_ascii=False)}\n\n"

            result = await run_task
            run_id = result.run_id
            exec_ = result.execution or {}
            yield f"event: final\ndata: {json.dumps({'answer': result.answer, 'conversation_id': result.conversation_id, 'run_id': run_id, 'status': result.status, 'structured_data': result.structured_data or {}, 'tool_calls': exec_.get('tool_calls', []), 'tool_results': exec_.get('tool_results', []), 'execution_path': exec_.get('execution_path', [])}, ensure_ascii=False)}\n\n"
            yield f"event: run_completed\ndata: {json.dumps({'status': result.status, 'run_id': run_id}, ensure_ascii=False)}\n\n"
        except Exception as exc:  # noqa: BLE001
            yield f"event: error\ndata: {json.dumps({'message': str(exc)}, ensure_ascii=False)}\n\n"
        finally:
            await queue.put(None)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
