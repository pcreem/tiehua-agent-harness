"""
Tiehua Tourism Agent - Chat Interface with Statistics Dashboard.

A Streamlit chat interface that:
- Lets users chat with the tourism agent
- Shows conversation history
- Displays live statistics (tool usage, eval scores, safety, etc.)
- Supports multilingual (zh-TW, en, ja)
- Saves evaluation reports to evaluation/reports/ for dashboard viewing
"""

import streamlit as st
import plotly.express as px
import json
import time
import uuid
from pathlib import Path
from typing import Dict, List, Any
import sys
from datetime import datetime

# Add project root to path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.harness.runner import HarnessRunner
from src.state import initialize_state
from src.utils.evaluation_helpers import (
    is_valid_score,
    is_valid_retry,
    normalize_status,
    safe_text,
    safe_list,
    safe_get_tool_calls,
    safe_get_tool_results,
    calculate_summary,
    apply_filters,
    load_evaluation_data
)
from dotenv import load_dotenv

# === Evaluation Report Saving ===

REPORTS_DIR = Path(__file__).resolve().parent.parent / "evaluation" / "reports"
REPORTS_DIR.mkdir(parents=True, exist_ok=True)


def save_evaluation_report(result, query: str, language: str, conversation_id: str) -> Path:
    """Save evaluation report to JSON file for dashboard viewing.
    
    Args:
        result: HarnessResult from runner.run()
        query: User query string
        language: Response language
        conversation_id: Conversation ID for tracking
        
    Returns:
        Path to saved report file
    """
    # Extract tool calls
    tool_calls = safe_get_tool_calls(getattr(result.state, 'tool_calls', []))
    tool_names = [tc["name"] for tc in tool_calls]
    
    # Extract tool results
    tool_results = safe_get_tool_results(getattr(result.state, 'tool_results', []))
    
    # Determine category from intent
    intent = getattr(result.state, 'user_intent', 'unknown')
    category_map = {
        'weather': 'weather',
        'attractions': 'attractions', 
        'accommodation': 'accommodation',
        'transportation': 'transportation',
        'food': 'food',
        'general': 'general',
        'unknown': 'general'
    }
    category = category_map.get(intent, 'general')
    
    # Get score from evaluation if available
    score = None
    evaluator = "deterministic"
    if hasattr(result, 'evaluation') and result.evaluation:
        if hasattr(result.evaluation, 'score'):
            score = result.evaluation.score
        elif isinstance(result.evaluation, dict):
            score = result.evaluation.get('score')
        evaluator = getattr(result.evaluation, 'evaluator', 'deterministic') if hasattr(result.evaluation, 'evaluator') else result.evaluation.get('evaluator', 'deterministic') if isinstance(result.evaluation, dict) else 'deterministic'
    
    # If no evaluation score, try to infer from status
    if score is None:
        status = getattr(result, 'status', 'unknown')
        if status == 'passed':
            score = 1.0
        elif status == 'fallback':
            score = 0.5
        else:
            score = 0.0
    
    # Get safety violations if available
    safety_violations = []
    if hasattr(result.state, 'safety_violations') and result.state.safety_violations:
        safety_violations = result.state.safety_violations
    
    # Build report matching app.py expected format
    report = {
        "id": getattr(result.state, 'run_id', str(uuid.uuid4())),
        "query": query,
        "status": getattr(result, 'status', 'unknown'),
        "score": score,
        "retry_count": getattr(result, 'retry_count', 0),
        "tool_calls": tool_calls,
        "tool_results": tool_results,
        "safety_violations": safety_violations,
        "evaluator": evaluator,
        "category": category,
        "language": language,
        "conversation_id": conversation_id,
        "final_answer": getattr(result, 'final_answer', ''),
        "duration_ms": getattr(result, 'duration_ms', 0),
        "timestamp": datetime.now().isoformat(),
    }
    
    # Generate filename with timestamp
    timestamp = datetime.now().strftime('%Y%m%d_%H%M%S_%f')
    filename = f"chat_report_{timestamp}.json"
    filepath = REPORTS_DIR / filename
    
    # Save to file
    with open(filepath, 'w', encoding='utf-8') as f:
        json.dump(report, f, ensure_ascii=False, indent=2, default=str)
    
    return filepath


