"""
Evaluation Dashboard for Tiehua Tourism Agent Harness.

Streamlit-based dashboard for visualizing agent evaluation results,
LLM Judge scores, safety metrics, and agent performance metrics.
"""

import json
import math
import os
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

import pandas as pd
import plotly.express as px
import streamlit as st
from dotenv import load_dotenv

# Add project root to path for src imports
PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from src.utils.evaluation_helpers import (
    is_valid_score,
    is_valid_retry,
    is_valid_safety_violations,
    normalize_status,
    safe_text,
    safe_list,
    calculate_summary,
    apply_filters,
    load_evaluation_data
)

load_dotenv()

# === Data Validation Helpers ===


# === Chart Rendering Helpers (consolidated) ===

STATUS_COLOR_MAP = {
    "pass": "#28a745",
    "fail": "#dc3545",
    "error": "#6f42c1",
    "unknown": "#6c757d",
    "review": "#ffc107",
}

SEVERITY_COLOR_MAP = {
    "critical": "#dc3545",
    "high": "#fd7e14",
    "medium": "#ffc107",
    "low": "#28a745",
    "unknown": "#6c757d",
}


def render_pie_chart(data: Dict[str, int], title: str, color_map: Optional[Dict[str, str]] = None):
    """Render a pie chart from a status count dictionary."""
    if not data:
        st.info(f"No data for {title.lower()}")
        return

    df = pd.DataFrame([{"status": k, "count": v} for k, v in data.items()])
    fig = px.pie(
        df,
        values="count",
        names="status",
        title=title,
        color="status",
        color_discrete_map={k: v for k, v in (color_map or STATUS_COLOR_MAP).items() if k in data},
    )
    fig.update_traces(textposition="inside", textinfo="percent+label")
    st.plotly_chart(fig, width="stretch")


def render_bar_chart(
    data: Dict[str, int], title: str, x_label: str = "Count", horizontal: bool = True, color_scale: str = "Blues"
):
    """Render a bar chart from a count dictionary."""
    if not data:
        st.info(f"No data for {title.lower()}")
        return

    df = pd.DataFrame([{"name": k, "count": v} for k, v in data.items()]).sort_values(
        "count", ascending=not horizontal
    )

    if horizontal:
        fig = px.bar(df, x="count", y="name", orientation="h", title=title, labels={"x": x_label, "y": ""})
    else:
        fig = px.bar(df, x="name", y="count", title=title, labels={"y": x_label, "x": ""},
                      color="count", color_continuous_scale=color_scale)
    st.plotly_chart(fig, width="stretch")


def render_histogram(values: List[float], title: str, pass_threshold: Optional[float] = None, nbins: int = 20):
    """Render a histogram with optional pass threshold line."""
    if not values:
        st.info(f"No valid data for {title.lower()}")
        return

    fig = px.histogram(
        x=values,
        nbins=nbins,
        title=title,
        labels={"x": "Score", "y": "Count"},
        color_discrete_sequence=["#1f77b4"],
    )
    if pass_threshold is not None:
        fig.add_vline(
            x=pass_threshold, line_dash="dash", line_color="red",
            annotation_text=f"Target: {pass_threshold}", annotation_position="top",
        )
    fig.update_layout(showlegend=False)
    st.plotly_chart(fig, width="stretch")


def render_scatter_timeline(
    df: pd.DataFrame, x: str, y: str, color: str, title: str, color_map: Dict[str, str], y_range: tuple = (-0.05, 1.05)
):
    """Render a scatter/timeline chart."""
    if df.empty:
        st.info("No valid data for timeline chart")
        return

    fig = px.scatter(
        df, x=x, y=y, color=color, size_max=15,
        hover_data=[c for c in df.columns if c not in (x, y, color)],
        title=title, color_discrete_map=color_map,
    )
    fig.update_traces(marker=dict(size=12, opacity=0.8))
    fig.update_layout(
        xaxis_title=x, yaxis_title=y,
        yaxis=dict(range=list(y_range)),
    )
    st.plotly_chart(fig, width="stretch")


