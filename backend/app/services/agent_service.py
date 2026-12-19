"""Agent service - runs, traces, metrics (Agent Lab)."""

from app.repositories.agent_run_repository import AgentRunRepository
from app.schemas.agent import (
    AgentMetricsResponse,
    AgentRunListResponse,
    AgentRunResponse,
    AgentTestRunResponse,
    EvaluationResponse,
    ToolExecutionResponse,
    TraceEventResponse,
)


class AgentService:
    def __init__(self, repo: AgentRunRepository):
        self.repo = repo

    def list_runs(self, db, limit: int = 50, offset: int = 0) -> AgentRunListResponse:
        runs = self.repo.list_all(limit=limit, offset=offset)
        total = db.query(__import__("app.models.agent_run", fromlist=["AgentRun"]).AgentRun).count()
        items = []
        for r in runs:
            eval_score = self._latest_eval_score(db, r.id)
            items.append(AgentRunResponse(
                run_id=r.id,
                conversation_id=r.conversation_id,
                status=r.status,
                evaluation_status=r.evaluation_status,
                evaluation_score=eval_score,
                prompt_strategy=r.prompt_strategy,
                test_case_id=r.test_case_id,
                query=r.query,
                answer=r.answer,
                tool_calls=r.tool_calls_parsed,
                tool_results=r.tool_results_parsed,
                retry_count=r.retry_count,
                duration_ms=r.duration_ms or 0,
                created_at=r.created_at,
            ))
        return AgentRunListResponse(items=items, total=total)

    def get(self, db, run_id: str) -> AgentRunResponse | None:
        run = self.repo.get(run_id)
        if not run:
            return None
        eval_score = self._latest_eval_score(db, run_id)
        return AgentRunResponse(
            run_id=run.id,
            conversation_id=run.conversation_id,
            status=run.status,
            evaluation_status=run.evaluation_status,
            evaluation_score=eval_score,
            prompt_strategy=run.prompt_strategy,
            test_case_id=run.test_case_id,
            query=run.query,
            answer=run.answer,
            tool_calls=run.tool_calls_parsed,
            tool_results=run.tool_results_parsed,
            retry_count=run.retry_count,
            duration_ms=run.duration_ms or 0,
            created_at=run.created_at,
        )

    @staticmethod
    def _latest_eval_score(db, run_id: str) -> float | None:
        from app.models.evaluation import Evaluation
        row = (
            db.query(Evaluation)
            .filter(Evaluation.run_id == run_id)
            .order_by(Evaluation.created_at.desc())
            .first()
        )
        return row.score if row else None

    def get_traces(self, db, run_id: str) -> list[TraceEventResponse]:
        import json
        from app.models.trace_event import TraceEvent
        rows = (
            db.query(TraceEvent)
            .filter(TraceEvent.run_id == run_id)
            .order_by(TraceEvent.sequence.asc())
            .all()
        )
        results = []
        for r in rows:
            payload = r.payload
            if isinstance(payload, str):
                try:
                    payload = json.loads(payload)
                except json.JSONDecodeError:
                    payload = None
            results.append(TraceEventResponse(
                id=r.id,
                run_id=r.run_id,
                sequence=r.sequence,
                event_type=r.event_type,
                node_name=r.node_name,
                payload=payload,
                timestamp=r.timestamp,
                duration_ms=r.duration_ms,
            ))
        return results

    def get_tools(self, db, run_id: str) -> list[ToolExecutionResponse]:
        from app.models.tool_execution import ToolExecution
        rows = (
            db.query(ToolExecution)
            .filter(ToolExecution.run_id == run_id)
            .order_by(ToolExecution.id.asc())
            .all()
        )
        return [ToolExecutionResponse.model_validate(r) for r in rows]

    def get_evaluation(self, db, run_id: str) -> EvaluationResponse | None:
        from app.models.evaluation import Evaluation
        row = (
            db.query(Evaluation)
            .filter(Evaluation.run_id == run_id)
            .order_by(Evaluation.created_at.desc())
            .first()
        )
        if not row:
            return None
        result = None
        if row.result:
            import json
            try:
                result = json.loads(row.result)
            except json.JSONDecodeError:
                result = None
        return EvaluationResponse(
            id=row.id,
            run_id=row.run_id,
            status=row.status,
            score=row.score,
            result=result,
            hard_fail=row.hard_fail,
            retry_recommended=row.retry_recommended,
            created_at=row.created_at,
        )

    def metrics(self, db) -> AgentMetricsResponse:
        runs = self.repo.list_all(limit=10000)
        total = len(runs)
        if total == 0:
            return AgentMetricsResponse(
                total_runs=0, success_rate=0.0, average_duration_ms=0.0,
                average_tool_calls=0.0, retry_rate=0.0, fallback_rate=0.0,
                error_rate=0.0, tool_usage={}, status_distribution={}, intent_distribution={},
            )
        passed = sum(1 for r in runs if r.status in ("passed", "out_of_scope"))
        failed = sum(1 for r in runs if r.status == "failed")
        blocked = sum(1 for r in runs if r.status == "blocked")
        out_of_scope = sum(1 for r in runs if r.status == "out_of_scope")
        fallback = sum(1 for r in runs if r.status == "fallback")
        running = sum(1 for r in runs if r.status == "running")
        retried = sum(1 for r in runs if (r.retry_count or 0) > 0)

        # 成功率只用已終結狀態作為分母（排除 running）
        completed = total - running
        durations = [r.duration_ms for r in runs if r.duration_ms is not None]
        tool_counts = [len(r.tool_calls_parsed) for r in runs]

        tool_usage: dict[str, int] = {}
        for r in runs:
            for tc in r.tool_calls_parsed:
                name = tc.get("name", "unknown") if isinstance(tc, dict) else "unknown"
                tool_usage[name] = tool_usage.get(name, 0) + 1

        status_dist: dict[str, int] = {}
        for r in runs:
            status_dist[r.status] = status_dist.get(r.status, 0) + 1

        return AgentMetricsResponse(
            total_runs=total,
            success_rate=round(passed / completed * 100, 1) if completed > 0 else 0.0,
            average_duration_ms=round(sum(durations) / len(durations), 1) if durations else 0.0,
            average_tool_calls=round(sum(tool_counts) / len(tool_counts), 1) if tool_counts else 0.0,
            retry_rate=round(retried / total * 100, 1),
            fallback_rate=round(fallback / total * 100, 1),
            error_rate=round(failed / total * 100, 1),
            tool_usage=tool_usage,
            status_distribution=status_dist,
            intent_distribution={},
        )

    def run_test(self, db, query: str, language: str = "zh-TW", prompt_strategy: str = "minimal") -> AgentTestRunResponse:
        """執行 Agent 測試案例，回傳執行紀錄。"""
        from app.services.chat_service import ChatService
        from app.repositories.conversation_repository import ConversationRepository
        from app.repositories.agent_run_repository import AgentRunRepository
        from app.schemas.chat import ChatRequest

        svc = ChatService(ConversationRepository(db), AgentRunRepository(db))
        req = ChatRequest(message=query, conversation_id=None, language=language, prompt_strategy=prompt_strategy)
        import asyncio
        result = asyncio.run(svc.run(db, req))
        return AgentTestRunResponse(
            run_id=result.run_id,
            status=result.status,
            conversation_id=result.conversation_id,
        )

    def retry_run(self, db, run_id: str) -> AgentTestRunResponse | None:
        """重新執行指定的 Agent Run（使用原始查詢）。"""
        from app.models.agent_run import AgentRun
        run = db.get(AgentRun, run_id)
        if not run:
            return None
        return self.run_test(db, run.query, language="zh-TW")
