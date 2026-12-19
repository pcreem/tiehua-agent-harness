"""LangGraph-based Harness for Agent Execution — hardened version.

Key fixes over the previous implementation:
1.  Safety routing is conditional: blocked input never reaches the agent;
    blocked output never escapes as an accepted answer.
2.  Safety-check exceptions are fail-closed and distinguished from
    detected violations and ordinary agent errors.
3.  Retry semantics: max_retries = retries AFTER the initial attempt
    (max_retries=2 -> at most 3 agent executions). The harness enforces
    the limit independently of RetryPolicy.
4.  Terminal statuses cannot be overwritten downstream; safety blocks
    never trigger an ordinary retry.
5.  Real human-in-the-loop via langgraph `interrupt()` with pause/resume.
6.  Per-run thread isolation by default, explicit thread reuse supported.
7.  Deep config merging that preserves the required thread_id.
8.  Explicit deterministic/LLM-Judge combination policy (hard constraints win).
9.  Real fallback path (Option B: optional fallback_fn, else controlled degraded result).
10. Sanitized input is actually used downstream (via metadata + query override contract).

NOTE: HarnessGraphState (src/harness/graph_types.py) must expose the extra
keys referenced below. A suggested TypedDict is provided at the bottom of
this file in the `SUGGESTED_GRAPH_STATE` block.
"""

from typing import Optional, Callable, Literal, Any
import logging
import uuid
import copy

from langgraph.graph import StateGraph, END
from langgraph.graph.state import CompiledStateGraph
from langgraph.checkpoint.memory import MemorySaver
from langgraph.types import Command, interrupt

from src.state import AgentState
from src.errors.classifier import ErrorClassifier
from src.errors.models import ClassifiedError, ErrorContext
from src.harness.retry import RetryPolicy, RetryDecision
from src.harness.feedback import FeedbackBuilder
from src.harness.graph_types import HarnessGraphState
from src.harness.language_detector import create_language_detector_node
from src.harness.intent_classifier import create_intent_classifier_node
from src.evaluation.deterministic import evaluate
from src.evaluation.registry import get_registry
from src.evaluation.llm_judge import create_llm_judge_evaluator
from src.safety import get_guardrails_pipeline

logger = logging.getLogger(__name__)

# Statuses that, once set, must never be overwritten by downstream nodes.
# Includes all AgentState terminal statuses (success, out_of_scope, refused,
# partial_success, tool_error) plus harness-specific ones (passed, failed,
# fallback, blocked, review_rejected, no_data).
TERMINAL_STATUSES = frozenset({
    "passed", "failed", "fallback", "blocked", "review_rejected",
    "no_data", "success", "out_of_scope", "refused", "partial_success", "tool_error",
})
# Safety-block statuses: distinct from ordinary failures, never retryable.
SAFETY_BLOCK_STATUSES = frozenset({"blocked"})
# NO_DATA is terminal: reasonable search completed with no matching data,
# must not enter an infinite retry loop.
NO_RETRY_TERMINAL_STATUSES = frozenset({"no_data"})
# Configurable keys that callers are allowed to override via config.
# thread_id is intentionally allowable (thread management); all other
# configurable fields are protected from external override.
ALLOWED_CONFIGURABLE_KEYS = frozenset({"thread_id"})


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _is_terminal(agent_state: AgentState) -> bool:
    return getattr(agent_state, "status", None) in TERMINAL_STATUSES


def _merge_config(base: dict, override: Optional[dict]) -> dict:
    """Deep-merge a user config into the base graph config.

    Nested ``configurable`` dictionaries are merged key-by-key so a caller
    cannot accidentally drop the required ``thread_id``. Only keys in
    ALLOWED_CONFIGURABLE_KEYS may be overridden; all other configurable
    fields are protected.
    """
    merged = copy.deepcopy(base)
    if not override:
        return merged
    for key, value in override.items():
        if key == "configurable" and isinstance(value, dict) and isinstance(merged.get("configurable"), dict):
            for ckey, cval in value.items():
                if ckey in ALLOWED_CONFIGURABLE_KEYS:
                    merged["configurable"][ckey] = cval
                else:
                    logger.warning("Ignoring override of protected configurable key: %s", ckey)
        else:
            merged[key] = value
    return merged


def _extract_violations(safety_result) -> list[dict]:
    """Normalize violation objects into plain dicts for state storage."""
    out = []
    for v in getattr(safety_result, "violations", None) or []:
        out.append({
            "type": v.violation_type.value if hasattr(v.violation_type, "value") else v.violation_type,
            "severity": v.severity,
            "message": v.message,
            "location": v.location,
            "details": v.details,
            "suggested_action": v.suggested_action.value if hasattr(v.suggested_action, "value") else v.suggested_action,
            "confidence": v.confidence,
        })
    return out


def _action_str(action) -> str:
    return action.value if hasattr(action, "value") else str(action)


def _latest_message(agent_state: AgentState, role: str) -> Optional[str]:
    msgs = [m for m in agent_state.messages if m.get("role") == role]
    if not msgs:
        return None
    return msgs[-1].get("content", "")


# ---------------------------------------------------------------------------
# Graph factory
# ---------------------------------------------------------------------------

