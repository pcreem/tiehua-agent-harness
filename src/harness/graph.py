"""LangGraph-based Harness for Agent Execution.

Replaces manual while-loop with LangGraph state graph for:
- Better observability (graph visualization, step-by-step tracing)
- Built-in checkpointing (state persistence across retries)
- Conditional edges (evaluation -> retry/stop decisions)
- Human-in-the-loop support (safety review nodes)
- Industry-standard framework (addresses job requirement)
"""

from typing import Optional, Callable, Literal
from datetime import datetime
import logging

from langgraph.graph import StateGraph, END
from langgraph.checkpoint.memory import MemorySaver
from langgraph.types import Command

from src.state import AgentState
from src.errors.classifier import ErrorClassifier
from src.errors.models import ClassifiedError, ErrorContext
from src.errors.types import ErrorType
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


def create_harness_graph(
    agent_fn: Callable[[AgentState], AgentState],
    evaluator_fn: Optional[Callable] = None,
    error_classifier: Optional[ErrorClassifier] = None,
    retry_policy: Optional[RetryPolicy] = None,
    max_retries: int = 2,
    enable_safety: bool = True,
    enable_llm_judge: bool = False,  # Disabled by default for performance
) -> StateGraph:
    """Create the LangGraph state graph for harness execution."""

    evaluator_fn = evaluator_fn or evaluate
    error_classifier = error_classifier or ErrorClassifier(max_retries=max_retries)
    retry_policy = retry_policy or RetryPolicy(max_retries=max_retries)
    safety_pipeline = get_guardrails_pipeline() if enable_safety else None

    # Register LLM Judge evaluator if enabled and API key available
    if enable_llm_judge:
        try:
            registry = get_registry()
            if "llm_judge" not in registry.names():
                registry.register("llm_judge", create_llm_judge_evaluator())
        except Exception as e:
            logger.warning(f"LLM Judge not available: {e}")

    workflow = StateGraph(HarnessGraphState)

    # Multilingual & Intent nodes (run once at start)
    workflow.add_node("language_detection", create_language_detector_node())
    workflow.add_node("intent_classification", create_intent_classifier_node())
    
    # Safety input check
    if enable_safety:
        workflow.add_node("safety_input_check", _create_safety_input_node(safety_pipeline))

    # Core execution nodes
    workflow.add_node("agent_execution", _create_agent_node(agent_fn))
    
    # Safety output check
    if enable_safety:
        workflow.add_node("safety_output_check", _create_safety_output_node(safety_pipeline))

    workflow.add_node("evaluation", _create_evaluation_node(evaluator_fn, enable_llm_judge))
    workflow.add_node("error_classification", _create_classification_node(error_classifier))
    workflow.add_node("feedback_builder", _create_feedback_node())
    workflow.add_node("retry_decision", _create_retry_decision_node(retry_policy))
    workflow.add_node("finalize", _create_finalize_node())

    workflow.set_entry_point("language_detection")

    # Linear flow: language -> intent -> safety_input -> agent -> safety_output -> evaluation -> classification -> feedback -> retry_decision
    workflow.add_edge("language_detection", "intent_classification")
    
    if enable_safety:
        workflow.add_edge("intent_classification", "safety_input_check")
        workflow.add_edge("safety_input_check", "agent_execution")
        workflow.add_edge("agent_execution", "safety_output_check")
        workflow.add_edge("safety_output_check", "evaluation")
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
            "retry": "agent_execution",  # Retry goes back to agent execution (skip language/intent)
            "stop": "finalize",
            "fallback": "finalize",
        }
    )

    workflow.add_edge("finalize", END)

    return workflow.compile(checkpointer=MemorySaver())


def _create_agent_node(agent_fn: Callable[[AgentState], AgentState]):
    """Node: Execute agent with tool calling."""
    def node(state: HarnessGraphState) -> HarnessGraphState:
        agent_state = state["agent_state"]
        agent_state.set_status("running")
        logger.info(f"Agent execution: attempt {agent_state.attempt + 1}")

        try:
            agent_state = agent_fn(agent_state)
        except Exception as e:
            logger.exception("Agent execution failed")
            agent_state.set_error({"type": "agent_execution_failed", "message": str(e)})

        new_state = state.copy()
        new_state["agent_state"] = agent_state
        new_state["current_node"] = "agent_execution"
        new_state["execution_path"] = state.get("execution_path", []) + ["agent_execution"]
        return new_state
    return node