# Custom runner that supports language parameter
class LanguageAwareRunner(HarnessRunner):
    """Extended runner that accepts language parameter and supports multi-turn conversation."""
    
    def __init__(self, *args, language: str = "zh-TW", enable_safety: bool = True, **kwargs):
        # Extract use_langgraph from kwargs before passing to super
        self.use_langgraph = kwargs.pop("use_langgraph", False)
        super().__init__(*args, **kwargs)
        self.language = language
        self.enable_safety = enable_safety
    
    def _run_with_loop(self, agent, state):
        """Fallback to LangGraph execution."""
        return self._run_with_graph(agent, state)

    def run(self, query: str, conversation_id: str = None, history: list = None) -> "HarnessResult":
        """Run the harness with a user query, language, and conversation history.
        
        Args:
            query: User query string
            conversation_id: Optional conversation ID for multi-turn context (used as thread_id)
            history: Optional list of previous messages for context
        """
        from src.harness.result import HarnessResult
        from src.observability import (
            get_metrics,
            harness_logger,
        )
        from src.observability.tracing import trace_agent_run
        
        start_time = time.time()
        metrics = get_metrics()
        
        # Use conversation_id as thread_id for checkpointing across turns
        thread_id = conversation_id or ""
        
        with trace_agent_run(query, thread_id) as span:
            try:
                # Create agent
                agent = self.agent_factory()
                
                # Initialize state with language and history
                state = initialize_state(query, max_retries=self.max_retries)
                state.language = self.language
                
                # Add conversation history to state messages if provided
                if history:
                    # Filter out metadata messages and keep only user/assistant/tool messages
                    for msg in history:
                        if msg.get("role") in ("user", "assistant", "tool"):
                            # Reconstruct message in state format
                            state.add_message(
                                msg["role"],
                                msg.get("content", ""),
                                tool_calls=msg.get("tool_calls"),
                                tool_call_id=msg.get("tool_call_id") if msg.get("role") == "tool" else None
                            )
                
                if conversation_id:
                    # Ensure metadata is a dict
                    if state.metadata is None:
                        state.metadata = {}
                    state.metadata["conversation_id"] = conversation_id
                
                if self.use_langgraph:
                    # Override thread_id with conversation_id for checkpoint persistence
                    final_state = self._run_with_langgraph_with_thread(agent, state, thread_id)
                else:
                    final_state = self._run_with_loop(agent, state)
                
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
                
                # Monitoring failures should not mask original exception
                try:
                    metrics.record_error(type(e).__name__, "harness")
                    metrics.record_agent_run("failed", duration)
                    harness_logger.error("harness_failed", query=query[:100], error=str(e), duration=duration)
                except Exception:
                    pass
                
                raise
    
    def _run_with_langgraph_with_thread(self, agent, state, thread_id: str):
        """Execute using LangGraph-based harness with custom thread_id."""
        from src.harness.graph import HarnessGraphRunner
        
        graph_runner = HarnessGraphRunner(
            agent_fn=lambda s: agent.run_with_state(s),
            evaluator_fn=self.evaluator_fn,
            max_retries=self.max_retries,
            thread_id=thread_id,  # Use conversation_id as thread_id for checkpoint persistence
            enable_safety=self.enable_safety,
            enable_llm_judge=False,  # Disabled by default for performance
        )
        return graph_runner.run(state.query, max_retries=self.max_retries)


load_dotenv()

# Page config
st.set_page_config(
    page_title="Tiehua Tourism Agent - Chat",
    page_icon="🏮",
    layout="wide",
    initial_sidebar_state="expanded"
)

# Custom CSS
st.markdown("""
<style>
    .tool-call {
        background-color: #fff3e0;
        padding: 0.5rem;
        border-radius: 0.3rem;
        margin: 0.25rem 0;
        font-size: 0.85rem;
        font-family: monospace;
    }
    .tool-result {
        background-color: #e8f5e9;
        padding: 0.5rem;
        border-radius: 0.3rem;
        margin: 0.25rem 0;
        font-size: 0.85rem;
        font-family: monospace;
    }
    .status-pass { color: #28a745; font-weight: bold; }
    .status-fail { color: #dc3545; font-weight: bold; }
    .status-fallback { color: #ffc107; font-weight: bold; }
</style>
""", unsafe_allow_html=True)