def create_harness_graph(
    agent_fn: Callable[[AgentState], AgentState],
    evaluator_fn: Optional[Callable] = None,
    error_classifier: Optional[ErrorClassifier] = None,
    retry_policy: Optional[RetryPolicy] = None,
    max_retries: int = 1,
    enable_safety: bool = True,
    enable_llm_judge: bool = False,
    enable_safety_llm_judge: bool = False,
    enable_human_review: bool = False,
    fallback_fn: Optional[Callable[[AgentState], AgentState]] = None,
    review_required_fn: Optional[Callable[[AgentState, dict], bool]] = None,
) -> CompiledStateGraph:
    """Create the LangGraph state graph for harness execution."""
    if max_retries < 0:
        raise ValueError(f"max_retries must be >= 0, got {max_retries}")

    evaluator_fn = evaluator_fn or evaluate
    error_classifier = error_classifier or ErrorClassifier(max_retries=max_retries)
    retry_policy = retry_policy or RetryPolicy(max_retries=max_retries)
    safety_pipeline = get_guardrails_pipeline(enable_llm_judge=enable_safety_llm_judge) if enable_safety else None

    if enable_llm_judge:
        try:
            registry = get_registry()
            if "llm_judge" not in registry.names():
                registry.register("llm_judge", create_llm_judge_evaluator())
        except Exception as e:
            logger.warning("LLM Judge not available: %s", e)

    workflow = StateGraph(HarnessGraphState)

    workflow.add_node("language_detection", create_language_detector_node())
    workflow.add_node("intent_classification", create_intent_classifier_node())

    if enable_safety:
        workflow.add_node("safety_input_check", _create_safety_input_node(safety_pipeline))

    workflow.add_node("agent_execution", _create_agent_node(agent_fn))

    if enable_safety:
        workflow.add_node("safety_output_check", _create_safety_output_node(safety_pipeline))

    workflow.add_node("evaluation", _create_evaluation_node(evaluator_fn, enable_llm_judge))
    workflow.add_node("error_classification", _create_classification_node(error_classifier))
    workflow.add_node("feedback_builder", _create_feedback_node())
    workflow.add_node("retry_decision", _create_retry_decision_node(retry_policy))
    workflow.add_node("human_review", _create_human_review_node(review_required_fn))
    workflow.add_node("fallback", _create_fallback_node(fallback_fn, safety_pipeline))
    workflow.add_node("safety_output_recheck", _create_safety_output_recheck_node(safety_pipeline))
    workflow.add_node("finalize", _create_finalize_node())

    workflow.set_entry_point("language_detection")
    workflow.add_edge("language_detection", "intent_classification")

    if enable_safety:
        workflow.add_edge("intent_classification", "safety_input_check")
        # Conditional: allowed -> agent, blocked/failed -> finalize (never execute agent)
        workflow.add_conditional_edges(
            "safety_input_check",
            _route_after_input_safety,
            {
                "allow": "agent_execution",
                "block": "finalize",      # terminal, safe path
                "error": "finalize",      # fail-closed on checker failure
            },
        )
        workflow.add_edge("agent_execution", "safety_output_check")
        workflow.add_conditional_edges(
            "safety_output_check",
            _route_after_output_safety,
            {
                "allow": "evaluation",
                "block": "finalize",      # unsafe output is NOT accepted
                "error": "finalize",      # fail-closed: unverified output is not accepted
            },
    )
    else:
        workflow.add_edge("intent_classification", "agent_execution")
        workflow.add_edge("agent_execution", "evaluation")

    workflow.add_edge("evaluation", "error_classification")
    workflow.add_edge("error_classification", "feedback_builder")
    workflow.add_edge("feedback_builder", "retry_decision")

    workflow.add_conditional_edges(
        "retry_decision",
        _route_retry_decision,
        {
            # Retry must always re-run the agent (with accumulated feedback),
            # then pass through safety_output_check -> evaluation again.
            "retry": "agent_execution",
            "stop": "human_review" if enable_human_review else "finalize",
            "fallback": "fallback",
        },
    )

    if enable_human_review:
        workflow.add_conditional_edges(
            "human_review",
            _route_after_human_review,
            {
                # Approved output still passes the final output safety gate.
                "approved": "safety_output_recheck",
                "rejected": "fallback",
                "unresolved": "finalize",
                "skip": "finalize",
            },
        )

    # Fallback output always passes the final output safety gate before finalize.
    workflow.add_edge("fallback", "safety_output_recheck")
    workflow.add_edge("safety_output_recheck", "finalize")
    workflow.add_edge("finalize", END)

    return workflow.compile(checkpointer=MemorySaver())


# ---------------------------------------------------------------------------
# Nodes
# ---------------------------------------------------------------------------

def _create_agent_node(agent_fn: Callable[[AgentState], AgentState]):
    """Node: Execute agent with tool calling."""
    def node(state: HarnessGraphState) -> HarnessGraphState:
        agent_state = state["agent_state"]
        if _is_terminal(agent_state):
            # Never execute the agent after a terminal decision (e.g. safety block).
            new_state = copy.deepcopy(state)
            new_state["current_node"] = "agent_execution"
            return new_state

        agent_state.set_status("running")
        logger.info("Agent execution: attempt %d", agent_state.attempt + 1)

        try:
            agent_state = agent_fn(agent_state)
        except Exception as e:
            logger.exception("Agent execution failed")
            # Clear any unconfirmed partial answer so stale output cannot leak.
            agent_state.answer = None
            agent_state.set_error({"type": "agent_execution_failed", "message": str(e)})
            agent_state.set_status("failed")

        new_state = copy.deepcopy(state)
        new_state["agent_state"] = agent_state
        new_state["current_node"] = "agent_execution"
        new_state["execution_path"] = state.get("execution_path", []) + ["agent_execution"]
        return new_state
    return node


