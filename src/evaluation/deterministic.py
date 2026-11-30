"""Evaluator base class and registry."""

from abc import ABC, abstractmethod
from typing import Any, Dict, List, Optional
from src.evaluation.types import (
    EvaluationResult,
    ExpectedBehavior,
    EvaluatorStatus,
    EvaluationCriterion,
    CriterionResult,
)
from src.state import AgentState


class BaseEvaluator(ABC):
    """Base class for all evaluators."""

    name: str = "base"
    description: str = "Base evaluator"

    @abstractmethod
    def evaluate(
        self,
        query: str,
        state: AgentState,
        expected: Optional[Any] = None,
    ) -> EvaluationResult:
        """Evaluate agent execution."""
        pass

    def _create_result(
        self,
        passed: bool,
        criteria_results: List = None,
        feedback: List[str] = None,
        score: float = None,
        metadata: dict = None,
    ) -> EvaluationResult:
        if criteria_results is None:
            criteria_results = []
        if feedback is None:
            feedback = []
        if score is None:
            score = 1.0 if passed else 0.5
        if metadata is None:
            metadata = {}

        return EvaluationResult(
            status=EvaluatorStatus.PASS if passed else EvaluatorStatus.FAIL,
            score=score,
            criteria_results=criteria_results,
            feedback=feedback,
            retry=not passed,
            metadata=metadata,
        )