# === Session State Initialization ===

def reset_stats():
    """Reset only statistics data."""
    st.session_state.stats = {
        "total_queries": 0,
        "completed_queries": 0,
        "total_tool_calls": 0,
        "tool_usage": {},
        "languages": {},
        "intents": {},
        "statuses": {},
        "total_retries": 0,
        "passed": 0,
        "failed": 0,
        "fallback": 0,
        "total_duration_ms": 0,
        "stats_start_time": time.time(),
    }


def init_session_state(force_reset: bool = False):
    """Initialize all session state variables.
    
    Args:
        force_reset: If True, reinitialize all state including stats and messages.
    """
    if "app_start_time" not in st.session_state or force_reset:
        st.session_state.app_start_time = time.time()
    if "messages" not in st.session_state or force_reset:
        st.session_state.messages = []
    if "conversation_id" not in st.session_state or force_reset:
        st.session_state.conversation_id = str(uuid.uuid4())
    if "runner" not in st.session_state or force_reset:
        st.session_state.runner = None
    if "runner_config" not in st.session_state or force_reset:
        st.session_state.runner_config = {"max_retries": 2, "use_langgraph": True, "language": "zh-TW"}
    if "stats" not in st.session_state or force_reset:
        reset_stats()
    if "current_language" not in st.session_state or force_reset:
        st.session_state.current_language = "zh-TW"
    if "max_retries" not in st.session_state or force_reset:
        st.session_state.max_retries = 1  # Reduced from 2 to 1 for faster execution
    if "use_langgraph" not in st.session_state or force_reset:
        st.session_state.use_langgraph = True
    if "enable_safety" not in st.session_state or force_reset:
        st.session_state.enable_safety = True


def get_runner(max_retries: int, use_langgraph: bool, language: str, enable_safety: bool = True) -> LanguageAwareRunner:
    """Get or create LanguageAwareRunner with current settings."""
    # Check if we need to recreate runner due to config change
    current_config = st.session_state.runner_config
    if (st.session_state.runner is None or
        current_config["max_retries"] != max_retries or
        current_config["use_langgraph"] != use_langgraph or
        current_config.get("language") != language or
        current_config.get("enable_safety") != enable_safety):
        st.session_state.runner = LanguageAwareRunner(
            max_retries=max_retries,
            use_langgraph=use_langgraph,
            language=language,
            enable_safety=enable_safety,
        )
        st.session_state.runner_config = {
            "max_retries": max_retries,
            "use_langgraph": use_langgraph,
            "language": language,
            "enable_safety": enable_safety,
        }
    return st.session_state.runner


def update_stats(result):
    """Update statistics from harness result."""
    stats = st.session_state.stats
    try:
        stats["total_queries"] += 1
        stats["completed_queries"] += 1
        
        # Tool usage - use safe extraction
        tool_calls = safe_get_tool_calls(getattr(result.state, 'tool_calls', []))
        for tc in tool_calls:
            tool_name = tc["name"]
            stats["tool_usage"][tool_name] = stats["tool_usage"].get(tool_name, 0) + 1
            stats["total_tool_calls"] += 1
        
        # Language & Intent
        if hasattr(result, 'state'):
            lang = getattr(result.state, 'language', 'unknown')
            stats["languages"][lang] = stats["languages"].get(lang, 0) + 1
            
            intent = getattr(result.state, 'user_intent', 'unknown')
            stats["intents"][intent] = stats["intents"].get(intent, 0) + 1
        
        # Status
        status = getattr(result, 'status', 'unknown')
        stats["statuses"][status] = stats["statuses"].get(status, 0) + 1
        
        # Retries
        stats["total_retries"] += getattr(result, 'retry_count', 0)
        
        # Duration
        stats["total_duration_ms"] += getattr(result, 'duration_ms', 0)
        
        # Pass/Fail/Fallback classification
        if status == "passed":
            stats["passed"] += 1
        elif status == "fallback":
            stats["fallback"] += 1
        else:
            stats["failed"] += 1
    except Exception as e:
        # Log error but don't crash the UI
        import logging
        logging.getLogger(__name__).warning(f"Failed to update stats: {e}")