def _create_safety_input_node(safety_pipeline):
    """Node: Check user input; record an explicit decision in graph state.

    Fail-closed: if the checker itself raises, the decision is ``error``
    and execution terminates without invoking the agent. Distinguishes
    ``safety_violation`` (detected policy violation) from
    ``safety_check_error`` (checker threw an exception) for monitoring.
    """
    def node(state: HarnessGraphState) -> HarnessGraphState:
        agent_state = state["agent_state"]
        decision = {"action": "allow", "violations": [], "error": None, "error_type": None}

        try:
            latest_query = _latest_message(agent_state, "user")
            if latest_query is not None:
                safety_result = safety_pipeline.check_input(latest_query)
                decision["action"] = _action_str(getattr(safety_result, "action", "allow"))
                decision["violations"] = _extract_violations(safety_result)

                if decision["violations"]:
                    decision["error_type"] = "safety_violation"
                    existing = getattr(agent_state, "safety_violations", None) or []
                    agent_state.safety_violations = existing + decision["violations"]

                if decision["action"] == "block":
                    # Terminal, safety-specific status; distinct from ordinary failure.
                    agent_state.set_status("blocked")
                    agent_state.add_feedback({
                        "type": "safety_block",
                        "message": "Input blocked by safety policy",
                        "error_type": "safety_violation",
                    })

                sanitized = getattr(safety_result, "sanitized_input", None)
                if sanitized:
                    agent_state.metadata = agent_state.metadata or {}
                    # Audit trail keeps the original query; the sanitized text
                    # is what downstream processing must consume.
                    agent_state.metadata["original_query"] = latest_query
                    agent_state.metadata["sanitized_input"] = sanitized
                    agent_state.query = sanitized

        except Exception as e:
            # Fail-closed: a broken checker is treated as "do not proceed".
            logger.exception("Safety input check failed (fail-closed)")
            decision = {"action": "error", "violations": [], "error": type(e).__name__, "error_type": "safety_check_error"}
            agent_state.set_status("blocked")
            agent_state.add_feedback({
                "type": "safety_check_failed",
                "message": "Input safety check could not complete; execution blocked",
                "error_type": "safety_check_error",
            })

        new_state = copy.deepcopy(state)
        new_state["agent_state"] = agent_state
        new_state["input_safety_decision"] = decision
        new_state["current_node"] = "safety_input_check"
        new_state["execution_path"] = state.get("execution_path", []) + ["safety_input_check"]
        return new_state
    return node


def _create_safety_output_node(safety_pipeline):
    """Node: Check agent output; record an explicit decision in graph state.

    On block, the unsafe assistant message is replaced with a safe refusal so
    it can never be returned as the accepted answer. The violation metadata is
    preserved (in safety_violations / graph state) for auditing.
    Distinguishes ``safety_violation`` from ``safety_check_error`` for monitoring.
    """
    def node(state: HarnessGraphState) -> HarnessGraphState:
        agent_state = state["agent_state"]
        decision = {"action": "allow", "violations": [], "error": None, "error_type": None}

        try:
            latest_output = _latest_message(agent_state, "assistant")
            if latest_output is not None:
                safety_result = safety_pipeline.check_output(latest_output)
                decision["action"] = _action_str(getattr(safety_result, "action", "allow"))
                decision["violations"] = _extract_violations(safety_result)

                if decision["violations"]:
                    decision["error_type"] = "safety_violation"
                    existing = getattr(agent_state, "safety_violations", None) or []
                    agent_state.safety_violations = existing + decision["violations"]

                if decision["action"] == "block":
                    # Supress the unsafe content from the public response,
                    # keep it only in metadata for auditing (never logged).
                    agent_state.metadata = agent_state.metadata or {}
                    agent_state.metadata["suppressed_output"] = latest_output
                    safe_refusal = (
                        "I can't provide that response because it violates "
                        "content safety policy."
                    )
                    assistant_msgs = [m for m in agent_state.messages if m.get("role") == "assistant"]
                    if assistant_msgs:
                        agent_state.messages[agent_state.messages.index(assistant_msgs[-1])]["content"] = safe_refusal
                    else:
                        agent_state.add_message("assistant", safe_refusal)
                    agent_state.set_status("blocked")
                    agent_state.add_feedback({
                        "type": "safety_block",
                        "message": "Output blocked by safety policy",
                        "error_type": "safety_violation",
                    })

        except Exception as e:
            # Fail-closed: unverified output is not accepted.
            logger.exception("Safety output check failed (fail-closed)")
            decision = {"action": "error", "violations": [], "error": type(e).__name__, "error_type": "safety_check_error"}
            agent_state.set_status("blocked")
            agent_state.add_feedback({
                "type": "safety_check_failed",
                "message": "Output safety check could not complete; output not accepted",
                "error_type": "safety_check_error",
            })

        new_state = copy.deepcopy(state)
        new_state["agent_state"] = agent_state
        new_state["output_safety_decision"] = decision
        new_state["current_node"] = "safety_output_check"
        new_state["execution_path"] = state.get("execution_path", []) + ["safety_output_check"]
        return new_state
    return node


