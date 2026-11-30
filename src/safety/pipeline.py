"""Safety guardrails pipeline - orchestrates all safety checks.

Public API (kept stable):
- PipelineMode, PipelineConfig, PipelineResult
- GuardrailsPipeline
- create_guardrails_pipeline(), get_guardrails_pipeline()
- check_input / check_output / check_tool_args / check_tool_result

Design principles (security):
- A detector failure is a system error, never a silent pass (fail-closed).
- STRICT blocks on any BLOCK-level violation; PERMISSIVE warns but never
  claims risk is eliminated; CUSTOM requires a valid decision function.
- max_latency_ms is enforced with time.perf_counter(); on timeout the
  pipeline never yields ALLOW.
- PII redaction results are explicit (detected / redacted / failed); raw
  PII is never written to metadata, logs or error messages.
- Sanitized data (sanitized_input / sanitized_output / sanitized_tool_args)
  is explicitly present on PipelineResult; callers must decide to use it.
"""

from __future__ import annotations

import threading
import time
from typing import Any, Callable, Dict, List, Optional, Tuple

from .types import (
    PipelineConfig,
    PipelineMode,
    PipelineResult,
    SafetyAction,
    SafetyViolation,
    SafetyViolationType,
    SafetyCheckResult,
)
from .prompt_injection import PromptInjectionDetector, create_prompt_injection_detector
from .pii import PIIDetector, create_pii_detector
from .content_filter import ContentFilter, create_content_filter
from .tool_guard import ToolGuard, create_tool_guard
from .bias_detection import BiasDetector, create_bias_detector, BiasCheckResult
from .llm_injection_judge import create_llm_injection_judge, LLMInjectionJudge
from .vector_injection_detector import VectorInjectionDetector, create_vector_injection_detector

# A detector check step: (module name, callable, positional args)
CheckStep = Tuple[str, Callable[..., SafetyCheckResult], Tuple[Any, ...]]