def record_failed_query(language: str = "unknown", intent: str = "unknown", duration_ms: int = 0):
    """Record statistics for a failed query (exception during runner.run())."""
    stats = st.session_state.stats
    try:
        stats["total_queries"] += 1
        stats["completed_queries"] += 1  # Track as completed for avg calculation
        stats["statuses"]["error"] = stats["statuses"].get("error", 0) + 1
        stats["failed"] += 1
        stats["languages"][language] = stats["languages"].get(language, 0) + 1
        stats["intents"][intent] = stats["intents"].get(intent, 0) + 1
        if duration_ms > 0:
            stats["total_duration_ms"] += duration_ms
    except Exception as e:
        import logging
        logging.getLogger(__name__).warning(f"Failed to record failed query stats: {e}")


def render_sidebar():
    """Render sidebar with settings and stats."""
    with st.sidebar:
        st.title("🏮 Taiwan Chat")
        st.caption("台灣觀光代理人對話介面")
        
        # Settings
        st.markdown("---")
        st.subheader("⚙️ 設定")
        
        languages = ["zh-TW", "en", "ja"]
        # Safe index lookup with fallback to 0
        try:
            lang_index = languages.index(st.session_state.current_language)
        except ValueError:
            lang_index = 0
            st.session_state.current_language = languages[0]
        
        st.session_state.current_language = st.selectbox(
            "回應語言 / Language",
            languages,
            index=lang_index,
            help="模型回應語言；查詢語言會自動偵測"
        )
        
        st.session_state.max_retries = st.slider(
            "最大重試次數",
            0, 3, st.session_state.max_retries,  # Reduced max from 5 to 3
            help="評估失敗後最多重試幾次"
        )
        
        st.session_state.use_langgraph = st.checkbox(
            "使用 LangGraph",
            value=st.session_state.use_langgraph,
            help="啟用 LangGraph 以獲得更好的可觀測性"
        )
        
        st.session_state.enable_safety = st.checkbox(
            "啟用安全檢查",
            value=st.session_state.get("enable_safety", True),
            help="檢查輸入與輸出內容是否符合安全規範（關閉可加快執行速度）"
        )
        
        if st.button("🔄 重置對話", width="stretch"):
            st.session_state.messages = []
            st.session_state.conversation_id = str(uuid.uuid4())
            # Keep stats across conversations unless user wants reset
            st.rerun()
        
        if st.button("🗑️ 重置統計", width="stretch"):
            reset_stats()
            st.rerun()
        
        st.markdown("---")
        st.subheader("📊 即時統計")
        
        stats = st.session_state.stats
        
        # Quick metrics
        col1, col2 = st.columns(2)
        with col1:
            st.metric("對話次數", stats["total_queries"])
            st.metric("完成次數", stats.get("completed_queries", 0))
            st.metric("工具呼叫", stats["total_tool_calls"])
        with col2:
            pass_rate = 0
            if stats["total_queries"] > 0:
                pass_rate = stats["passed"] / stats["total_queries"] * 100
            st.metric("通過率 (所有查詢)", f"{pass_rate:.0f}%")
            completed = stats.get("completed_queries", 0)
            if completed > 0:
                completed_pass_rate = stats["passed"] / completed * 100
                st.metric("完成查詢通過率", f"{completed_pass_rate:.0f}%")
            st.metric("總重試", stats["total_retries"])
            st.metric("Fallback", stats.get("fallback", 0))
        
        # Tool usage breakdown
        if stats["tool_usage"]:
            st.markdown("**工具使用分布**")
            for tool, count in stats["tool_usage"].items():
                st.progress(count / max(stats["total_tool_calls"], 1), text=f"{tool}: {count}")
        
        # Language distribution
        if stats["languages"]:
            st.markdown("**語言分布**")
            for lang, count in stats["languages"].items():
                st.write(f"  {lang}: {count}")
        
        # Intent distribution
        if stats["intents"]:
            st.markdown("**意圖分布**")
            for intent, count in stats["intents"].items():
                st.write(f"  {intent}: {count}")
        
        # Status distribution
        if stats["statuses"]:
            st.markdown("**狀態分布**")
            for status, count in stats["statuses"].items():
                if status == "passed":
                    emoji = "✅"
                elif status == "failed":
                    emoji = "❌"
                elif status == "fallback":
                    emoji = "⚠️"
                elif status == "error":
                    emoji = "💥"
                else:
                    emoji = "❓"
                st.write(f"  {emoji} {status}: {count}")
        
        # Uptime
        uptime = time.time() - st.session_state.get("app_start_time", time.time())
        stats_uptime = time.time() - stats.get("stats_start_time", time.time())
        st.caption(f"應用運行時間: {int(uptime//60)}分 {int(uptime%60)}秒 | 統計區間: {int(stats_uptime//60)}分 {int(stats_uptime%60)}秒")