def _create_evaluation_node(evaluator_fn: Callable, enable_llm_judge: bool = False):
    """Node: Run deterministic evaluation + optional LLM Judge.

    Combination policy (explicit, hard constraints win):
    - Deterministic FAIL  -> final FAIL, regardless of LLM Judge.
    - Deterministic PASS + Judge PASS      -> PASS.
    - Deterministic PASS + Judge FAIL/ERROR -> REVIEW (qualitative disagreement).
    - Judge unavailable / exception        -> deterministic result stands,
      error recorded in evaluation["llm_judge_error"].
    """
    def node(state: HarnessGraphState) -> HarnessGraphState:
        agent_state = state["agent_state"]
        logger.info("Running evaluation")

        try:
            evaluation = evaluator_fn(agent_state.query, agent_state)
            evaluation["evaluator"] = "deterministic"
            det_status = evaluation.get("status")

            if enable_llm_judge:
                try:
                    registry = get_registry()
                    if "llm_judge" in registry.names():
                        llm_result = registry.get("llm_judge").evaluate(
                            query=agent_state.query, state=agent_state, expected=None,
                        )
                        evaluation["llm_judge_score"] = llm_result.score
                        evaluation["llm_judge_feedback"] = llm_result.feedback
                        evaluation["llm_judge_metadata"] = llm_result.metadata or {}
                        judge_status = getattr(llm_result.status, "value", str(llm_result.status))

                        if det_status == "pass" and judge_status == "pass":
                            evaluation["status"] = "pass"
                        elif det_status == "pass" and judge_status != "pass":
                            # Qualitative disagreement -> review, not silent pass/fail.
                            evaluation["status"] = "review"
                        # det_status == "fail" stays "fail": hard constraints win.
                    else:
                        evaluation["llm_judge_error"] = "llm_judge evaluator not registered"
                except Exception as e:
                    logger.warning("LLM Judge evaluation failed: %s", e)
                    evaluation["llm_judge_error"] = str(e)

            agent_state.set_evaluation(evaluation)
        except Exception as e:
            logger.exception("Evaluation failed")
            evaluation = {
                "status": "fail",
                "error_type": "evaluation_failure",
                "feedback": [f"Evaluation failed: {e}"],
                "retry": True,
                "evaluator": "deterministic",
            }
            agent_state.set_evaluation(evaluation)

        new_state = copy.deepcopy(state)
        new_state["agent_state"] = agent_state
        new_state["evaluation_result"] = evaluation
        new_state["current_node"] = "evaluation"
        new_state["execution_path"] = state.get("execution_path", []) + ["evaluation"]
        return new_state
    return node


def _create_classification_node(error_classifier: ErrorClassifier):
    """Node: Classify errors from evaluation and tool results."""
    def node(state: HarnessGraphState) -> HarnessGraphState:
        agent_state = state["agent_state"]
        evaluation = state.get("evaluation_result")

        context = _build_error_context(agent_state, evaluation)
        errors = error_classifier.classify(context)

        logger.warning(
            "Classified %d errors: %s",
            len(errors),
            [e.error_type.value for e in errors],
        )

        new_state = copy.deepcopy(state)
        new_state["agent_state"] = agent_state
        new_state["errors"] = errors
        new_state["current_node"] = "error_classification"
        new_state["execution_path"] = state.get("execution_path", []) + ["error_classification"]
        return new_state
    return node


def _create_feedback_node():
    """Node: Build structured feedback for the next attempt."""
    def node(state: HarnessGraphState) -> HarnessGraphState:
        agent_state = state["agent_state"]
        evaluation = state.get("evaluation_result")
        errors = state.get("errors", [])

        feedback_list = []
        if evaluation and evaluation.get("status") != "pass":
            feedback_list.extend(FeedbackBuilder.from_evaluation(evaluation, agent_state))
        for error in errors:
            feedback_list.append(FeedbackBuilder.from_classified_error(error))

        for fb in feedback_list:
            agent_state.add_feedback(fb.to_dict())

        logger.info("Added %d feedback items", len(feedback_list))

        new_state = copy.deepcopy(state)
        new_state["agent_state"] = agent_state
        new_state["current_node"] = "feedback_builder"
        new_state["execution_path"] = state.get("execution_path", []) + ["feedback_builder"]
        return new_state
    return node


def _create_retry_decision_node(retry_policy: RetryPolicy):
    """Node: Decide retry/stop/fallback.

    Semantics: max_retries = retries AFTER the initial attempt.
    The harness enforces the limit independently of the policy:
    if the policy says RETRY but attempt >= max_retries, we FALLBACK.
    Safety blocks (status "blocked") are never retried.
    The single source of truth for max_retries is agent_state.max_retries
    (set from the Runner's effective max_retries at initialization).
    """
    def node(state: HarnessGraphState) -> HarnessGraphState:
        agent_state = state["agent_state"]
        errors = state.get("errors", [])

        # Terminal / safety-block guard: never overwrite, never retry.
        if _is_terminal(agent_state):
            if agent_state.status in SAFETY_BLOCK_STATUSES:
                logger.warning("Safety block is terminal - no retry")
            return _update_state_with_decision(state, RetryDecision.STOP)

        evaluation = state.get("evaluation_result")
        if evaluation and evaluation.get("status") == "pass":
            # Don't unconditionally overwrite execution status: if the Agent
            # has set a semantic terminal status (success / no_data /
            # out_of_scope / refused / blocked / failed / partial_success /
            # tool_error), preserve it. Only set "passed" when no explicit
            # terminal status exists.
            current = agent_state.status
            if current not in TERMINAL_STATUSES:
                agent_state.set_status("passed")
            logger.info("Evaluation passed - stopping")
            return _update_state_with_decision(state, RetryDecision.STOP)

        # NO_DATA: evaluation UNKNOWN/insufficient with no successful tool data
        # -> terminal, never retry (reasonable search completed, no matching data).
        if evaluation and evaluation.get("status") in ("unknown", "insufficient_evidence"):
            has_successful_data = _has_successful_tool_data(agent_state.tool_results)
            if not has_successful_data:
                agent_state.set_status("no_data")
                logger.info("NO_DATA: reasonable search completed, no matching data - terminal")
                return _update_state_with_decision(state, RetryDecision.STOP)

        decision = retry_policy.decide(agent_state, errors)

        if decision == RetryDecision.RETRY:
            # Use agent_state.max_retries as the single source of truth.
            if agent_state.attempt >= agent_state.max_retries:
                # Policy wants a retry but the limit is reached -> fallback.
                decision = RetryDecision.FALLBACK
                logger.warning("Max retries reached - fallback")
                agent_state.add_feedback(
                    FeedbackBuilder.from_retry_exhaustion(agent_state.max_retries).to_dict()
                )
            else:
                # Increment exactly once per scheduled retry.
                agent_state.increment_attempt()
                agent_state.set_status("running")
                logger.info("Retrying... (attempt %d)", agent_state.attempt + 1)

        elif decision == RetryDecision.FALLBACK:
            logger.warning("Fallback triggered")
            agent_state.add_feedback(
                FeedbackBuilder.from_retry_exhaustion(agent_state.max_retries).to_dict()
            )

        else:  # STOP
            if agent_state.status not in TERMINAL_STATUSES:
                agent_state.set_status("failed")
            logger.warning("Stop decision")

        return _update_state_with_decision(state, decision)
    return node


