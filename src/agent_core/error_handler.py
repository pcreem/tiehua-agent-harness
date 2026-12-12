"""Error Handler - Structured error classification, logging, and recovery.

Replaces bare `except Exception: pass` blocks with proper error
classification, structured logging, and retry strategy hints.
"""

import logging
import traceback
from dataclasses import dataclass, field
from typing import Optional, Dict, Any, List
from enum import Enum

from src.errors.types import ErrorType, ErrorSeverity, RecoveryStrategy
from src.errors.models import ClassifiedError
from src.observability import get_logger, get_metrics


class ToolErrorCategory(str, Enum):
    TOOL_EXECUTION = "tool_execution_error"
    TOOL_TIMEOUT = "tool_timeout_error"
    INVALID_ARGUMENTS = "invalid_tool_arguments"
    EXTERNAL_API = "external_api_error"
    UNKNOWN_TOOL = "unknown_tool_error"
    SAFETY_VIOLATION = "tool_safety_violation"


@dataclass
class ToolErrorInfo:
    """Structured information about a tool execution error."""
    tool_name: str
    category: ToolErrorCategory
    message: str
    recoverable: bool
    retryable: bool
    severity: ErrorSeverity = ErrorSeverity.ERROR
    suggested_strategy: RecoveryStrategy = RecoveryStrategy.STOP
    exception: Optional[Exception] = None
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "tool_name": self.tool_name,
            "category": self.category.value,
            "message": self.message,
            "recoverable": self.recoverable,
            "retryable": self.retryable,
            "severity": self.severity.value,
            "suggested_strategy": self.suggested_strategy.value,
            "metadata": self.metadata,
        }


class ErrorHandler:
    """Classifies and handles errors from tool execution, LLM calls, etc."""

    def __init__(self):
        self.logger = get_logger(__name__)
        self.metrics = get_metrics()
        self._errors: List[ToolErrorInfo] = []

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def handle_tool_error(self, tool_name: str, exc: Exception,
                          args: Optional[Dict[str, Any]] = None) -> ToolErrorInfo:
        """Classify a tool execution exception and return structured error info."""
        category, recoverable, retryable, severity, strategy = self._classify(
            tool_name, exc
        )
        info = ToolErrorInfo(
            tool_name=tool_name,
            category=category,
            message=str(exc),
            recoverable=recoverable,
            retryable=retryable,
            severity=severity,
            suggested_strategy=strategy,
            exception=exc,
            metadata={"args": args or {}},
        )
        self._errors.append(info)
        self._log_error(info)
        self.metrics.record_tool_call(tool_name, False, 0.0)
        return info

    def handle_tool_result_error(self, tool_name: str, result: Dict[str, Any],
                                 args: Optional[Dict[str, Any]] = None) -> ToolErrorInfo:
        """Classify a tool result that reports success=False."""
        error_type = result.get("error_type", "tool_execution_failed")
        message = result.get("message", "Unknown tool error")
        retryable = result.get("retryable", False)

        category = self._map_error_type(error_type)
        recoverable = retryable
        severity = ErrorSeverity.ERROR
        strategy = RecoveryStrategy.FALLBACK if retryable else RecoveryStrategy.STOP

        info = ToolErrorInfo(
            tool_name=tool_name,
            category=category,
            message=message,
            recoverable=recoverable,
            retryable=retryable,
            severity=severity,
            suggested_strategy=strategy,
            metadata={"args": args or {}, "error_type": error_type},
        )
        self._errors.append(info)
        self._log_error(info)
        return info

    def handle_llm_error(self, exc: Exception) -> ToolErrorInfo:
        """Classify an LLM call error."""
        info = ToolErrorInfo(
            tool_name="llm",
            category=ToolErrorCategory.EXTERNAL_API,
            message=str(exc),
            recoverable=True,
            retryable=True,
            severity=ErrorSeverity.ERROR,
            suggested_strategy=RecoveryStrategy.RETRY_LLM,
            exception=exc,
        )
        self._errors.append(info)
        self._log_error(info)
        return info

    def get_errors(self) -> List[ToolErrorInfo]:
        """Return all recorded errors."""
        return list(self._errors)

    def clear(self) -> None:
        """Clear recorded errors."""
        self._errors.clear()

    def has_errors(self) -> bool:
        return len(self._errors) > 0

    def to_result_dict(self) -> Dict[str, Any]:
        """Convert all errors to a serializable dict for API responses."""
        return {
            "tool_errors": [e.to_dict() for e in self._errors],
            "error_count": len(self._errors),
        }

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    def _classify(self, tool_name: str, exc: Exception) -> tuple:
        msg = str(exc).lower()
        tb = traceback.format_exc()

        if "timeout" in msg or "timed out" in msg:
            return (ToolErrorCategory.TOOL_TIMEOUT, True, True,
                    ErrorSeverity.WARNING, RecoveryStrategy.RETRY_TOOL)
        if "invalid" in msg or "argument" in msg or "parameter" in msg:
            return (ToolErrorCategory.INVALID_ARGUMENTS, False, False,
                    ErrorSeverity.ERROR, RecoveryStrategy.STOP)
        if "not found" in msg or "unknown" in msg:
            return (ToolErrorCategory.UNKNOWN_TOOL, False, False,
                    ErrorSeverity.ERROR, RecoveryStrategy.STOP)
        if "safety" in msg or "block" in msg or "violation" in msg:
            return (ToolErrorCategory.SAFETY_VIOLATION, False, False,
                    ErrorSeverity.ERROR, RecoveryStrategy.STOP)
        if "connection" in msg or "network" in msg or "api" in msg:
            return (ToolErrorCategory.EXTERNAL_API, True, True,
                    ErrorSeverity.ERROR, RecoveryStrategy.RETRY_TOOL)

        return (ToolErrorCategory.TOOL_EXECUTION, False, False,
                ErrorSeverity.ERROR, RecoveryStrategy.STOP)

    def _map_error_type(self, error_type: str) -> ToolErrorCategory:
        mapping = {
            "tool_execution_failed": ToolErrorCategory.TOOL_EXECUTION,
            "tool_timeout": ToolErrorCategory.TOOL_TIMEOUT,
            "tool_unavailable": ToolErrorCategory.EXTERNAL_API,
            "tool_invalid_input": ToolErrorCategory.INVALID_ARGUMENTS,
            "unknown_tool": ToolErrorCategory.UNKNOWN_TOOL,
            "tool_safety_violation": ToolErrorCategory.SAFETY_VIOLATION,
            "validation_error": ToolErrorCategory.INVALID_ARGUMENTS,
        }
        return mapping.get(error_type, ToolErrorCategory.TOOL_EXECUTION)

    def _log_error(self, info: ToolErrorInfo) -> None:
        self.logger.error(
            "Tool error: %s",
            info.category.value,
            extra={
                "tool": info.tool_name,
                "message": info.message,
                "recoverable": info.recoverable,
                "retryable": info.retryable,
                "severity": info.severity.value,
                "strategy": info.suggested_strategy.value,
                "metadata": info.metadata,
            },
        )
        if info.exception:
            self.logger.debug("Traceback:\n%s", traceback.format_exc())