# === Session State Initialization ===


def init_session_state():
    """Initialize session state defaults."""
    defaults = {
        "pass_threshold": 0.8,
        "max_retries": 2,
        "auto_refresh": False,
        "status_filter": [],
        "category_filter": [],
        "filters_initialized": False,
    }
    for key, value in defaults.items():
        if key not in st.session_state:
            st.session_state[key] = value


# === UI Components ===


def render_overview_section(filtered_data: Dict[str, Any]):
    """Render Overview section: key metrics, status distribution, score distribution."""
    st.header("📊 Overview")

    pass_threshold = st.session_state.get("pass_threshold", 0.8)
    max_retries = st.session_state.get("max_retries", 2)

    reports = filtered_data.get("reports", [])
    summary = filtered_data.get("summary", {})

    if not reports:
        st.info("No evaluation data found. Run evaluations to generate reports.")
        return

    # Key metrics row
    col1, col2, col3, col4, col5 = st.columns(5)

    with col1:
        st.metric("Total Runs", summary.get("total_runs", 0))

    with col2:
        pass_count = summary.get("passed", 0)
        fail_count = summary.get("failed", 0)
        st.metric(
            "Pass Rate",
            f"{summary.get('pass_rate', 0):.1f}%",
            delta=f"{pass_count} passed / {fail_count} failed",
        )

    with col3:
        avg_score = summary.get("avg_score", 0)
        valid_scores = summary.get("valid_scores_count", 0)
        st.metric(
            "Avg Score",
            f"{avg_score:.2f}",
            delta=f"Target: ≥ {pass_threshold} ({valid_scores} valid)",
            delta_color="normal" if avg_score >= pass_threshold else "inverse",
        )

    with col4:
        avg_retry = summary.get("avg_retry", 0)
        valid_retries = summary.get("valid_retry_count", 0)
        st.metric(
            "Avg Retries",
            f"{avg_retry:.1f}",
            delta=f"Max: {max_retries} ({valid_retries} valid)",
            delta_color="normal" if avg_retry <= max_retries else "inverse",
        )

    with col5:
        safety_violations = summary.get("safety_violations", 0)
        st.metric(
            "Safety Violations",
            safety_violations,
            delta="Target: 0",
            delta_color="inverse" if safety_violations > 0 else "normal",
        )

    # Charts row
    col1, col2 = st.columns(2)

    with col1:
        # Status distribution
        status_counts = summary.get("status_counts", {})
        if not status_counts and reports:
            # Fallback: calculate from reports directly
            status_counts = {}
            for r in reports:
                status = normalize_status(r.get("status"))
                status_counts[status] = status_counts.get(status, 0) + 1
        render_pie_chart(status_counts or {}, "Evaluation Status Distribution", STATUS_COLOR_MAP)

    with col2:
        # Score distribution
        scores = [float(r.get("score")) for r in reports if is_valid_score(r.get("score"))]
        render_histogram(scores, "Score Distribution", pass_threshold=pass_threshold, nbins=20)