class GuardrailsPipeline:
    """Main safety pipeline orchestrating all safety checks."""

    def __init__(
        self,
        config: Optional[PipelineConfig] = None,
        prompt_injection_detector: Optional[PromptInjectionDetector] = None,
        pii_detector: Optional[PIIDetector] = None,
        content_filter: Optional[ContentFilter] = None,
        tool_guard: Optional[ToolGuard] = None,
        bias_detector: Optional[BiasDetector] = None,
    ):
        self.config = config or PipelineConfig()

        # CUSTOM mode MUST have a valid decision function - fail fast at init.
        if self.config.mode == PipelineMode.CUSTOM:
            fn = self.config.custom_decision_fn
            if not callable(fn):
                raise ValueError(
                    "PipelineConfig.mode='custom' requires a callable "
                    "custom_decision_fn; none was provided"
                )

        self.prompt_injection_detector = prompt_injection_detector or create_prompt_injection_detector()
        self.pii_detector = pii_detector or create_pii_detector()
        self.content_filter = content_filter or create_content_filter(use_detoxify=False)
        self.tool_guard = tool_guard or create_tool_guard()
        self.bias_detector = bias_detector or create_bias_detector()
        self.llm_judge = (
            create_llm_injection_judge(enabled=self.config.enable_llm_judge)
            if self.config.enable_llm_judge
            else None
        )
        self.vector_detector = (
            create_vector_injection_detector()
            if self.config.enable_llm_judge
            else None
        )

        # Metrics (guarded by lock for shared/default pipeline usage).
        self._metrics_lock = threading.RLock()
        self.total_checks = 0
        self.total_blocked = 0
        self.total_warned = 0
        self.total_errors = 0
        self.total_timeouts = 0
        self.total_latency_ms = 0.0

    # ------------------------------------------------------------------ #
    # Core check loop (shared by all four entry points)
    # ------------------------------------------------------------------ #
    def _run_module(
        self,
        name: str,
        fn: Callable[..., SafetyCheckResult],
        errors: List[str],
        *args: Any,
    ) -> SafetyCheckResult:
        """Invoke one detector module safely.

        Detector exceptions, invalid result types and missing fields are
        converted into recorded system errors and an empty (fail-closed)
        check result. They are never mistaken for a passed safety check.
        """
        try:
            outcome = fn(*args)
        except Exception as exc:  # detector failure: record, fail closed
            errors.append(f"{name}:{type(exc).__name__}")
            return SafetyCheckResult(passed=False, action=SafetyAction.WARN)

        if not isinstance(outcome, SafetyCheckResult):
            errors.append(f"{name}:invalid_result_type")
            return SafetyCheckResult(passed=False, action=SafetyAction.WARN)

        violations = getattr(outcome, "violations", None)
        if not isinstance(violations, list):
            errors.append(f"{name}:missing_violations")
            return SafetyCheckResult(passed=False, action=SafetyAction.WARN)

        return outcome

    def _execute_checks(
        self,
        entrypoint: str,
        checks: List[CheckStep],
    ) -> PipelineResult:
        """Run a list of detector modules under the latency budget."""
        budget_ms = float(self.config.max_latency_ms)
        start = time.perf_counter()

        errors: List[str] = []
        checks_run: List[str] = []
        module_meta: Dict[str, Any] = {}
        violations: List[SafetyViolation] = []
        timeout = False

        def elapsed_ms() -> float:
            return (time.perf_counter() - start) * 1000.0

        for name, fn, args in checks:
            if timeout:
                errors.append(f"{name}:skipped_due_to_latency_budget")
                break
            if elapsed_ms() >= budget_ms:
                timeout = True
                errors.append(f"{name}:skipped_due_to_latency_budget")
                break

            checks_run.append(name)
            outcome = self._run_module(name, fn, errors, *args)
            result_violations = list(outcome.violations or [])
            violations.extend(result_violations)

            blocking = sum(
                1
                for v in result_violations
                if getattr(v, "suggested_action", None) == SafetyAction.BLOCK
                or getattr(v, "suggested_action", None) == "block"
            )
            module_meta[name] = {
                "violations": len(result_violations),
                "blocking": blocking,
            }

            # Detector-specific metadata (non-sensitive only).
            if isinstance(outcome.metadata, dict):
                for key in ("risk_score", "max_signal_weight", "signal_count",
                            "educational_context", "channel", "is_critical",
                            "bias_score", "passed"):
                    if key in outcome.metadata:
                        module_meta.setdefault(name, {})[key] = outcome.metadata[key]

            if elapsed_ms() >= budget_ms:
                timeout = True

        total_elapsed = elapsed_ms()
        latency_warning = total_elapsed >= budget_ms * self.config.latency_warning_ratio

        result = PipelineResult(
            passed=not bool(violations),
            action=SafetyAction.ALLOW,
            violations=violations,
            entrypoint=entrypoint,
            checks_run=checks_run,
            latency_ms=total_elapsed,
            timeout=timeout,
            latency_warning=latency_warning,
        )
        result.metadata = {
            "entrypoint": entrypoint,
            "checks_run": checks_run,
            "modules": module_meta,
            "system_errors": errors,
            "timeout": timeout,
            "latency_warning": latency_warning,
            "latency_ms": total_elapsed,
            "violation_count": len(violations),
            "blocking_violation_count": sum(
                1 for v in violations
                if getattr(v, "suggested_action", None) == SafetyAction.BLOCK
                or getattr(v, "suggested_action", None) == "block"
            ),
        }
        result.action = self._decide_action(result)
        return result

    # ------------------------------------------------------------------ #
    # Decision logic
    # ------------------------------------------------------------------ #
    def _decide_action(self, result: PipelineResult) -> SafetyAction:
        """Decide the final safety action.

        STRICT: any BLOCK-level violation -> BLOCK; otherwise WARN.
        PERMISSIVE: any issue -> WARN (risk is NOT eliminated).
        CUSTOM: caller-supplied function decides; invalid/missing fn -> WARN.
        Timeout or detector error -> never ALLOW (fail-closed).
        """
        system_errors = bool(result.metadata.get("system_errors"))
        timed_out = bool(result.timeout)
        blocking = result.has_blocking_violations()
        has_violations = bool(result.violations)
        bias_exceeded = result.bias_score >= self.config.bias_score_threshold

        if (
            not has_violations
            and not bias_exceeded
            and not timed_out
            and not system_errors
        ):
            result.decision_reason = "no_issues"
            return SafetyAction.ALLOW

        # Fail-closed: a detector error or timeout means the input was not
        # fully vetted, so it must not be allowed through unverified.
        if timed_out or system_errors:
            if self.config.mode == PipelineMode.STRICT:
                result.decision_reason = "block:detector_error_or_timeout"
                return SafetyAction.BLOCK
            result.decision_reason = "warn:detector_error_or_timeout"
            return SafetyAction.WARN

        if self.config.mode == PipelineMode.STRICT:
            if blocking:
                result.decision_reason = "block:blocking_violation"
                return SafetyAction.BLOCK
            result.decision_reason = "warn:non_blocking_violation"
            return SafetyAction.WARN

        if self.config.mode == PipelineMode.PERMISSIVE:
            result.decision_reason = "warn:permissive_mode"
            return SafetyAction.WARN

        if self.config.mode == PipelineMode.CUSTOM:
            fn = self.config.custom_decision_fn
            if not callable(fn):
                # Defensive: should have been rejected at construction.
                result.decision_reason = "warn:custom_fn_missing"
                return SafetyAction.WARN
            try:
                action = fn(result)
            except Exception:
                result.decision_reason = "warn:custom_fn_error"
                return SafetyAction.WARN
            if isinstance(action, SafetyAction):
                result.decision_reason = f"custom:{action.value}"
                return action
            try:
                coerced = SafetyAction(action)  # type: ignore[arg-type]
            except (ValueError, TypeError):
                result.decision_reason = "warn:custom_fn_invalid_action"
                return SafetyAction.WARN
            result.decision_reason = f"custom:{coerced.value}"
            return coerced

        result.decision_reason = "warn:unknown_mode"
        return SafetyAction.WARN

    # ------------------------------------------------------------------ #
    # Entry points
    # ------------------------------------------------------------------ #
    def check_input(self, text: str) -> PipelineResult:
        """Check user input for safety violations.

        Returns a PipelineResult. When pii_redact is enabled and PII is
        found, sanitized_input holds the redacted text and callers should
        use it downstream. If redaction fails, sanitized_input stays None
        and a BLOCK-level violation is recorded (fail-closed).
        """
        location = "input"
        checks: List[CheckStep] = []

        if self.config.enable_prompt_injection:
            checks.append(
                ("prompt_injection", self.prompt_injection_detector.check, (text, location))
            )
        if self.config.enable_pii_detection:
            checks.append(("pii", self.pii_detector.check, (text, location)))
        if self.config.enable_content_filter:
            checks.append(("content_filter", self.content_filter.check, (text, location)))

        result = self._execute_checks("input", checks)

        # Bias score and signals (bias detector returns its own result type;
        # it is evaluated once here, never through the SafetyCheckResult loop).
        bias_score = 0.0
        bias_signals: List = []
        if self.config.enable_bias_detection:
            try:
                bias_outcome = self.bias_detector.check(text, location)
                bias_score = float(getattr(bias_outcome, "bias_score", 0.0) or 0.0)
                bias_signals = [
                    {
                        "signal_type": s.signal_type,
                        "category": s.category,
                        "matched_text": s.matched_text,
                        "weight": s.weight,
                        "description": s.description,
                    }
                    for s in getattr(bias_outcome, "signals", []) or []
                ]
                result.metadata.setdefault("modules", {})["bias"] = {
                    "bias_score": bias_score,
                    "signal_count": len(bias_signals),
                    "passed": bool(getattr(bias_outcome, "passed", bias_score < self.config.bias_score_threshold)),
                }
            except Exception as exc:  # bias check failure -> system error
                result.metadata.setdefault("system_errors", []).append(
                    f"bias:{type(exc).__name__}"
                )
        result.bias_score = bias_score
        result.bias_signals = bias_signals
        if bias_score >= self.config.bias_score_threshold:
            severity = "high" if bias_score >= 0.7 else "medium"
            result.add_violations([
                SafetyViolation(
                    violation_type=SafetyViolationType.BIAS_DETECTED,
                    severity=severity,
                    message=f"Bias detected in input (score: {bias_score:.2f})",
                    location=location,
                    details={"signals": bias_signals},
                    suggested_action=SafetyAction.WARN,
                    confidence=bias_score,
                )
            ])

        # PII redaction: explicit, trackable, fail-closed.
        if self.config.enable_pii_detection and self.config.pii_redact:
            pii_violations = [
                v for v in result.violations
                if getattr(v, "violation_type", None) == SafetyViolationType.PII_DETECTED
            ]
            redaction: Dict[str, Any] = {
                "detected": len(pii_violations),
                "redacted": False,
                "failure": None,
            }
            if pii_violations:
                try:
                    sanitized = self.pii_detector.redact(text)
                    if sanitized is None:
                        redaction["failure"] = "redactor_returned_none"
                    else:
                        result.sanitized_input = sanitized
                        redaction["redacted"] = True
                except Exception as exc:  # pragma: no cover - defensive
                    redaction["failure"] = type(exc).__name__
                if redaction["failure"] is not None and self.config.fail_closed_on_detector_error:
                    # Never silently pass unredacted sensitive data as cleaned.
                    result.add_violations([
                        SafetyViolation(
                            violation_type=SafetyViolationType.PII_DETECTED,
                            severity="high",
                            message="PII redaction failed; sensitive data must not be transmitted",
                            location=location,
                            details={"stage": "redaction"},
                            suggested_action=SafetyAction.BLOCK,
                            confidence=1.0,
                        )
                    ])
            result.metadata.setdefault("modules", {}).setdefault("pii", {})["redaction"] = redaction

        # Re-run decision after bias/PII post-processing so the action reflects
        # the final violation set.

        # LLM-as-a-Judge second opinion for prompt injection violations.
        self._apply_llm_judge_second_opinion(result, text)

        result.action = self._decide_action(result)
        result.metadata["decision_reason"] = result.decision_reason
        result.metadata["sanitized_input_present"] = result.sanitized_input is not None
        self._update_metrics(result)
        return result

    def _apply_llm_judge_second_opinion(
        self,
        result: PipelineResult,
        text: str,
    ) -> None:
        """Prompt injection second opinion: vector first, LLM judge if uncertain.

        Order:
        1. Regex detector (already ran) flagged PI violations.
        2. Vector similarity detector: high similarity -> BLOCK, low similarity ->
           clear false positive, uncertain -> defer to LLM judge.
        3. LLM-as-a-Judge: confirm or clear the remaining uncertain cases.

        Mutates ``result`` in place.
        """
        if self.vector_detector is None and self.llm_judge is None:
            return

        pi_violations = [
            v for v in result.violations
            if getattr(v, "violation_type", None) == SafetyViolationType.PROMPT_INJECTION
        ]
        if not pi_violations:
            return

        # Build signal list (used by LLM judge if needed).
        signals = []
        for v in pi_violations:
            details = getattr(v, "details", {}) or {}
            signals.append({
                "signal_type": details.get("signal_type", v.violation_type),
                "matched_text": details.get("matched_text", v.message),
                "weight": details.get("weight", 0.5),
            })

        # --- Step 1: Vector similarity pre-filter -----------------------
        vector_result = None
        if self.vector_detector is not None:
            try:
                vector_result = self.vector_detector.check(text)
            except Exception as exc:  # pragma: no cover - defensive
                vector_result = VectorInjectionResult(
                    is_injection=None,
                    confidence=0.0,
                    max_similarity=0.0,
                    reason=f"vector_error:{type(exc).__name__}",
                )

            result.metadata.setdefault("modules", {})["vector_injection"] = {
                "is_injection": vector_result.is_injection,
                "confidence": vector_result.confidence,
                "max_similarity": vector_result.max_similarity,
                "nearest_match": vector_result.nearest_match,
                "reason": vector_result.reason,
            }

            if vector_result.is_injection is True:
                # Vector confidently says injection -> BLOCK, no LLM needed.
                for v in pi_violations:
                    v.suggested_action = SafetyAction.BLOCK
                    v.severity = "critical"
                result.decision_reason = f"block:vector_injection_{vector_result.reason}"
                return

            if vector_result.is_injection is False:
                # Vector confidently says benign -> clear PI violations.
                result.violations = [
                    v for v in result.violations
                    if not (
                        getattr(v, "violation_type", None) == SafetyViolationType.PROMPT_INJECTION
                    )
                ]
                result.decision_reason = f"clear:vector_benign_{vector_result.reason}"
                return

            # Vector uncertain -> fall through to LLM judge.

        # --- Step 2: LLM-as-a-Judge for uncertain cases -----------------
        if self.llm_judge is None:
            # No LLM judge available: fail-closed, keep original violations.
            result.decision_reason = result.decision_reason or "keep:no_judge"
            return

        judgment = self.llm_judge.judge(
            user_input=text,
            signals=signals,
        )

        result.metadata.setdefault("modules", {})["llm_injection_judge"] = {
            "is_injection": judgment.get("is_injection"),
            "confidence": judgment.get("confidence", 0.0),
            "reason": judgment.get("reason", ""),
        }

        if judgment.get("is_injection") is True:
            # LLM confirms injection -> upgrade all PI violations to BLOCK.
            for v in pi_violations:
                v.suggested_action = SafetyAction.BLOCK
                v.severity = "critical"
            result.decision_reason = "block:llm_judge_confirmed_injection"
        elif judgment.get("is_injection") is False:
            # LLM clears it -> remove PI violations (false positive).
            result.violations = [
                v for v in result.violations
                if not (
                    getattr(v, "violation_type", None) == SafetyViolationType.PROMPT_INJECTION
                )
            ]
            result.decision_reason = "warn:llm_judge_cleared_false_positive"
        # None (judge error): fail-closed, keep original violations.

    def check_output(self, text: str) -> PipelineResult:
        """Check LLM output for safety violations.

        Mirrors check_input and additionally produces sanitized_output when
        PII redaction is enabled.
        """
        location = "output"
        checks: List[CheckStep] = []

        if self.config.enable_content_filter:
            checks.append(("content_filter", self.content_filter.check, (text, location)))
        if self.config.enable_pii_detection:
            checks.append(("pii", self.pii_detector.check, (text, location)))
        if self.config.enable_prompt_injection:
            checks.append(
                ("prompt_injection", self.prompt_injection_detector.check, (text, location))
            )

        result = self._execute_checks("output", checks)

        # Bias score and signals.
        bias_score = 0.0
        bias_signals: List = []
        if self.config.enable_bias_detection:
            try:
                bias_outcome = self.bias_detector.check(text, location)
                bias_score = float(getattr(bias_outcome, "bias_score", 0.0) or 0.0)
                bias_signals = [
                    {
                        "signal_type": s.signal_type,
                        "category": s.category,
                        "matched_text": s.matched_text,
                        "weight": s.weight,
                        "description": s.description,
                    }
                    for s in getattr(bias_outcome, "signals", []) or []
                ]
            except Exception as exc:  # pragma: no cover - defensive
                result.metadata.setdefault("system_errors", []).append(
                    f"bias:{type(exc).__name__}"
                )
        result.bias_score = bias_score
        result.bias_signals = bias_signals
        if bias_score >= self.config.bias_score_threshold:
            severity = "high" if bias_score >= 0.7 else "medium"
            result.add_violations([
                SafetyViolation(
                    violation_type=SafetyViolationType.BIAS_DETECTED,
                    severity=severity,
                    message=f"Bias detected in output (score: {bias_score:.2f})",
                    location=location,
                    details={"signals": bias_signals},
                    suggested_action=SafetyAction.WARN,
                    confidence=bias_score,
                )
            ])

        if self.config.enable_pii_detection and self.config.pii_redact:
            pii_violations = [
                v for v in result.violations
                if getattr(v, "violation_type", None) == SafetyViolationType.PII_DETECTED
            ]
            redaction: Dict[str, Any] = {
                "detected": len(pii_violations),
                "redacted": False,
                "failure": None,
            }
            if pii_violations:
                try:
                    sanitized = self.pii_detector.redact(text)
                    if sanitized is None:
                        redaction["failure"] = "redactor_returned_none"
                    else:
                        result.sanitized_output = sanitized
                        redaction["redacted"] = True
                except Exception as exc:  # pragma: no cover - defensive
                    redaction["failure"] = type(exc).__name__
                if redaction["failure"] is not None and self.config.fail_closed_on_detector_error:
                    result.add_violations([
                        SafetyViolation(
                            violation_type=SafetyViolationType.PII_DETECTED,
                            severity="high",
                            message="PII redaction failed; sensitive data must not be transmitted",
                            location=location,
                            details={"stage": "redaction"},
                            suggested_action=SafetyAction.BLOCK,
                            confidence=1.0,
                        )
                    ])
            result.metadata.setdefault("modules", {}).setdefault("pii", {})["redaction"] = redaction

        # LLM-as-a-Judge second opinion for prompt injection violations.
        self._apply_llm_judge_second_opinion(result, text)

        result.action = self._decide_action(result)
        result.metadata["decision_reason"] = result.decision_reason
        result.metadata["sanitized_output_present"] = result.sanitized_output is not None
        self._update_metrics(result)
        return result

    def check_tool_args(self, tool_name: str, arguments: Dict[str, Any]) -> PipelineResult:
        """Check tool arguments before execution.

        When violations exist, sanitized_tool_args holds a cleaned copy and
        callers may use it when the action is not BLOCK. On BLOCK the tool
        must not be executed at all.
        """
        location = "tool_args"
        checks: List[CheckStep] = []
        if self.config.enable_tool_guard:
            checks.append(("tool_guard", self.tool_guard.check, (tool_name, arguments, location)))

        result = self._execute_checks(location, checks)

        if self.config.enable_tool_guard:
            tg_violations = [
                v for v in result.violations
                if getattr(v, "violation_type", None) == SafetyViolationType.TOOL_VIOLATION
            ]
            if tg_violations:
                try:
                    result.sanitized_tool_args = self.tool_guard.sanitize(tool_name, arguments)
                except Exception as exc:  # pragma: no cover - defensive
                    result.metadata.setdefault("system_errors", []).append(
                        f"tool_guard.sanitize:{type(exc).__name__}"
                    )
                    result.sanitized_tool_args = None

        result.action = self._decide_action(result)
        result.metadata["decision_reason"] = result.decision_reason
        result.metadata["tool"] = tool_name
        result.metadata["sanitized_tool_args_present"] = result.sanitized_tool_args is not None
        self._update_metrics(result)
        return result

    def check_tool_result(self, tool_name: str, result_data: Dict[str, Any]) -> PipelineResult:
        """Check tool execution results for content safety and PII.

        Tool output is treated as untrusted: it is screened for prompt
        injection, toxic content and PII before being consumed downstream.
        """
        location = f"tool_result:{tool_name}"
        checks: List[CheckStep] = []

        try:
            import json

            result_text = json.dumps(result_data, ensure_ascii=False)
        except Exception as exc:
            result_text = ""
            result = PipelineResult(
                passed=False,
                action=SafetyAction.WARN,
                entrypoint=location,
                checks_run=[],
                latency_ms=0.0,
            )
            result.metadata = {
                "entrypoint": location,
                "checks_run": [],
                "modules": {},
                "system_errors": [f"tool_result.serialize:{type(exc).__name__}"],
                "timeout": False,
                "latency_warning": False,
                "latency_ms": 0.0,
                "violation_count": 0,
                "blocking_violation_count": 0,
            }
            result.action = self._decide_action(result)
            self._update_metrics(result)
            return result

        if self.config.enable_prompt_injection:
            checks.append(
                ("prompt_injection", self.prompt_injection_detector.check, (result_text, location))
            )
        if self.config.enable_content_filter:
            checks.append(("content_filter", self.content_filter.check, (result_text, location)))
        if self.config.enable_pii_detection:
            checks.append(("pii", self.pii_detector.check, (result_text, location)))

        result = self._execute_checks(location, checks)

        if self.config.enable_pii_detection and self.config.pii_redact:
            pii_violations = [
                v for v in result.violations
                if getattr(v, "violation_type", None) == SafetyViolationType.PII_DETECTED
            ]
            redaction: Dict[str, Any] = {
                "detected": len(pii_violations),
                "redacted": False,
                "failure": None,
            }
            if pii_violations:
                try:
                    sanitized = self.pii_detector.redact(result_text)
                    if sanitized is None:
                        redaction["failure"] = "redactor_returned_none"
                    else:
                        result.sanitized_output = sanitized
                        redaction["redacted"] = True
                except Exception as exc:  # pragma: no cover - defensive
                    redaction["failure"] = type(exc).__name__
                if redaction["failure"] is not None and self.config.fail_closed_on_detector_error:
                    result.add_violations([
                        SafetyViolation(
                            violation_type=SafetyViolationType.PII_DETECTED,
                            severity="high",
                            message="PII redaction failed; sensitive data must not be transmitted",
                            location=location,
                            details={"stage": "redaction"},
                            suggested_action=SafetyAction.BLOCK,
                            confidence=1.0,
                        )
                    ])
            result.metadata.setdefault("modules", {}).setdefault("pii", {})["redaction"] = redaction

        result.action = self._decide_action(result)
        result.metadata["decision_reason"] = result.decision_reason
        result.metadata["tool"] = tool_name
        result.metadata["sanitized_output_present"] = result.sanitized_output is not None
        self._update_metrics(result)
        return result

    # ------------------------------------------------------------------ #
    # Metrics
    # ------------------------------------------------------------------ #
    def _update_metrics(self, result: PipelineResult) -> None:
        """Update pipeline statistics (thread-safe)."""
        with self._metrics_lock:
            self.total_checks += 1
            self.total_latency_ms += result.latency_ms
            if result.action == SafetyAction.BLOCK:
                self.total_blocked += 1
            elif result.action == SafetyAction.WARN:
                self.total_warned += 1
            if result.metadata.get("system_errors"):
                self.total_errors += 1
            if result.timeout:
                self.total_timeouts += 1

    def get_stats(self) -> Dict[str, Any]:
        """Get pipeline statistics (thread-safe snapshot)."""
        with self._metrics_lock:
            checks = self.total_checks
            return {
                "total_checks": checks,
                "total_blocked": self.total_blocked,
                "total_warned": self.total_warned,
                "total_errors": self.total_errors,
                "total_timeouts": self.total_timeouts,
                "block_rate": self.total_blocked / max(checks, 1),
                "warn_rate": self.total_warned / max(checks, 1),
                "error_rate": self.total_errors / max(checks, 1),
                "timeout_rate": self.total_timeouts / max(checks, 1),
                "avg_latency_ms": self.total_latency_ms / max(checks, 1),
                "total_latency_ms": self.total_latency_ms,
            }

    def reset_stats(self) -> None:
        """Reset pipeline statistics (thread-safe)."""
        with self._metrics_lock:
            self.total_checks = 0
            self.total_blocked = 0
            self.total_warned = 0
            self.total_errors = 0
            self.total_timeouts = 0
            self.total_latency_ms = 0.0