def _has_successful_tool_data(tool_results: list) -> bool:
    """Check if any tool result contains successful data.

    Abstracts over different tool result schemas: a result counts as
    successful data when success=True and any of results/data/content
    contains a non-empty list or non-empty dict.
    """
    for result_entry in tool_results:
        result = result_entry.get("result") if isinstance(result_entry, dict) else None
        if not isinstance(result, dict) or not result.get("success", False):
            continue
        # Accept any of these shapes as evidence of data:
        for key in ("results", "data", "content", "items", "records"):
            val = result.get(key)
            if isinstance(val, list) and len(val) > 0:
                return True
            if isinstance(val, dict) and len(val) > 0:
                return True
        # Scalar truthy payload also counts as data.
        for key in ("answer", "text", "message", "output"):
            val = result.get(key)
            if isinstance(val, str) and val.strip():
                return True
    return False


def _create_human_review_node(review_required_fn: Optional[Callable[[AgentState, dict], bool]]):
    """Node: Real human-in-the-loop review using langgraph interrupt().

    Reached only when enable_human_review=True and the run stopped
    (e.g. evaluation "review" or policy STOP). Pauses execution; resumes
    with Command(resume=<review result>). Never auto-approves.

    Review result values: "approve" | "reject" | anything else -> unresolved.

    Human review is required when EITHER evaluation status is "review"
    OR review_required_fn returns True (OR condition). review_required_fn
    cannot override/disable a review that the evaluation already mandated.
    """
    def node(state: HarnessGraphState) -> HarnessGraphState:
        agent_state = state["agent_state"]
        evaluation = state.get("evaluation_result") or {}

        needs_review = evaluation.get("status") == "review"
        if review_required_fn is not None:
            try:
                needs_review = needs_review or bool(review_required_fn(agent_state, evaluation))
            except Exception:
                logger.exception("review_required_fn failed; defaulting to needs_review")

        new_state = copy.deepcopy(state)
        new_state["current_node"] = "human_review"
        new_state["execution_path"] = state.get("execution_path", []) + ["human_review"]

        if not needs_review:
            new_state["human_review_decision"] = {"action": "skip"}
            if agent_state.status not in TERMINAL_STATUSES:
                agent_state.set_status("passed" if evaluation.get("status") == "pass" else "failed")
            new_state["agent_state"] = agent_state
            return new_state

        # Pause here. On resume, `interrupt()` returns the reviewer's answer.
        review_result = interrupt({"query": agent_state.query, "status": agent_state.status})
        action = (review_result or {}).get("action") if isinstance(review_result, dict) else review_result

        if action == "approve":
            # Do not auto-pass: output safety gate runs after this node via
            # safety_output_recheck before finalize.
            agent_state.set_status("passed")
            decision = {"action": "approved", "reviewer": review_result}
        elif action == "reject":
            agent_state.set_status("review_rejected")
            decision = {"action": "rejected", "reviewer": review_result}
        else:
            # Unresolved: complete without approving; NOT treated as pass.
            agent_state.set_status("failed")
            decision = {"action": "unresolved", "reviewer": review_result}

        new_state["agent_state"] = agent_state
        new_state["human_review_decision"] = decision
        return new_state
    return node


def _create_fallback_node(fallback_fn: Optional[Callable[[AgentState], AgentState]],
                          safety_pipeline=None):
    """Node: explicit fallback path.

    Option B when fallback_fn is supplied: run the alternative strategy.
    Option A otherwise: produce a controlled degraded result.
    Fallback output ALWAYS goes through the output safety gate before
    finalize, so unsafe fallback output is never returned as an answer.
    Fallback is NEVER marked as success. No retry loop: fallback always
    routes to safety_output_recheck then finalize.
    """
    def node(state: HarnessGraphState) -> HarnessGraphState:
        agent_state = state["agent_state"]
        original_reason = {
            "status_before_fallback": agent_state.status,
            "evaluation": state.get("evaluation_result"),
            "errors": [getattr(e, "error_type", None) for e in state.get("errors", [])],
        }

        if fallback_fn is not None:
            try:
                agent_state = fallback_fn(agent_state)
            except Exception as e:
                logger.exception("Fallback execution failed")
                agent_state.set_error({"type": "fallback_failed", "message": str(e)})
                agent_state.set_status("failed")

        agent_state.metadata = agent_state.metadata or {}
        agent_state.metadata["fallback_reason"] = original_reason
        agent_state.set_status("fallback")  # distinct from passed/failed
        logger.warning("Fallback executed (reason preserved)")

        new_state = copy.deepcopy(state)
        new_state["agent_state"] = agent_state
        new_state["current_node"] = "fallback"
        new_state["execution_path"] = state.get("execution_path", []) + ["fallback"]
        return new_state
    return node