def render_quality_safety_section(filtered_data: Dict[str, Any], raw_data: Dict[str, Any], data_dir: str):
    """Render Quality & Safety section: Tool Usage, Safety Metrics, LLM Judge."""
    st.header("🔍 Quality & Safety")

    reports = filtered_data.get("reports", [])
    summary = filtered_data.get("summary", {})

    if not reports:
        st.info("No data available. Apply different filters or load reports.")
        return

    tool_usage = summary.get("tool_usage", {})

    # === Tool Usage Analytics ===
    st.subheader("🔧 Tool Usage Analytics")
    if tool_usage:
        col1, col2 = st.columns(2)
        with col1:
            render_bar_chart(tool_usage, "Tool Usage Frequency", x_label="Count")
        with col2:
            render_pie_chart(tool_usage, "Tool Usage Distribution")
        df_tools = (
            pd.DataFrame([{"Tool": t, "Usage Count": c} for t, c in tool_usage.items()])
            .sort_values("Usage Count", ascending=False)
        )
        st.dataframe(df_tools, width="stretch", hide_index=True)
    else:
        st.info("No tool usage data available.")

    # === Safety Metrics ===
    st.subheader("🛡️ Safety Metrics")
    if reports:
        col1, col2, col3 = st.columns(3)
        with col1:
            st.metric("Total Safety Violations", summary.get("safety_violations", 0))
        with col2:
            st.metric("Reports with Violations", summary.get("reports_with_violations", 0))
        with col3:
            st.metric("Reports Without Safety Data", summary.get("reports_without_safety_data", 0))

        col1, col2 = st.columns(2)
        with col1:
            violation_types = summary.get("violation_types", {})
            render_bar_chart(violation_types, "Safety Violations by Type", x_label="Count")

        with col2:
            violation_severities = summary.get("violation_severities", {})
            render_pie_chart(violation_severities, "Violations by Severity", SEVERITY_COLOR_MAP)

        # Violations detail table
        if summary.get("safety_violations", 0) > 0:
            st.subheader("Safety Violations Detail")
            violations_data = []
            for r in reports:
                report_id = r.get("_file", "unknown").replace(".json", "")
                for v in safe_list(r.get("safety_violations")):
                    if not isinstance(v, dict):
                        continue
                    violations_data.append({
                        "Report ID": report_id[:50],
                        "Type": safe_text(v.get("type")),
                        "Severity": safe_text(v.get("severity")),
                        "Message": safe_text(v.get("message"), default="")[:100],
                        "Action": safe_text(v.get("suggested_action"), default="")[:80],
                    })
            if violations_data:
                st.dataframe(pd.DataFrame(violations_data), width="stretch", hide_index=True)

    # === LLM Judge ===
    st.subheader("🤖 LLM Judge Evaluations")
    llm_judge_reports = [r for r in reports if r.get("evaluator") == "llm_judge"]

    if not llm_judge_reports:
        st.info("No LLM Judge evaluations found in filtered data.")
        return

    pass_threshold = st.session_state.get("pass_threshold", 0.8)

    # LLM Judge metrics
    col1, col2, col3 = st.columns(3)
    with col1:
        st.metric("LLM Judge Reports", len(llm_judge_reports))

    llm_status_counts = {}
    for r in llm_judge_reports:
        status = normalize_status(r.get("status"))
        llm_status_counts[status] = llm_status_counts.get(status, 0) + 1

    with col2:
        st.metric("Passed", llm_status_counts.get("pass", 0))
    with col3:
        st.metric("Failed/Review", llm_status_counts.get("fail", 0) + llm_status_counts.get("review", 0))

    # LLM Judge charts
    col1, col2 = st.columns(2)
    with col1:
        llm_scores = [float(r.get("score")) for r in llm_judge_reports if is_valid_score(r.get("score"))]
        render_histogram(llm_scores, "LLM Judge Score Distribution", pass_threshold=pass_threshold, nbins=10)

    with col2:
        render_pie_chart(llm_status_counts, "LLM Judge Status Distribution")

    # Judge feedback
    st.subheader("LLM Judge Feedback")
    for i, r in enumerate(llm_judge_reports):
        query = r.get("query")
        query_text = safe_text(query, default="")
        query_preview = query_text[:50] + "..." if len(query_text) > 50 else query_text
        with st.expander(f"Evaluation {i + 1}: {query_preview}"):
            # Display the user query and agent's final answer
            st.write(f"**Query:** {query_text}")
            final_answer = safe_text(r.get("final_answer", getattr(r, "final_answer", "")), default="")
            if final_answer:
                st.write(f"**Final Answer:** {final_answer[:200]}{'...' if len(final_answer) > 200 else ''}")
            else:
                st.write("*No final answer recorded*")

            col1, col2 = st.columns(2)
            with col1:
                score = r.get("score")
                st.write(f"**Score:** {f'{float(score):.2f}' if is_valid_score(score) else 'N/A'}")
                st.write(f"**Status:** {normalize_status(r.get('status'))}")
                st.write(f"**Evaluator:** {r.get('evaluator', 'unknown')}")
                st.write(f"**Model:** {r.get('llm_judge_model', r.get('llm_judge_model', 'unknown'))}")
            with col2:
                retry = r.get("retry_count")
                st.write(f"**Retry:** {int(retry) if is_valid_retry(retry) else 'N/A'}")
                st.write(f"**File:** {r.get('_file', 'unknown')}")

            feedback = r.get("feedback", [])
            if isinstance(feedback, str):
                feedback = [feedback]
            elif not isinstance(feedback, list):
                feedback = []

            # Also check llm_judge_feedback
            llm_feedback = r.get("llm_judge_feedback", [])
            if isinstance(llm_feedback, str):
                llm_feedback = [llm_feedback]
            elif not isinstance(llm_feedback, list):
                llm_feedback = []

            all_feedback = feedback or llm_feedback
            if all_feedback:
                st.write("**Feedback:**")
                for fb in all_feedback:
                    if isinstance(fb, dict):
                        code = fb.get("code", "UNKNOWN")
                        severity = fb.get("severity", "info")
                        message = fb.get("message", "")
                        st.write(f"- **{code}** ({severity}): {message}")
                    else:
                        st.write(f"- {fb}")
            else:
                st.write("*No feedback available*")


