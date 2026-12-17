"""No-op tracing for Agent Harness (OpenTelemetry removed)."""

from typing import Optional, Dict, Any, Iterator
from contextlib import contextmanager
from functools import wraps


class _NoopSpan:
    """A no-op span that supports the same interface as OpenTelemetry Span."""

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        return False

    def set_attribute(self, key: str, value: Any) -> None:
        pass

    def set_status(self, status: Any) -> None:
        pass

    def record_exception(self, exception: Exception) -> None:
        pass

    def add_event(self, name: str, attributes: Optional[Dict[str, Any]] = None) -> None:
        pass

    def update_name(self, name: str) -> None:
        pass

    def end(self, end_time: Optional[Any] = None) -> None:
        pass


class _NoopTracer:
    """A no-op tracer that returns no-op spans."""

    def start_as_current_span(
        self,
        name: str,
        kind: Any = None,
        attributes: Optional[Dict[str, Any]] = None,
        context: Any = None,
        record_exception: bool = True,
        set_status_on_exception: bool = True,
    ) -> _NoopSpan:
        return _NoopSpan()

    def start_span(
        self,
        name: str,
        kind: Any = None,
        attributes: Optional[Dict[str, Any]] = None,
        context: Any = None,
        record_exception: bool = True,
        set_status_on_exception: bool = True,
    ) -> _NoopSpan:
        return _NoopSpan()

    def get_span(self) -> Optional[_NoopSpan]:
        return None


# Global tracer provider (no-op)
_tracer_provider: Optional[_NoopTracer] = None


def init_tracing(
    service_name: str = "taiwan-tourism-agent-harness",
    otlp_endpoint: Optional[str] = None,
    enable_console: bool = False,
    auto_instrument: bool = True,
) -> Optional[_NoopTracer]:
    """Initialize tracing (no-op)."""
    global _tracer_provider
    _tracer_provider = _NoopTracer()
    return _tracer_provider


def get_tracer(name: str = "taiwan-tourism-agent-harness") -> Optional[_NoopTracer]:
    """Get a tracer instance (no-op)."""
    return _NoopTracer()


def get_current_span() -> Optional[_NoopSpan]:
    """Get current active span (no-op)."""
    return None


@contextmanager
def trace_span(
    name: str,
    kind: Any = None,
    attributes: Optional[Dict[str, Any]] = None,
    tracer: Optional[_NoopTracer] = None,
) -> Iterator[_NoopSpan]:
    """Context manager for creating a span (no-op)."""
    span = _NoopSpan()
    try:
        yield span
    except Exception:
        raise


def trace_function(
    name: Optional[str] = None,
    kind: Any = None,
    attributes: Optional[Dict[str, Any]] = None,
):
    """Decorator for tracing a function (no-op)."""

    def decorator(func):
        @wraps(func)
        def wrapper(*args, **kwargs):
            span_name = name or f"{func.__module__}.{func.__qualname__}"
            with trace_span(span_name, kind=kind, attributes=attributes) as span:
                span.set_attribute("function.name", func.__name__)
                return func(*args, **kwargs)

        return wrapper

    return decorator


# Common span creation helpers
def trace_agent_run(query: str, run_id: str) -> _NoopSpan:
    """Create a span for agent run (no-op)."""
    return trace_span(
        "agent.run",
        attributes={
            "agent.query": query[:200],
            "agent.run_id": run_id,
        },
    )


def trace_llm_call(
    model: str,
    prompt_tokens: int = 0,
    completion_tokens: int = 0,
    tool_calls: int = 0,
) -> _NoopSpan:
    """Create a span for LLM call (no-op)."""
    return trace_span(
        "llm.call",
        attributes={
            "llm.model": model,
            "llm.prompt_tokens": prompt_tokens,
            "llm.completion_tokens": completion_tokens,
            "llm.tool_calls": tool_calls,
        },
    )


def trace_tool_call(tool: str, args: Dict[str, Any]) -> _NoopSpan:
    """Create a span for tool execution (no-op)."""
    return trace_span(
        "tool.call",
        attributes={
            "tool.name": tool,
            "tool.args": str(args)[:500],
        },
    )


def trace_evaluation(query: str, status: str, score: float) -> _NoopSpan:
    """Create a span for evaluation (no-op)."""
    return trace_span(
        "evaluation.run",
        attributes={
            "evaluation.query": query[:200],
            "evaluation.status": status,
            "evaluation.score": score,
        },
    )


def trace_retry(attempt: int, strategy: str, run_id: str) -> _NoopSpan:
    """Create a span for retry (no-op)."""
    return trace_span(
        "harness.retry",
        attributes={
            "retry.attempt": attempt,
            "retry.strategy": strategy,
            "retry.run_id": run_id,
        },
    )


def set_span_attributes(span: Optional[_NoopSpan], attributes: Dict[str, Any]) -> None:
    """Set multiple attributes on a span (no-op)."""
    pass


def add_event(
    span: Optional[_NoopSpan],
    name: str,
    attributes: Optional[Dict[str, Any]] = None,
) -> None:
    """Add an event to the current span (no-op)."""
    pass


def ensure_tracing_initialized() -> Optional[_NoopTracer]:
    """Ensure tracing is initialized, return provider (no-op)."""
    global _tracer_provider
    if _tracer_provider is None:
        return init_tracing()
    return _tracer_provider


def shutdown_tracing() -> None:
    """Shutdown tracer provider (no-op)."""
    global _tracer_provider
    _tracer_provider = None