def _create_safety_output_recheck_node(safety_pipeline):
    """Node: Re-check output safety after fallback or human-review approval.

    Runs the output safety check on the current latest assistant message.
    - block  -> status set to "blocked", unsafe content suppressed, route to finalize.
    - error  -> status set to "blocked" (fail-closed), route to finalize.
    - allow  -> current status preserved, route to finalize.

    This is the final safety gate: nothing reaches finalize as an accepted
    answer without passing this check.
    """
    def node(state: HarnessGraphState) -> HarnessGraphState:
        agent_state = state["agent_state"]
        decision = {"action": "allow", "violations": [], "error": None, "error_type": None}

        # Safety disabled: no check needed, pass through.
        if safety_pipeline is None:
            new_state = copy.deepcopy(state)
            new_state["agent_state"] = agent_state
            new_state["output_safety_decision"] = decision
            new_state["current_node"] = "safety_output_recheck"
            new_state["execution_path"] = state.get("execution_path", []) + ["safety_output_recheck"]
            return new_state

        try:
            latest_output = _latest_message(agent_state, "assistant")
            if latest_output is not None:
                safety_result = safety_pipeline.check_output(latest_output)
                decision["action"] = _action_str(getattr(safety_result, "action", "allow"))
                decision["violations"] = _extract_violations(safety_result)

                if decision["violations"]:
                    decision["error_type"] = "safety_violation"
                    existing = getattr(agent_state, "safety_violations", None) or []
                    agent_state.safety_violations = existing + decision["violations"]

                if decision["action"] == "block":
                    agent_state.metadata = agent_state.metadata or {}
                    agent_state.metadata["suppressed_output"] = latest_output
                    safe_refusal = (
                        "I can't provide that response because it violates "
                        "content safety policy."
                    )
                    assistant_msgs = [m for m in agent_state.messages if m.get("role") == "assistant"]
                    if assistant_msgs:
                        agent_state.messages[agent_state.messages.index(assistant_msgs[-1])]["content"] = safe_refusal
                    else:
                        agent_state.add_message("assistant", safe_refusal)
                    agent_state.set_status("blocked")
                    agent_state.add_feedback({
                        "type": "safety_block",
                        "message": "Output blocked by safety policy (final gate)",
                        "error_type": "safety_violation",
                    })

        except Exception as e:
            logger.exception("Final output safety check failed (fail-closed)")
            decision = {"action": "error", "violations": [], "error": type(e).__name__, "error_type": "safety_check_error"}
            agent_state.set_status("blocked")
            agent_state.add_feedback({
                "type": "safety_check_failed",
                "message": "Final output safety check could not complete; output not accepted",
                "error_type": "safety_check_error",
            })

        new_state = copy.deepcopy(state)
        new_state["agent_state"] = agent_state
        new_state["output_safety_decision"] = decision
        new_state["current_node"] = "safety_output_recheck"
        new_state["execution_path"] = state.get("execution_path", []) + ["safety_output_recheck"]
        return new_state
    return node


def _create_finalize_node():
    """Node: Finalize execution. Terminal statuses are never overwritten."""
    def node(state: HarnessGraphState) -> HarnessGraphState:
        agent_state = state["agent_state"]
        logger.info("Harness finalized with status: %s", agent_state.status)

        # 若未經過評估節點（如安全阻斷直接終端），補記錄最小評估結果，
        # 確保 evaluations 表與圖流程節點一一對應。
        # 安全攔截（blocked）預設視為正確攔截，評估記為 passed；
        # 執行失敗（failed）預設記為 failed。
        if agent_state.evaluation is None and agent_state.status in ("blocked", "failed"):
            agent_state.set_evaluation({
                "status": "pass" if agent_state.status == "blocked" else "fail",
                "score": 1.0 if agent_state.status == "blocked" else 0.0,
                "error_type": "safety_block" if agent_state.status == "blocked" else "execution_failed",
                "feedback": [f"Run terminated with status={agent_state.status} without evaluation"],
                "retry": False,
                "evaluator": "finalize",
                "metadata": {"harness_status": agent_state.status},
            })

        new_state = copy.deepcopy(state)
        new_state["agent_state"] = agent_state
        new_state["current_node"] = "finalize"
        new_state["execution_path"] = state.get("execution_path", []) + ["finalize"]
        return new_state
    return node


# ---------------------------------------------------------------------------
# Routers
# ---------------------------------------------------------------------------

def _route_after_input_safety(state: HarnessGraphState) -> Literal["allow", "block", "error"]:
    """Conditional edge after the input safety check.

    ``allow`` proceeds to the agent. ``block`` (detected violation) and
    ``error`` (checker failure) are fail-closed and terminate without
    invoking the agent. ``warn`` / ``sanitize`` / ``redact`` / ``review``
    all proceed: the input safety node already persists the original query,
    any sanitized text, and violations to state, so downstream can consume
    the sanitized input while the violation is audited.
    """
    decision = state.get("input_safety_decision") or {"action": "error"}
    action = decision.get("action")
    if action in ("block", "error"):
        return action
    return "allow"


def _route_after_output_safety(state: HarnessGraphState) -> Literal["allow", "block", "error"]:
    """Conditional edge after the output safety check.

    ``allow`` proceeds to evaluation. ``block`` suppresses the unsafe output
    and terminates; ``error`` (checker failure) is fail-closed. ``warn``
    proceeds with the output as-is.
    """
    decision = state.get("output_safety_decision") or {"action": "error"}
    action = decision.get("action")
    if action in ("block", "error"):
        return action
    return "allow"


def _route_retry_decision(state: HarnessGraphState) -> Literal["retry", "stop", "fallback"]:
    """Conditional edge: route based on retry decision."""
    decision = state.get("retry_decision", RetryDecision.STOP)
    return decision.value


def _route_after_human_review(state: HarnessGraphState) -> Literal["approved", "rejected", "unresolved", "skip"]:
    action = (state.get("human_review_decision") or {}).get("action")
    return action if action in ("approved", "rejected", "unresolved", "skip") else "unresolved"