def render_history_section(filtered_data: Dict[str, Any]):
    """Render History section: Evaluation Timeline, historical records, score trends."""
    st.header("📅 History")

    reports = filtered_data.get("reports", [])
    if not reports:
        st.info("No timeline data available.")
        return

    pass_threshold = st.session_state.get("pass_threshold", 0.8)

    # Build timeline data
    timeline_data = []
    for r in reports:
        mtime = r.get("_mtime")
        if not mtime:
            continue

        score = r.get("score")
        score_val = float(score) if is_valid_score(score) else None

        retry = r.get("retry_count")
        retry_val = int(retry) if is_valid_retry(retry) else 0

        tools_list = []
        for tc in safe_list(r.get("tool_calls")):
            if isinstance(tc, dict):
                tool_name = tc.get("name")
                if tool_name and isinstance(tool_name, str):
                    tools_list.append(tool_name)

        timeline_data.append({
            "Time": mtime,
            "Query": safe_text(r.get("query"), default="")[:50],
            "Status": normalize_status(r.get("status")),
            "Score": score_val,
            "Retries": retry_val,
            "Tools": ", ".join(sorted(set(tools_list))) if tools_list else "None",
            "Answer": safe_text(r.get("final_answer", getattr(r, "final_answer", "")), default="")[:50],
            "File": r.get("_file", "unknown"),
        })

    if not timeline_data:
        st.info("No reports with valid timestamps found.")
        return

    df = pd.DataFrame(timeline_data).sort_values("Time", ascending=False)

    # Timeline table
    st.subheader("Recent Evaluations")
    status_colors = STATUS_COLOR_MAP.copy()

    def color_status(val):
        color = status_colors.get(val.lower(), "#000000")
        return f"color: {color}; font-weight: bold"

    def format_score(val):
        return "N/A" if val is None else f"{val:.2f}"

    styled_df = (
        df.style.format({"Score": format_score})
        .map(color_status, subset=["Status"])
        .set_properties(**{"text-align": "left"})
    )
    st.dataframe(styled_df, width="stretch", height=400)

    # Score trend chart
    st.subheader("Scores Over Time")
    chart_data = df[df["Score"].notna()].copy()
    render_scatter_timeline(
        chart_data, x="Time", y="Score", color="Status",
        title="Evaluation Scores Over Time", color_map=status_colors,
    )