def _create_safety_input_node(safety_pipeline):
    """Node: Check user input for safety violations."""
    def node(state: HarnessGraphState) -> HarnessGraphState:
        agent_state = state["agent_state"]
        logger.info("Running safety input check")

        try:
            # Get the latest user message
            user_messages = [m for m in agent_state.messages if m.get("role") == "user"]
            if user_messages:
                latest_query = user_messages[-1].get("content", "")
                safety_result = safety_pipeline.check_input(latest_query)
                
                # Store safety violations in agent state
                if safety_result.violations:
                    violations_list = []
                    for v in safety_result.violations:
                        violations_list.append({
                            "type": v.violation_type.value if hasattr(v.violation_type, 'value') else v.violation_type,
                            "severity": v.severity,
                            "message": v.message,
                            "location": v.location,
                            "details": v.details,
                            "suggested_action": v.suggested_action.value if hasattr(v.suggested_action, 'value') else v.suggested_action,
                            "confidence": v.confidence,
                        })
                    # Add to existing violations
                    existing = getattr(agent_state, 'safety_violations', []) or []
                    agent_state.safety_violations = existing + violations_list
                    
                    # If blocked, set status
                    if safety_result.action.value == "block" if hasattr(safety_result.action, 'value') else safety_result.action == "block":
                        agent_state.set_status("failed")
                        agent_state.add_feedback({
                            "type": "safety_block",
                            "message": f"Input blocked by safety: {safety_result.violations[0].message}",
                        })
                        logger.warning(f"Input blocked by safety: {safety_result.violations[0].message}")
                
                # Store sanitized input if available
                if safety_result.sanitized_input:
                    agent_state.metadata = agent_state.metadata or {}
                    agent_state.metadata["sanitized_input"] = safety_result.sanitized_input
                    
        except Exception as e:
            logger.exception("Safety input check failed")

        new_state = state.copy()
        new_state["agent_state"] = agent_state
        new_state["current_node"] = "safety_input_check"
        new_state["execution_path"] = state.get("execution_path", []) + ["safety_input_check"]
        return new_state
    return node


def _create_safety_output_node(safety_pipeline):
    """Node: Check LLM output for safety violations."""
    def node(state: HarnessGraphState) -> HarnessGraphState:
        agent_state = state["agent_state"]
        logger.info("Running safety output check")

        try:
            # Get the latest assistant message
            assistant_messages = [m for m in agent_state.messages if m.get("role") == "assistant"]
            if assistant_messages:
                latest_output = assistant_messages[-1].get("content", "")
                safety_result = safety_pipeline.check_output(latest_output)
                
                # Store safety violations in agent state
                if safety_result.violations:
                    violations_list = []
                    for v in safety_result.violations:
                        violations_list.append({
                            "type": v.violation_type.value if hasattr(v.violation_type, 'value') else v.violation_type,
                            "severity": v.severity,
                            "message": v.message,
                            "location": v.location,
                            "details": v.details,
                            "suggested_action": v.suggested_action.value if hasattr(v.suggested_action, 'value') else v.suggested_action,
                            "confidence": v.confidence,
                        })
                    existing = getattr(agent_state, 'safety_violations', []) or []
                    agent_state.safety_violations = existing + violations_list
                    
                    if safety_result.action.value == "block" if hasattr(safety_result.action, 'value') else safety_result.action == "block":
                        agent_state.set_status("failed")
                        agent_state.add_feedback({
                            "type": "safety_block",
                            "message": f"Output blocked by safety: {safety_result.violations[0].message}",
                        })
                        logger.warning(f"Output blocked by safety: {safety_result.violations[0].message}")
                        
        except Exception as e:
            logger.exception("Safety output check failed")

        new_state = state.copy()
        new_state["agent_state"] = agent_state
        new_state["current_node"] = "safety_output_check"
        new_state["execution_path"] = state.get("execution_path", []) + ["safety_output_check"]
        return new_state
    return node