def format_result_for_display(result_dict: Dict) -> str:
    """Format tool result for user-friendly display."""
    if not isinstance(result_dict, dict):
        return str(result_dict)
    
    # Only treat as failure if success is explicitly False (not just missing/falsy)
    if result_dict.get("success") is False:
        return f"❌ 失敗: {result_dict.get('message', '未知錯誤')}"
    
    # Weather
    if "weather_description" in result_dict:
        parts = []
        if result_dict.get("city"):
            parts.append(f"📍 {result_dict['city']}")
        if result_dict.get("weather_description"):
            parts.append(f"🌤️ {result_dict['weather_description']}")
        if result_dict.get("temperature") is not None:
            parts.append(f"🌡️ {result_dict['temperature']}°C")
        if result_dict.get("precipitation_probability") is not None:
            parts.append(f"💧 降雨機率 {result_dict['precipitation_probability']}%")
        if result_dict.get("daily_precipitation_probability_max") is not None:
            parts.append(f"📊 今日最高降雨 {result_dict['daily_precipitation_probability_max']}%")
        return " | ".join(parts)
    
    # Attractions
    if "results" in result_dict and isinstance(result_dict["results"], list):
        count = len(result_dict["results"])
        category = result_dict.get("category", "all")
        lines = [f"找到 {count} 個 {category} 景點:"]
        for i, r in enumerate(result_dict["results"][:5], 1):
            # RAG search results use "meta" for name; direct tool results use top-level fields
            meta = r.get("meta", {}) or {}
            name = r.get("name") or meta.get("name", "未知")
            dist = r.get("district") or meta.get("district", "")
            cat = r.get("category") or meta.get("category", "")
            info = f"{i}. {name}"
            if dist:
                info += f" ({dist})"
            if cat:
                info += f" [{cat}]"
            # RAG results carry a text snippet; show it when available
            text = (r.get("text") or "").strip()
            if text:
                info += f" — {text[:100]}"
            lines.append(info)
        if count > 5:
            lines.append(f"... 還有 {count - 5} 個")
        return "\n".join(lines)
    
    # Generic
    return json.dumps(result_dict, ensure_ascii=False, indent=2)


# Sensitive data keys that should be masked in display
SENSITIVE_KEYS = {
    "api_key", "apikey", "api_token", "token", "secret", "password",
    "passwd", "pwd", "auth", "authorization", "credential", "credentials",
    "access_key", "secret_key", "private_key", "jwt", "session_id",
    "sessionid", "cookie", "csrf", "xsrf", "pin", "otp", "mfa"
}


def mask_sensitive_data(data: Any) -> Any:
    """Recursively mask sensitive values in dict/list structures."""
    if isinstance(data, dict):
        masked = {}
        for key, value in data.items():
            if any(sensitive in key.lower() for sensitive in SENSITIVE_KEYS):
                masked[key] = "***MASKED***"
            else:
                masked[key] = mask_sensitive_data(value)
        return masked
    elif isinstance(data, list):
        return [mask_sensitive_data(item) for item in data]
    else:
        return data


# === Main App ===