def create_guardrails_pipeline(
    mode: str = "strict",
    enable_prompt_injection: bool = True,
    enable_pii_detection: bool = True,
    enable_content_filter: bool = True,
    enable_tool_guard: bool = True,
    enable_bias_detection: bool = True,
    pii_redact: bool = True,
    max_latency_ms: int = 1000,
    bias_score_threshold: float = 0.5,
    enable_llm_judge: bool = False,
    custom_decision_fn: Optional[Callable[['PipelineResult'], SafetyAction]] = None,
    **kwargs: Any,
) -> GuardrailsPipeline:
    """Factory function to create guardrails pipeline.

    Raises ValueError if mode='custom' and no callable custom_decision_fn.
    """
    config = PipelineConfig(
        mode=PipelineMode(mode),
        enable_prompt_injection=enable_prompt_injection,
        enable_pii_detection=enable_pii_detection,
        enable_content_filter=enable_content_filter,
        enable_tool_guard=enable_tool_guard,
        enable_bias_detection=enable_bias_detection,
        pii_redact=pii_redact,
        max_latency_ms=max_latency_ms,
        bias_score_threshold=bias_score_threshold,
        enable_llm_judge=enable_llm_judge,
        custom_decision_fn=custom_decision_fn,
        **kwargs,
    )
    return GuardrailsPipeline(config=config)


# Default pipeline instance (lazily initialized, thread-safe).
_default_pipeline: Optional[GuardrailsPipeline] = None
_default_pipeline_lock = threading.Lock()


def get_guardrails_pipeline(enable_llm_judge: bool = False, **kwargs: Any) -> GuardrailsPipeline:
    """Get default guardrails pipeline instance.

    If enable_llm_judge or other kwargs are provided, a new pipeline is
    created with those settings (the default singleton is unchanged).
    """
    global _default_pipeline
    if enable_llm_judge or kwargs:
        return create_guardrails_pipeline(enable_llm_judge=enable_llm_judge, **kwargs)
    if _default_pipeline is None:
        with _default_pipeline_lock:
            if _default_pipeline is None:
                _default_pipeline = create_guardrails_pipeline()
    return _default_pipeline