def _create_evaluation_node(evaluator_fn: Callable, enable_llm_judge: bool = False):
    """Node: Run deterministic evaluator + LLM Judge."""
    def node(state: HarnessGraphState) -> HarnessGraphState:
        agent_state = state["agent_state"]
        logger.info("Running evaluation")

        try:
            # Run deterministic evaluation
            evaluation = evaluator_fn(agent_state.query, agent_state)
            
            # Run LLM Judge if enabled
            if enable_llm_judge:
                from src.evaluation.registry import get_registry
                registry = get_registry()
                if "llm_judge" in registry.names():
                    try:
                        llm_judge_evaluator = registry.get("llm_judge")
                        # LLM Judge expects ExpectedBehavior, pass None for chat
                        llm_result = llm_judge_evaluator.evaluate(
                            query=agent_state.query,
                            state=agent_state,
                            expected=None,
                        )
                        # Merge results - prefer LLM Judge for score if available
                        if llm_result.metadata:
                            evaluation["evaluator"] = "llm_judge"
                            evaluation["llm_judge_score"] = llm_result.score
                            evaluation["llm_judge_feedback"] = llm_result.feedback
                            if llm_result.status.value == "pass":
                                evaluation["status"] = "pass"
                            elif evaluation.get("status") == "pass" and llm_result.status.value != "pass":
                                # Deterministic passed but LLM Judge failed - could flag for review
                                evaluation["status"] = "review"
                            evaluation["llm_judge_metadata"] = llm_result.metadata
                    except Exception as e:
                        logger.warning(f"LLM Judge evaluation failed: {e}")
                        evaluation["llm_judge_error"] = str(e)
                else:
                    evaluation["evaluator"] = "deterministic"
            else:
                evaluation["evaluator"] = "deterministic"
            
            agent_state.set_evaluation(evaluation)
        except Exception as e:
            logger.exception("Evaluation failed")
            evaluation = {
                "status": "fail",
                "error_type": "evaluation_failure",
                "feedback": [f"Evaluation failed: {str(e)}"],
                "retry": True,
                "evaluator": "deterministic",
            }
            agent_state.set_evaluation(evaluation)

        new_state = state.copy()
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
        evaluation = state["evaluation_result"]

        context = _build_error_context(agent_state, evaluation)
        errors = error_classifier.classify(context)

        logger.warning(f"Classified {len(errors)} errors: {[e.error_type.value for e in errors]}")

        new_state = state.copy()
        new_state["agent_state"] = agent_state
        new_state["errors"] = errors
        new_state["current_node"] = "error_classification"
        new_state["execution_path"] = state.get("execution_path", []) + ["error_classification"]
        return new_state
    return node


def _create_feedback_node():
    """Node: Build structured feedback for retry."""
    def node(state: HarnessGraphState) -> HarnessGraphState:
        agent_state = state["agent_state"]
        evaluation = state["evaluation_result"]
        errors = state["errors"]

        feedback_list = []

        if evaluation and evaluation.get("status") != "pass":
            feedback_list.extend(FeedbackBuilder.from_evaluation(evaluation, agent_state))

        for error in errors:
            feedback_list.append(FeedbackBuilder.from_classified_error(error))

        for fb in feedback_list:
            agent_state.add_feedback(fb.to_dict())

        logger.info(f"Added {len(feedback_list)} feedback items")

        new_state = state.copy()
        new_state["agent_state"] = agent_state
        new_state["current_node"] = "feedback_builder"
        new_state["execution_path"] = state.get("execution_path", []) + ["feedback_builder"]
        return new_state
    return node


def _create_retry_decision_node(retry_policy: RetryPolicy):
    """Node: Decide retry/stop/fallback based on errors and policy."""
    def node(state: HarnessGraphState) -> HarnessGraphState:
        agent_state = state["agent_state"]
        errors = state["errors"]

        if evaluation := state.get("evaluation_result"):
            if evaluation.get("status") == "pass":
                agent_state.set_status("passed")
                decision = RetryDecision.STOP
                logger.info("Evaluation passed - stopping")
                return _update_state_with_decision(state, decision)

        decision = retry_policy.decide(agent_state, errors)

        if decision == RetryDecision.RETRY:
            if agent_state.attempt >= agent_state.max_retries:
                decision = RetryDecision.FALLBACK
                logger.warning("Max retries reached - fallback")
                agent_state.add_feedback(
                    FeedbackBuilder.from_retry_exhaustion(agent_state.max_retries).to_dict()
                )
            else:
                logger.info(f"Retrying... (attempt {agent_state.attempt + 1})")
                agent_state.increment_attempt()
                agent_state.set_status("running")

        elif decision == RetryDecision.FALLBACK:
            logger.warning("Fallback triggered")
            agent_state.set_status("fallback")
            agent_state.add_feedback(
                FeedbackBuilder.from_retry_exhaustion(agent_state.max_retries).to_dict()
            )

        else:
            logger.warning("Stop decision")
            agent_state.set_status("failed")

        return _update_state_with_decision(state, decision)
    return node