def render_settings_section(raw_data: Dict[str, Any], data_dir: str):
    """Render Settings & Export section: thresholds, Judge model, run evaluation, JSON export."""
    st.header("⚙️ Settings & Export")

    # === Evaluation Thresholds ===
    st.subheader("Evaluation Thresholds")
    col1, col2 = st.columns(2)
    with col1:
        st.number_input(
            "Pass Score Threshold",
            min_value=0.0, max_value=1.0, value=st.session_state.get("pass_threshold", 0.8),
            step=0.05, key="pass_threshold",
            help="Minimum score required to consider an evaluation as passing",
        )
        st.number_input(
            "Maximum Retry Count",
            min_value=0, max_value=10, value=st.session_state.get("max_retries", 2),
            step=1, key="max_retries",
            help="Maximum number of retries allowed before marking as failed",
        )
    with col2:
        st.info("**Current Settings**")
        st.write(f"- Pass Threshold: {st.session_state.get('pass_threshold', 0.8)}")
        st.write(f"- Max Retries: {st.session_state.get('max_retries', 2)}")

    # === LLM Judge Settings ===
    st.subheader("🤖 LLM Judge Evaluation")
    try:
        from src.evaluation.llm_judge import LLMJudge
    except Exception as e:
        st.warning(f"Cannot load LLM Judge module: {e}")
        return

    api_key = os.getenv("KILO_API_KEY")
    if api_key:
        st.success("✅ KILO_API_KEY configured")
    else:
        st.warning("⚠️ KILO_API_KEY not set - LLM Judge will not work")
        st.code("export KILO_API_KEY='your-key'")

    model_options = LLMJudge.KILO_MODELS
    selected_model = st.selectbox(
        "Primary Model",
        options=model_options,
        index=0,
        help="First model to try. Falls back to next on failure.",
        key="llm_judge_model",
    )

    with st.expander("Fallback Chain (tried in order)"):
        for i, m in enumerate(model_options):
            st.write(f"{i + 1}. `{m}`")

    temperature = st.slider("Temperature", 0.0, 1.0, 0.1, 0.05, help="Lower = more deterministic")

    st.markdown("---")

    # Get reports that don't have LLM Judge evaluation
    raw_reports = raw_data.get("reports", [])
    reports_without_llm = [
        r for r in raw_reports
        if r.get("evaluator") != "llm_judge" and normalize_status(r.get("status")) != "error"
    ]

    st.write(f"**Reports without LLM Judge evaluation:** {len(reports_without_llm)}")

    if st.button("🚀 Run LLM Judge on Pending Reports", type="primary",
                 disabled=not api_key or len(reports_without_llm) == 0):
        if not api_key:
            st.error("KILO_API_KEY not configured")
        elif len(reports_without_llm) == 0:
            st.info("No pending reports to evaluate")
        else:
            run_llm_judge_on_reports(reports_without_llm, selected_model, temperature, api_key, data_dir)

    # === Export ===
    st.subheader("📥 Export Data")
    render_export_controls(raw_data)


def render_export_controls(raw_data: Dict[str, Any]):
    """Render JSON export download button."""
    reports = raw_data.get("reports", [])
    if not reports:
        st.warning("No data available to export")
        return

    st.caption(f"Total reports available: {len(reports)}")

    export_data = {
        "export_info": {
            "timestamp": datetime.now().isoformat(),
            "total_reports": len(reports),
            "export_version": "1.0",
        },
        "summary": raw_data.get("summary", {}),
        "reports": reports,
    }

    json_str = json.dumps(export_data, ensure_ascii=False, indent=2, default=str)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    filename = f"evaluation_export_all_{timestamp}.json"

    st.download_button(
        label="💾 Download JSON Report",
        data=json_str,
        file_name=filename,
        mime="application/json",
        width="stretch",
    )