def _update_state_with_decision(state: HarnessGraphState, decision: RetryDecision) -> HarnessGraphState:
    new_state = copy.deepcopy(state)
    new_state["retry_decision"] = decision
    new_state["current_node"] = "retry_decision"
    new_state["execution_path"] = state.get("execution_path", []) + ["retry_decision"]
    return new_state


def _build_error_context(agent_state: AgentState, evaluation: Optional[dict]) -> ErrorContext:
    """Build error context from agent state."""
    tool_result = None
    tool_name = None
    if agent_state.tool_results:
        tool_result = agent_state.tool_results[-1].get("result", {})
        tool_name = agent_state.tool_results[-1].get("name")

    return ErrorContext(
        state=agent_state,
        tool_name=tool_name,
        tool_result=tool_result,
        evaluation_result=evaluation,
        attempt=agent_state.attempt,
        max_retries=agent_state.max_retries,
        exception=None,
    )


# ---------------------------------------------------------------------------
# Runner
# ---------------------------------------------------------------------------

class HarnessGraphRunner:
    """Runner for the LangGraph harness with checkpointing.

    Thread semantics:
    - By default each run() call gets a FRESH thread_id, so independent runs
      never share checkpoint history. (Previous behavior — one thread per
      runner — mixed unrelated requests; migration: pass thread_id=... and
      reuse_thread=True to keep the old semantics.)
    - Pass reuse_thread=True to intentionally continue a conversation on
      the runner's thread.
    - resume() reuses the original thread to continue an interrupted
      (human-review) workflow.
    """

    def __init__(
        self,
        agent_fn: Callable[[AgentState], AgentState],
        evaluator_fn: Optional[Callable] = None,
        max_retries: int = 1,
        thread_id: Optional[str] = None,
        enable_safety: bool = True,
        enable_llm_judge: bool = False,
        enable_safety_llm_judge: bool = False,
        error_classifier: Optional[ErrorClassifier] = None,
        retry_policy: Optional[RetryPolicy] = None,
        enable_human_review: bool = False,
        fallback_fn: Optional[Callable[[AgentState], AgentState]] = None,
        review_required_fn: Optional[Callable[[AgentState, dict], bool]] = None,
        reuse_thread: bool = False,
    ):
        if max_retries < 0:
            raise ValueError(f"max_retries must be >= 0, got {max_retries}")
        self.error_classifier = error_classifier
        self.retry_policy = retry_policy
        self.max_retries = max_retries
        self.enable_human_review = enable_human_review
        self.reuse_thread = reuse_thread
        self.thread_id = thread_id or str(uuid.uuid4())
        self._fallback_fn = fallback_fn
        self._review_required_fn = review_required_fn
        self.graph = create_harness_graph(
            agent_fn=agent_fn,
            evaluator_fn=evaluator_fn,
            error_classifier=error_classifier,
            retry_policy=retry_policy,
            max_retries=max_retries,
            enable_safety=enable_safety,
            enable_llm_judge=enable_llm_judge,
            enable_safety_llm_judge=enable_safety_llm_judge,
            enable_human_review=enable_human_review,
            fallback_fn=fallback_fn,
            review_required_fn=review_required_fn,
        )
        # Set when a run pauses for human review; caller resumes via resume().
        self.pending_review_thread_id: Optional[str] = None
        # Tracks the thread_id used in the most recent run() / run_streaming()
        # call so get_state_history() can query the correct checkpoint history.
        self._last_thread_id: Optional[str] = None

    # -- run ---------------------------------------------------------------

    def run(
        self,
        query: str,
        config: Optional[dict] = None,
        max_retries: Optional[int] = None,
        thread_id: Optional[str] = None,
    ) -> AgentState:
        """Execute the harness graph with a query.

        A fresh thread_id is generated per call unless thread_id/reuse_thread
        semantics indicate intentional reuse.
        """
        from src.state import initialize_state

        if max_retries is not None and max_retries < 0:
            raise ValueError("max_retries override must be >= 0")

        effective = self.max_retries if max_retries is None else max_retries
        initial_state = initialize_state(query, max_retries=effective)
        initial_state.add_message("user", query)

        effective_thread = thread_id or (self.thread_id if self.reuse_thread else str(uuid.uuid4()))
        self._last_thread_id = effective_thread
        graph_config = _merge_config(
            {"configurable": {"thread_id": effective_thread}}, config
        )

        try:
            result = self.graph.invoke(self._initial_input(query, initial_state), config=graph_config)
        except RuntimeError as e:
            if "cannot schedule new futures after shutdown" in str(e):
                raise RuntimeError(
                    "LangGraph 執行緒池已關閉（通常由 Streamlit 重新執行腳本導致）。"
                    "請重新整理頁面後再試一次。"
                ) from e
            raise

        if self._is_awaiting_review(effective_thread):
            self.pending_review_thread_id = effective_thread
        return result["agent_state"]

    def run_streaming(
        self,
        query: str,
        max_retries: Optional[int] = None,
        config: Optional[dict] = None,
        thread_id: Optional[str] = None,
    ):
        """Stream execution steps for real-time monitoring.

        Yields:
            dict: full graph state snapshot after each node execution
            (stream_mode="values"), each including agent_state,
            current_node, and execution_path.
        """
        from src.state import initialize_state

        if max_retries is not None and max_retries < 0:
            raise ValueError("max_retries override must be >= 0")

        effective = self.max_retries if max_retries is None else max_retries
        initial_state = initialize_state(query, max_retries=effective)
        initial_state.add_message("user", query)

        effective_thread = thread_id or (self.thread_id if self.reuse_thread else str(uuid.uuid4()))
        self._last_thread_id = effective_thread
        graph_config = _merge_config(
            {"configurable": {"thread_id": effective_thread}}, config
        )

        for step in self.graph.stream(
            self._initial_input(query, initial_state),
            config=graph_config,
            stream_mode="values",
        ):
            if self._is_awaiting_review(effective_thread):
                self.pending_review_thread_id = effective_thread
            yield step

    def resume(self, review_result: dict, thread_id: Optional[str] = None) -> AgentState:
        """Resume a run paused for human review.

        Args:
            review_result: e.g. {"action": "approve"} or {"action": "reject"}.
            thread_id: override; defaults to the thread recorded at pause time.
        """
        effective_thread = thread_id or self.pending_review_thread_id
        if effective_thread is None:
            raise RuntimeError("No run is pending human review; nothing to resume.")

        result = self.graph.invoke(
            Command(resume=review_result),
            config={"configurable": {"thread_id": effective_thread}},
        )
        self.pending_review_thread_id = None
        return result["agent_state"]

    # -- introspection -------------------------------------------------------

    def _is_awaiting_review(self, thread_id: str) -> bool:
        """True if the graph is currently interrupted (waiting for review)."""
        try:
            snapshot = self.graph.get_state({"configurable": {"thread_id": thread_id}})
            return bool(snapshot and snapshot.next)
        except Exception:
            logger.exception("Failed to inspect graph state for review detection")
            return False

    def is_awaiting_review(self) -> bool:
        """Whether the most recent run paused awaiting human review."""
        return self.pending_review_thread_id is not None

    def _initial_input(self, query: str, initial_state: AgentState) -> dict:
        return {
            "agent_state": initial_state,
            "evaluation_result": None,
            "errors": [],
            "retry_decision": None,
            "input_safety_decision": None,
            "output_safety_decision": None,
            "human_review_decision": None,
            "current_node": "start",
            "execution_path": [],
        }

    def get_state_history(self, thread_id: Optional[str] = None) -> list[dict]:
        """Get execution history from checkpoints (stable schema).

        Args:
            thread_id: The thread to query. Defaults to the thread used in
                the most recent run() / run_streaming() call, falling back
                to the runner's configured thread_id.

        Returns list of dicts with keys: step, node, status, attempt,
        timestamp, thread_id. Malformed checkpoints are skipped with a
        warning instead of silently swallowed.
        """
        query_thread = thread_id or self._last_thread_id or self.thread_id
        history = []
        try:
            for checkpoint in self.graph.get_state_history(
                {"configurable": {"thread_id": query_thread}}
            ):
                values = checkpoint.values if isinstance(checkpoint.values, dict) else {}
                metadata = checkpoint.metadata if isinstance(checkpoint.metadata, dict) else {}

                agent_state = values.get("agent_state")
                status = None
                attempt = None
                if agent_state is not None:
                    if isinstance(agent_state, dict):
                        status = agent_state.get("status")
                        attempt = agent_state.get("attempt")
                    else:
                        status = getattr(agent_state, "status", None)
                        attempt = getattr(agent_state, "attempt", None)

                history.append({
                    "step": metadata.get("step", 0),
                    "node": values.get("current_node"),
                    "status": status,
                    "attempt": attempt,
                    "timestamp": metadata.get("timestamp"),
                    "thread_id": query_thread,
                })
        except Exception as e:
            logger.exception("Failed to retrieve state history")
            history.append({
                "step": None, "node": None, "status": None,
                "attempt": None, "timestamp": None,
                "thread_id": query_thread, "error": type(e).__name__,
            })
        return history

    def visualize(self) -> str:
        """Generate Mermaid diagram of the graph (includes conditional edges)."""
        return self.graph.draw_mermaid()