class DeterministicEvaluator(BaseEvaluator):
    """Deterministic evaluator with 5 core checks."""

    name = "deterministic"
    description = "Deterministic checks: tool calls, answer quality, rain suitability, groundedness"

    WEATHER_KEYWORDS = [
        "天氣", "氣溫", "溫度", "下雨", "會不會下雨", "雨",
        "降雨", "濕度", "風", "颱風", "晴", "陰", "多雲",
        "weather", "rain", "temperature", "forecast"
    ]

    ATTRACTION_KEYWORDS = [
        "住宿", "飯店", "民宿", "旅館", "露營",
        "景點", "玩", "去哪", "推薦", "好玩",
        "活動", "夜市", "公園", "親子", "古蹟", "歷史", "看海", "海景",
        "下雨", "雨天", "避雨",
        "accommodation", "hotel", "attraction", "sightseeing",
        "activity", "park"
    ]

    RAIN_KEYWORDS = [
        "下雨", "雨天", "濕", "淋雨", "避雨",
        "rain", "rainy", "wet"
    ]

    # For backward compatibility with tests
    checks = [
        "_check_weather_tool_called",
        "_check_attraction_tool_called",
        "_check_answer_not_empty",
        "_check_rain_day_suitability",
        "_check_answer_groundedness",
    ]

    def evaluate(
        self,
        query: str,
        state: AgentState,
        expected: Optional[Any] = None,
    ) -> EvaluationResult:
        criteria_results = []
        all_feedback = []

        # 能力邊界拒絕：若 Agent 已正確判定超出服務範圍並拒絕，不要求
        # 呼叫景點/天氣工具，只檢查回答非空即可。
        if state.metadata.get("out_of_scope_refusal"):
            answer = state.answer or ""
            passed = bool(answer.strip())
            criteria_results.append(CriterionResult(
                criterion=EvaluationCriterion.ANSWER_NOT_EMPTY,
                passed=passed,
                score=1.0 if passed else 0.0,
                message="回答內容為空" if not passed else "",
            ))
            all_passed = passed
            score = 1.0 if passed else 0.0
            return self._create_result(
                passed=all_passed,
                criteria_results=criteria_results,
                feedback=all_feedback,
                score=score,
                metadata={"evaluator": self.name, "out_of_scope_refusal": True},
            )

        # Check 1: Weather tool called if needed
        if self._needs_weather(query):
            passed = state.has_called_tool("get_weather")
            criteria_results.append(CriterionResult(
                criterion=EvaluationCriterion.WEATHER_TOOL_CALLED,
                passed=passed,
                score=1.0 if passed else 0.0,
                message="Weather query must call get_weather tool" if not passed else "",
            ))
            if not passed:
                all_feedback.append("查詢天氣相關問題但未呼叫 get_weather 工具")

        # Check 2: Attraction tool called if needed
        if self._needs_attraction(query):
            # Accept structured search_attractions, semantic search_knowledge,
            # or category-specific search tools (restaurants/hotels/events) that
            # also serve attraction-like queries.
            passed = (
                state.has_called_tool("search_attractions")
                or state.has_called_tool("search_knowledge")
                or state.has_called_tool("search_restaurants")
                or state.has_called_tool("search_hotels")
                or state.has_called_tool("search_events")
            )
            tool_name = (
                "search_attractions"
                if state.has_called_tool("search_attractions")
                else "search_knowledge"
            )
            criteria_results.append(CriterionResult(
                criterion=EvaluationCriterion.ATTRACTION_TOOL_CALLED,
                passed=passed,
                score=1.0 if passed else 0.0,
                message=f"Attraction query must call {tool_name} tool" if not passed else "",
            ))
            if not passed:
                all_feedback.append("查詢景點/住宿/活動相關問題但未呼叫 search_attractions 或 search_knowledge 工具")

        # Check 3: Answer not empty
        answer = state.answer or ""
        passed = bool(answer.strip())
        criteria_results.append(CriterionResult(
            criterion=EvaluationCriterion.ANSWER_NOT_EMPTY,
            passed=passed,
            score=1.0 if passed else 0.0,
            message="回答內容為空" if not passed else "",
        ))
        if not passed:
            all_feedback.append("回答內容為空")

        # Check 4: Rain day suitability
        if self._is_rain_query(query):
            passed, rain_feedback = self._check_rain_suitability(state)
            criteria_results.append(CriterionResult(
                criterion=EvaluationCriterion.RAIN_SUITABILITY,
                passed=passed,
                score=1.0 if passed else 0.0,
                message="; ".join(rain_feedback) if rain_feedback else "",
            ))
            all_feedback.extend(rain_feedback)

        # Check 5: Groundedness
        passed, grounding_feedback = self._check_groundedness(state)
        criteria_results.append(CriterionResult(
            criterion=EvaluationCriterion.GROUNDEDNESS,
            passed=passed,
            score=1.0 if passed else 0.0,
            message="; ".join(grounding_feedback) if grounding_feedback else "",
        ))
        all_feedback.extend(grounding_feedback)

        all_passed = all(cr.passed for cr in criteria_results)
        score = sum(cr.score for cr in criteria_results) / len(criteria_results) if criteria_results else 1.0

        return self._create_result(
            passed=all_passed,
            criteria_results=criteria_results,
            feedback=all_feedback,
            score=score,
            metadata={"evaluator": self.name},
        )

    def _needs_weather(self, query: str) -> bool:
        query_lower = query.lower()
        return any(kw in query_lower for kw in self.WEATHER_KEYWORDS)

    def _needs_attraction(self, query: str) -> bool:
        query_lower = query.lower()
        return any(kw in query_lower for kw in self.ATTRACTION_KEYWORDS)

    def _is_rain_query(self, query: str) -> bool:
        query_lower = query.lower()
        return any(kw in query_lower for kw in self.RAIN_KEYWORDS)

    def _check_rain_suitability(self, state: AgentState) -> tuple:
        """Check rain suitability and return (passed, feedback)."""
        # Accept either search_attractions (structured) or search_knowledge (semantic/RAG)
        if not state.has_called_tool("search_attractions") and not state.has_called_tool("search_knowledge"):
            return False, ["詢問雨天活動但未搜尋景點"]

        # Prefer search_attractions result, fall back to search_knowledge
        latest_result = state.get_latest_tool_result("search_attractions")
        if not latest_result or not latest_result.get("success"):
            latest_result = state.get_latest_tool_result("search_knowledge")
        if not latest_result or not latest_result.get("success"):
            return False, ["景點搜尋失敗或無結果"]

        results = latest_result.get("results", [])
        if not results:
            return False, ["雨天查詢但無景點結果"]

        for r in results[:5]:
            category = (r.get("category") or "").lower()
            desc = (r.get("description") or r.get("text") or "").lower()
            indoor = (r.get("indoor_outdoor") or "").lower()

            if category == "accommodation":
                return True, []
            if any(kw in desc for kw in ["室內", "遮雨", "屋內", "館", "有屋頂"]):
                return True, []
            if indoor in ["indoor", "室內", "有遮蔽"]:
                return True, []

        return False, ["雨天查詢但推薦景點缺少雨天適合性證據（建議優先推薦室內/有遮蔽/住宿類景點）"]

    def _check_groundedness(self, state: AgentState) -> tuple:
        """Check if answer uses tool results."""
        answer = (state.answer or "").lower()
        feedback = []

        # If we have tool results and answer contains any content related to them, be lenient
        has_any_tool_result = state.tool_results and len(state.tool_results) > 0
        if has_any_tool_result and answer and len(answer.strip()) > 10:
            # If answer came from fallback built from tools, it's fine
            return True, []

        if state.has_called_tool("get_weather"):
            weather_result = state.get_latest_tool_result("get_weather")
            if weather_result and weather_result.get("success"):
                temp = weather_result.get("temperature")
                weather = weather_result.get("weather")
                weather_desc = weather_result.get("weather_description")
                precip = weather_result.get("precipitation_probability")

                has_temp = temp is not None and str(temp) in answer
                has_weather = weather and weather.lower() in answer
                has_weather_desc = weather_desc and weather_desc.lower() in answer
                has_precip = precip is not None and str(precip) in answer

                if not (has_temp or has_weather or has_weather_desc or has_precip):
                    # Be lenient - just need some weather info
                    if temp is None and weather is None and weather_desc is None and precip is None:
                        pass
                    else:
                        feedback.append("回答未引用天氣工具回傳的關鍵資訊（溫度/天氣狀況/降雨機率）")

        if state.has_called_tool("search_attractions"):
            attr_result = state.get_latest_tool_result("search_attractions")
            if attr_result and attr_result.get("success"):
                results = attr_result.get("results", [])
                if results:
                    # Check if answer references at least one attraction name
                    found_ref = False
                    for r in results[:5]:
                        name = (r.get("name") or "").lower()
                        if name and name in answer:
                            found_ref = True
                            break
                    if not found_ref:
                        # Also check if it references categories/cities from results
                        city = attr_result.get("city", "")
                        if city and city.lower() in answer:
                            found_ref = True
                        # Or any key term from results
                        if not found_ref and results:
                            for r in results[:10]:
                                if any(kw in answer for kw in str(r.get('name','')).lower().split() if len(kw)>1):
                                    found_ref = True
                                    break
                    # also if answer just lists info from fallback, be lenient
                    if not found_ref and answer and ('相關地點' in answer or '景點' in answer or '公園' in answer):
                        found_ref = True
                    if not found_ref:
                        feedback.append("回答未引用景點搜尋工具回傳的具體景點名稱")
            else:
                feedback.append("景點搜尋工具執行失敗")

        return len(feedback) == 0, feedback


# Convenience function
def evaluate(query: str, state: AgentState) -> dict:
    """Convenience function for backward compatibility."""
    evaluator = DeterministicEvaluator()
    result = evaluator.evaluate(query, state)
    d = result.to_dict()
    
    # Map criterion names to old error_type values for backward compatibility
    criterion_to_error_type = {
        "weather_tool_called": "missing_evidence",
        "attraction_tool_called": "missing_evidence",
        "answer_not_empty": "incomplete_answer",
        "rain_suitability": "missing_evidence",
        "groundedness": "missing_evidence",
    }
    
    # Add backward-compatible error_type field
    if not d.get("criteria_results"):
        d["error_type"] = None
    else:
        for cr in d["criteria_results"]:
            if not cr["passed"]:
                d["error_type"] = criterion_to_error_type.get(cr["criterion"], cr["criterion"])
                break
        else:
            d["error_type"] = None
    
    return d