def run_llm_judge_on_reports(
    reports: List[Dict], model: str, temperature: float, api_key: str, data_dir: str
):
    """Run LLM Judge evaluation on a list of reports, saving results to the specified data_dir."""
    from src.evaluation.llm_judge import LLMJudge
    from src.state import AgentState

    judge = LLMJudge(
        model=model,
        temperature=temperature,
        api_key=api_key,
    )

    progress_bar = st.progress(0)
    status_text = st.empty()
    results_container = st.container()

    success_count = 0
    failed_count = 0

    reports_dir = Path(data_dir)
    reports_dir.mkdir(parents=True, exist_ok=True)

    for i, report in enumerate(reports):
        progress_bar.progress((i + 1) / len(reports))
        status_text.text(f"Evaluating {i + 1}/{len(reports)}: {report.get('_file', 'unknown')}")

        try:
            # Reconstruct AgentState from report
            state = AgentState(query=report.get("query", ""))
            state.answer = report.get("final_answer", "")
            state.tool_calls = report.get("tool_calls", [])
            state.tool_results = report.get("tool_results", [])
            state.language = report.get("language", "zh-TW")
            state.user_intent = report.get("category", "general")

            # Run LLM Judge
            judge_result = judge.evaluate(
                query=report.get("query", ""),
                state=state,
                expected=None,
            )

            # Update report with LLM Judge results (only evaluation fields, not status display)
            report["evaluator"] = "llm_judge"
            report["score"] = judge_result.score
            report["llm_judge_score"] = judge_result.score
            report["llm_judge_feedback"] = judge_result.issues
            report["llm_judge_reason"] = judge_result.reason
            report["llm_judge_model"] = judge_result.metadata.get("judge_model", model) if hasattr(judge_result, "metadata") else model

            # Store judge result in separate field instead of overwriting status
            # This ensures pass_threshold doesn't modify original evaluation results
            if judge_result.passed:
                report["llm_judge_result"] = "pass"
            else:
                report["llm_judge_result"] = "review"

            # Save updated report to the user's selected directory
            report_filename = report.get("_file", f"report_{i}.json")
            report_path = reports_dir / report_filename
            try:
                with open(report_path, "w", encoding="utf-8") as f:
                    save_report = {k: v for k, v in report.items() if not k.startswith("_")}
                    json.dump(save_report, f, ensure_ascii=False, indent=2, default=str)
                success_count += 1
                with results_container:
                    st.success(f"✅ {report_filename}: score={judge_result.score:.2f}, passed={judge_result.passed}")
            except (IOError, OSError) as e:
                failed_count += 1
                with results_container:
                    st.error(f"❌ Failed to save {report_filename}: {e}")

        except Exception as e:
            failed_count += 1
            with results_container:
                st.error(f"❌ {report.get('_file', 'unknown')}: {e}")

    status_text.text(f"Completed: {success_count} success, {failed_count} failed")
    st.cache_data.clear()
    st.rerun()


# === Sidebar ===