def create_harness_graph_runner(
    agent_fn: Callable[[AgentState], AgentState],
    evaluator_fn: Optional[Callable] = None,
    max_retries: int = 1,
    enable_safety: bool = True,
    enable_llm_judge: bool = False,
    enable_safety_llm_judge: bool = False,
    error_classifier: Optional[ErrorClassifier] = None,
    retry_policy: Optional[RetryPolicy] = None,
    enable_human_review: bool = False,
    fallback_fn: Optional[Callable[[AgentState], AgentState]] = None,
    review_required_fn: Optional[Callable[[AgentState, dict], bool]] = None,
    thread_id: Optional[str] = None,
    reuse_thread: bool = False,
) -> HarnessGraphRunner:
    """Factory to create a harness graph runner (all options propagated)."""
    return HarnessGraphRunner(
        agent_fn=agent_fn,
        evaluator_fn=evaluator_fn,
        max_retries=max_retries,
        thread_id=thread_id,
        enable_safety=enable_safety,
        enable_llm_judge=enable_llm_judge,
        enable_safety_llm_judge=enable_safety_llm_judge,
        error_classifier=error_classifier,
        retry_policy=retry_policy,
        enable_human_review=enable_human_review,
        fallback_fn=fallback_fn,
        review_required_fn=review_required_fn,
        reuse_thread=reuse_thread,
    )


# ---------------------------------------------------------------------------
# SUGGESTED_GRAPH_STATE — add these keys to HarnessGraphState (graph_types.py)
#
# class HarnessGraphState(TypedDict, total=False):
#     agent_state: AgentState
#     evaluation_result: Optional[dict]
#     errors: list
#     retry_decision: Optional[RetryDecision]
#     input_safety_decision: Optional[dict]    # NEW
#     output_safety_decision: Optional[dict]   # NEW
#     human_review_decision: Optional[dict]    # NEW
#     current_node: str
#     execution_path: list
#
# Note: for nodes to update shared keys reliably, HarnessGraphState should use
# Annotated[..., operator.or] merge semantics (or return full replacements as
# done here) depending on how graph_types.py currently defines the schema.
# ---------------------------------------------------------------------------