def main():
    st.title("Taiwan Tourism Agent - Chat")
    st.caption("Taiwan tourism (sightseeing / nature / activity) • multilingual (zh-TW / en / ja)")
    
    init_session_state()
    render_sidebar()
    
    # Main chat area
    st.markdown("---")
    
    # Display conversation history
    chat_container = st.container()
    
    with chat_container:
        for msg in st.session_state.messages:
            if msg["role"] == "user":
                st.chat_message("user").markdown(msg["content"])
            elif msg["role"] == "assistant":
                with st.chat_message("assistant"):
                    st.markdown(msg["content"])
                    # Show tool calls/results if any
                    if "tool_calls" in msg and msg["tool_calls"]:
                        for tc in msg["tool_calls"]:
                            with st.expander(f"🔧 工具呼叫: {tc['name']}", expanded=False):
                                st.json(mask_sensitive_data(tc.get("arguments", {})), expanded=False)
                    if "tool_results" in msg and msg["tool_results"]:
                        for tr in msg["tool_results"]:
                            with st.expander(f"📥 工具結果: {tr['name']}", expanded=False):
                                st.markdown(format_result_for_display(mask_sensitive_data(tr.get("result", {}))))
                    # Show metadata if available
                    if "metadata" in msg:
                        meta = msg["metadata"]
                        if "status" in meta:
                            status_emoji = "✅" if meta["status"] == "passed" else "❌" if meta["status"] == "failed" else "⚠️"
                            duration = meta.get("duration_ms", 0) / 1000
                            st.caption(f"{status_emoji} 狀態: {meta['status']} | 語言: {meta.get('language', 'N/A')} | 意圖: {meta.get('intent', 'N/A')} | 重試: {meta.get('retry_count', 0)} | 執行時間: {duration:.1f}s")
            elif msg["role"] == "tool":
                # Legacy format
                with st.chat_message("assistant"):
                    st.markdown(f"`工具訊息`: {msg['content'][:200]}...")
    
    # Chat input
    user_input = st.chat_input(
        placeholder="輸入您的問題... (例如: 台東明天天氣如何？ / 台東有什麼推薦住宿？)"
    )
    
    # Initialize logger
    import logging
    logger = logging.getLogger(__name__)
    
    if user_input:
        # Add user message to history
        st.session_state.messages.append({"role": "user", "content": user_input})
        
        # Run agent
        query_start_time = time.time()
        with st.spinner("思考中..."):
            try:
                runner = get_runner(
                    st.session_state.max_retries,
                    st.session_state.use_langgraph,
                    st.session_state.current_language,
                    st.session_state.enable_safety,
                )
                
                result = runner.run(
                    user_input,
                    conversation_id=st.session_state.conversation_id,
                    history=st.session_state.messages[:-1]  # Exclude the just-added user message
                )
                
                # Build assistant message
                tool_calls = safe_get_tool_calls(getattr(result.state, 'tool_calls', []))
                tool_results = safe_get_tool_results(getattr(result.state, 'tool_results', []))
                
                # Mask sensitive data in stored messages
                masked_tool_calls = [
                    {**tc, "arguments": mask_sensitive_data(tc.get("arguments", {}))}
                    for tc in tool_calls
                ]
                masked_tool_results = [
                    {**tr, "result": mask_sensitive_data(tr.get("result", {}))}
                    for tr in tool_results
                ]
                
                assistant_msg = {
                    "role": "assistant",
                    "content": result.final_answer or "(空白回應)",
                    "tool_calls": masked_tool_calls,
                    "tool_results": masked_tool_results,
                    "metadata": {
                        "run_id": getattr(result.state, 'run_id', ''),
                        "status": getattr(result, 'status', 'unknown'),
                        "language": getattr(result.state, 'language', 'unknown'),
                        "intent": getattr(result.state, 'user_intent', 'unknown'),
                        "retry_count": getattr(result, 'retry_count', 0),
                        "duration_ms": getattr(result, 'duration_ms', 0),
                    }
                }
                st.session_state.messages.append(assistant_msg)
                
                # Update stats
                update_stats(result)
                
                # Save evaluation report for dashboard
                try:
                    report_path = save_evaluation_report(
                        result=result,
                        query=user_input,
                        language=st.session_state.current_language,
                        conversation_id=st.session_state.conversation_id
                    )
                    # Optional: show save confirmation in sidebar or as toast
                    # st.toast(f"Report saved: {report_path.name}")
                except Exception as e:
                    logger.warning(f"Failed to save evaluation report: {e}")
                
            except Exception as e:
                query_duration_ms = int((time.time() - query_start_time) * 1000)
                # Log full error to server
                logger.exception("Tourism agent execution failed")
                # Show user-friendly message
                st.error("抱歉，服務暫時發生問題，請稍後再試。")
                # Record failed query stats with duration
                record_failed_query(
                    language=st.session_state.current_language,
                    intent="unknown",
                    duration_ms=query_duration_ms
                )
                # Add error message to history
                error_msg = {
                    "role": "assistant",
                    "content": "抱歉，服務暫時發生問題，請稍後再試。",
                    "tool_calls": [],
                    "tool_results": [],
                    "metadata": {"error": str(e), "status": "error", "duration_ms": query_duration_ms}
                }
                st.session_state.messages.append(error_msg)
                
                # Save failed query report for dashboard
                try:
                    # Create a minimal result-like object for failed queries
                    class FailedResult:
                        def __init__(self):
                            self.status = "error"
                            self.retry_count = 0
                            self.duration_ms = query_duration_ms
                            self.final_answer = ""
                            class State:
                                def __init__(self):
                                    self.tool_calls = []
                                    self.tool_results = []
                                    self.language = st.session_state.current_language
                                    self.user_intent = "unknown"
                                    self.run_id = str(uuid.uuid4())
                                    self.safety_violations = []
                            self.state = State()
                            self.evaluation = None

                    failed_result = FailedResult()
                    save_evaluation_report(
                        result=failed_result,
                        query=user_input,
                        language=st.session_state.current_language,
                        conversation_id=st.session_state.conversation_id
                    )
                except Exception as report_e:
                    logger.warning(f"Failed to save error evaluation report: {report_e}")
        
        # Rerun to display new messages via the chat history loop
        st.rerun()