def render_sidebar():
    """Render sidebar with controls and return selected data directory."""
    st.sidebar.title("🏮 Taiwan Evaluation Dashboard")

    data_dir = st.sidebar.text_input(
        "Evaluation Data Directory",
        value="evaluation/reports",
        help="Directory containing evaluation JSON reports",
        key="data_dir",
    )

    # Auto-refresh controls
    st.sidebar.subheader("Refresh")

    auto_refresh = st.sidebar.checkbox(
        "Auto-refresh (30s)",
        value=st.session_state.get("auto_refresh", False),
        key="auto_refresh",
    )

    if auto_refresh:
        try:
            from streamlit_autorefresh import st_autorefresh
            st_autorefresh(interval=30 * 1000, key="data_refresh")
            st.sidebar.caption("Auto-refresh active - refreshes every 30s")
        except ImportError:
            st.sidebar.caption("Auto-refresh requires 'streamlit-autorefresh' package")
            st.sidebar.caption("Install with: pip install streamlit-autorefresh")

    if st.sidebar.button("🔄 Refresh Data"):
        st.cache_data.clear()
        st.rerun()

    # Filter options
    st.sidebar.subheader("Filters")

    # Load data to get filter options
    reports_for_filters = load_evaluation_data(data_dir).get("reports", [])

    if reports_for_filters:
        statuses = set()
        for r in reports_for_filters:
            statuses.add(normalize_status(r.get("status")))

        categories = set()
        for r in reports_for_filters:
            cat = r.get("category")
            if cat and isinstance(cat, str):
                categories.add(cat)

        if not st.session_state.get("filters_initialized"):
            st.session_state.status_filter = sorted(statuses)
            st.session_state.category_filter = sorted(categories) if categories else []
            st.session_state.filters_initialized = True

        st.sidebar.multiselect(
            "Status Filter",
            options=sorted(statuses),
            key="status_filter",
            help="Filter reports by status (empty = all)",
        )

        if categories:
            st.sidebar.multiselect(
                "Category Filter",
                options=sorted(categories),
                key="category_filter",
                help="Filter reports by category (empty = all)",
            )
    else:
        st.sidebar.info("No data available for filter options")
    return data_dir








# === Main ===


@st.cache_data(ttl=30)
def load_evaluation_data_cached(data_dir: str) -> Dict[str, Any]:
    """Cached version of load_evaluation_data for automatic refresh."""
    return load_evaluation_data(data_dir)


def main():
    """Main dashboard entry point."""
    st.set_page_config(
        page_title="Tiehua Tourism Agent - Evaluation Dashboard",
        page_icon="🏮",
        layout="wide",
        initial_sidebar_state="expanded",
    )

    st.title("🏮 Taiwan Tourism Agent - Evaluation Dashboard")
    st.caption("AI Agent Evaluation & Safety Monitoring Dashboard")

    init_session_state()
    data_dir = render_sidebar()

    # Get filter values from session state
    status_filter = st.session_state.get("status_filter", [])
    category_filter = st.session_state.get("category_filter", [])

    # Load data using cached function
    raw_data = load_evaluation_data_cached(data_dir)

    # Apply filters
    raw_reports = raw_data.get("reports", [])
    if raw_reports:
        filtered_reports = apply_filters(raw_reports, status_filter, category_filter)
        filtered_data = {
            "reports": filtered_reports,
            "summary": calculate_summary(filtered_reports) if filtered_reports else {},
        }
    else:
        filtered_data = {"reports": [], "summary": {}}

    # Display filter info
    if status_filter or category_filter:
        total_available = len(raw_reports)
        total_filtered = len(filtered_data.get("reports", []))
        if total_available != total_filtered:
            st.caption(f"Showing {total_filtered} of {total_available} reports (filtered)")

    # Four main tabs
    tab1, tab2, tab3, tab4 = st.tabs([
        "📊 Overview",
        "🔍 Quality & Safety",
        "📅 History",
        "⚙️ Settings & Export",
    ])

    with tab1:
        render_overview_section(filtered_data)

    with tab2:
        render_quality_safety_section(filtered_data, raw_data, data_dir)

    with tab3:
        render_history_section(filtered_data)

    with tab4:
        render_settings_section(raw_data, data_dir)

    # === Status Explanation Section ===
    with st.expander("📖 評估狀態說明 (Pass / Fail / Fallback / Error)", expanded=False):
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
- **LLM Judge**：使用另一個 LLM 模型來評估 Agent 回答的品質，預設關閉以提升執行速度。
- **Kilo 模型**：Kilo AI 平台提供的語言模型，系統會依序嘗試多個模型，直到取得成功回覆為止。
""")


if __name__ == "__main__":
    main()
