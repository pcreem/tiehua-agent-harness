"""Harness runner for executing agent queries."""

from typing import Optional, Callable
import time
import logging

from src.state import AgentState
from src.harness.graph import HarnessGraphRunner
from src.harness.result import HarnessResult
from src.agent_core import create_agent
from src.observability import (
    get_metrics,
    get_tracer,
    harness_logger,
)
from src.observability.tracing import trace_agent_run

logger = logging.getLogger(__name__)


class HarnessRunner:
    """Runs the agent harness with full retry loop using LangGraph."""

    def __init__(
        self,
        agent_factory: Optional[Callable] = None,
        max_retries: int = 0,  # Default 0 to avoid duplicate tool calls on retry
        evaluator_fn: Optional[Callable] = None,
    ):
        self.agent_factory = agent_factory or create_agent
        self.max_retries = max_retries
        self.evaluator_fn = evaluator_fn
        self.logger = logging.getLogger(__name__)

    def run(self, query: str) -> HarnessResult:
        """Run the harness with a user query."""
        # Create agent (Harness layer handles safety, so agent skips duplicate check)
        agent = self.agent_factory(enable_safety=False)

        # Observability
        metrics = get_metrics()
        tracer = get_tracer()
        start_time = time.time()

        import uuid
        run_id = str(uuid.uuid4())[:8]
        with trace_agent_run(query, run_id) as span:
            try:
                final_state = self._run_with_graph(agent, run_id, query)

                duration = time.time() - start_time

                # Build result
                result = HarnessResult(
                    query=final_state.query,
                    final_answer=final_state.answer or "",
                    state=final_state,
                    success=final_state.status == "passed",
                    status=final_state.status,
                    retry_count=final_state.attempt,
                    tool_calls=final_state.tool_calls,
                    tool_results=final_state.tool_results,
                    evaluation=final_state.evaluation,
                    feedback=final_state.feedback,
                    duration_ms=int(duration * 1000),
                )

                # Record metrics
                metrics.record_agent_run(result.status, duration)

                harness_logger.info("harness_completed",
                    query=query[:100],
                    status=result.status,
                    retries=result.retry_count,
                    duration=duration
                )

                return result

            except Exception as e:
                duration = time.time() - start_time
                metrics.record_error(type(e).__name__, "harness")
                metrics.record_agent_run("failed", duration)
                harness_logger.error("harness_failed", query=query[:100], error=str(e), duration=duration)
                raise

    def _run_with_graph(self, agent, run_id: str, query: str) -> AgentState:
        """Execute using LangGraph-based harness."""
        graph_runner = HarnessGraphRunner(
            agent_fn=lambda s: agent.run_with_state(s),
            evaluator_fn=self.evaluator_fn,
            max_retries=self.max_retries,
            thread_id=run_id,
            enable_safety=True,  # Harness layer handles safety; agent skips duplicate check
        )
        return graph_runner.run(query, max_retries=self.max_retries)

    def run_streaming(self, query: str, max_retries: Optional[int] = None):
        """Run harness with streaming results for real-time monitoring.

        Args:
            query: The user query to execute.
            max_retries: Override for max retries (defaults to instance setting).

        Yields:
            dict: State snapshot after each LangGraph node execution.
        """
        effective_max_retries = max_retries if max_retries is not None else self.max_retries

        import uuid
        run_id = str(uuid.uuid4())[:8]

        agent = self.agent_factory(enable_safety=False)  # Harness handles safety

        graph_runner = HarnessGraphRunner(
            agent_fn=lambda s: agent.run_with_state(s),
            evaluator_fn=self.evaluator_fn,
            max_retries=effective_max_retries,
            thread_id=run_id,
            enable_safety=True,
        )

        for step in graph_runner.run_streaming(query, max_retries=effective_max_retries):
            yield step