def _create_finalize_node():
    """Node: Finalize execution."""
    def node(state: HarnessGraphState) -> HarnessGraphState:
        agent_state = state["agent_state"]
        logger.info(f"Harness finalized with status: {agent_state.status}")
        new_state = state.copy()
        new_state["agent_state"] = agent_state
        new_state["current_node"] = "finalize"
        new_state["execution_path"] = state.get("execution_path", []) + ["finalize"]
        return new_state
    return node


def _route_retry_decision(state: HarnessGraphState) -> Literal["retry", "stop", "fallback"]:
    """Conditional edge: route based on retry decision."""
    decision = state.get("retry_decision", RetryDecision.STOP)
    return decision.value


def _update_state_with_decision(state: HarnessGraphState, decision: RetryDecision) -> HarnessGraphState:
    new_state = state.copy()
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


class HarnessGraphRunner:
    """Runner for LangGraph-based harness with checkpointing."""

    def __init__(
        self,
        agent_fn: Callable[[AgentState], AgentState],
        evaluator_fn: Optional[Callable] = None,
        max_retries: int = 2,
        thread_id: Optional[str] = None,
        enable_safety: bool = True,
        enable_llm_judge: bool = False,  # Disabled by default for performance
    ):
        self.graph = create_harness_graph(
            agent_fn=agent_fn,
            evaluator_fn=evaluator_fn,
            max_retries=max_retries,
            enable_safety=enable_safety,
            enable_llm_judge=enable_llm_judge,
        )
        self.thread_id = thread_id or f"run_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
        self.max_retries = max_retries

    def run(self, query: str, config: Optional[dict] = None, max_retries: Optional[int] = None) -> AgentState:
        """Execute the harness graph with a query."""
        from src.state import initialize_state

        effective_max_retries = max_retries if max_retries is not None else self.max_retries
        initial_state = initialize_state(query, max_retries=effective_max_retries)
        initial_state.add_message("user", query)

        graph_config = {"configurable": {"thread_id": self.thread_id}}
        if config:
            graph_config.update(config)

        result = self.graph.invoke(
            {
                "agent_state": initial_state,
                "evaluation_result": None,
                "errors": [],
                "retry_decision": None,
                "current_node": "start",
                "execution_path": [],
            },
            config=graph_config,
        )

        return result["agent_state"]

    def run_streaming(self, query: str, max_retries: Optional[int] = None):
        """Stream execution steps for real-time monitoring.

        Args:
            query: The user query to execute.
            max_retries: Override for the max retries (defaults to instance setting).

        Yields:
            dict: State snapshot after each node execution.
        """
        from src.state import initialize_state

        effective_max_retries = max_retries if max_retries is not None else self.max_retries
        initial_state = initialize_state(query, max_retries=effective_max_retries)
        initial_state.add_message("user", query)
        graph_config = {"configurable": {"thread_id": self.thread_id}}

        for step in self.graph.stream(
            {
                "agent_state": initial_state,
                "evaluation_result": None,
                "errors": [],
                "retry_decision": None,
                "current_node": "start",
                "execution_path": [],
            },
            config=graph_config,
            stream_mode="values",
        ):
            yield step

    def get_state_history(self) -> list[dict]:
        """Get execution history from checkpoints."""
        history = []
        try:
            for checkpoint in self.graph.get_state_history(
                {"configurable": {"thread_id": self.thread_id}}
            ):
                history.append({
                    "step": checkpoint.metadata.get("step", 0),
                    "node": checkpoint.values.get("current_node"),
                    "status": checkpoint.values.get("agent_state", {}).get("status"),
                    "attempt": checkpoint.values.get("agent_state", {}).get("attempt"),
                    "timestamp": checkpoint.metadata.get("timestamp"),
                })
        except Exception:
            pass
        return history

    def visualize(self) -> str:
        """Generate Mermaid diagram of the graph."""
        return self.graph.draw_mermaid()


def create_harness_graph_runner(
    agent_fn: Callable[[AgentState], AgentState],
    evaluator_fn: Optional[Callable] = None,
    max_retries: int = 2,
    enable_safety: bool = True,
    enable_llm_judge: bool = False,
) -> HarnessGraphRunner:
    """Factory function to create harness graph runner."""
    return HarnessGraphRunner(
        agent_fn=agent_fn,
        evaluator_fn=evaluator_fn,
        max_retries=max_retries,
        enable_safety=enable_safety,
        enable_llm_judge=enable_llm_judge,
    )