# === Status Explanation Section ===
with st.expander("📖 狀態說明 (Pass / Fail / Fallback / Error)", expanded=False):
    st.markdown("""
### 執行狀態說明

| 狀態 | 含義 | 說明 |
|------|------|------|
| ✅ **Passed** | 通過 | Agent 成功回覆，通過評估檢查（工具呼叫正確、回答不為空、資訊有根據）。 |
| ❌ **Failed** | 失敗 | Agent 未能產生有效回答，或經過重試後仍無法通過評估。 |
| ⚠️ **Fallback** | 降級 | 達到最大重試次數仍未通過，系統放棄重試並回傳最佳嘗試結果。 |
| 💥 **Error** | 錯誤 | 執行期間發生例外（例如 API 無法連線、工具錯誤等），無法完成查詢。 |

### 品質分數 (Quality Score)

評估系統會將 5 個檢查項目的通過率轉換為 0-100 的品質分數：

| 分數區間 | 等級 | 色碼 | 含義 |
|---------|------|------|------|
| 90-100 | ⭐ 優秀 | 綠色 | 所有檢查項目通過，回答品質高，可直接使用 |
| 70-89 | ✅ 良好 | 淺綠 | 大部分項目通過，回答可接受 |
| 50-69 | ⚠️ 及格 | 黃色 | 部分項目未通過，建議改進 |
| 0-49 | ❌ 需改進 | 紅色 | 多個項目未通過，回答品質不足 |

品質分數 = (通過項目數 ÷ 總評估項目數) × 100

範例：若 5 個檢查項目中有 4 個通過，品質分數 = 4÷5×100 = 80分（良好）

### 評估檢查項目

1. **工具呼叫檢查**：查詢天氣時是否呼叫 `get_weather`，查詢景點時是否呼叫 `search_attractions`。
2. **回答非空**：Agent 是否產生了非空的最終回答。
3. **接地性 (Groundedness)**：回答是否引用了工具回傳的具體資訊（如溫度、景點名稱）。
4. **雨天適宜性**：下雨天查詢時，推薦的景點是否為室內或有遮蔽的場所。

### 難解字詞

- **接地性 (Groundedness)**：指 Agent 的回答是否基於工具回傳的真實資料，而非憑空編造。
- **Fallback (降級)**：當所有重試都失敗後，系統停止重試並回傳目前最好的結果，避免無限等待。
- **意圖分類 (Intent Classification)**：系統自動判斷使用者想查詢天氣、景點，或是一般問題，以決定使用哪個工具。
- **Kilo 模型**：Kilo AI 平台提供的語言模型，系統會依序嘗試多個模型，直到取得成功回覆為止。
""")


if __name__ == "__main__":
    main()