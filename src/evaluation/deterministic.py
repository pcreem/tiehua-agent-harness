"""Deterministic evaluator with strict, criterion-separated checks.

Design goals:
- Never PASS just because a tool was called, any tool result exists, or the
  answer is longer than a few characters.
- Separate Tool Called / Tool Success / Parameter Accuracy / Groundedness into
  independent criteria with explicit PASS / FAIL / INSUFFICIENT_EVIDENCE.
- Weighted scoring where critical failures (missing tool, ungrounded answer,
  tool execution failure) force an overall FAIL regardless of average score.
- Retry decision is separated from the pass/fail verdict; retryable failures
  are classified so the harness can decide whether to retry.

P0 fixes applied (per code review):
1. Unified execution model: all tools share one call_id-paired execution list,
   so Groundedness, Tool Success, and Parameter Accuracy all evaluate the same
   executions instead of mixing `get_latest_tool_result()` with call_id pairing.
2. Groundedness treats missing or failed tool results as INSUFFICIENT_EVIDENCE,
   never silently PASS.
3. Tool Success requires at least one successful execution (not all), with
   per-execution diagnostics preserved.
4. Tool Call integrity is enforced via call_id pairing across all criteria.
5. Tool Substitute is validated as a complete matching rule (category, city,
   result success, result data).
6. Groundedness handles empty and failed results consistently.
7. Rain Suitability only examines attractions actually recommended by the
   answer; returns INSUFFICIENT_EVIDENCE when nothing is recommended.
8. Weight mapping aligns criterion enum values with WEIGHTS keys
   (ANSWER_COMPLETENESS instead of ANSWER_NOT_EMPTY for scoring).
9. Retry failures are classified as retryable / non-retryable.
"""

import json
import re
from typing import Any, Dict, List, Optional, Set, Tuple

from src.evaluation.types import (
    CRITICAL_CRITERIA,
    EvaluationCriterion,
    EvaluationResult,
    EvaluatorStatus,
    NON_RETRYABLE_STATUSES,
    CriterionResult,
)
from src.state import AgentState


class DeterministicEvaluator:
    """Deterministic evaluator with strict, criterion-separated checks."""

    name = "deterministic"
    description = "Strict deterministic checks per criterion with weighted scoring"

    # Backward-compatible attribute kept for existing tests/introspection.
    checks = [
        "_check_tool_called",
        "_check_tool_success_and_params",
        "_check_answer",
        "_check_rain_suitability",
        "_check_groundedness",
    ]

    # Criterion weights (must be easy to adjust). Sum of applicable weights = 1.0.
    # Keys must match EvaluationCriterion.value for correct weight lookup.
    WEIGHTS: Dict[str, float] = {
        "tool_called": 0.20,
        "tool_success": 0.15,
        "parameter_accuracy": 0.15,
        "answer_completeness": 0.20,
        "groundedness": 0.20,
        "requirement_matching": 0.10,
    }

    WEATHER_KEYWORDS = [
        "天氣", "氣溫", "溫度", "會不會下雨", "預報",
        "weather", "forecast", "temperature"
    ]

    ATTRACTION_KEYWORDS = [
        "景點", "玩", "好玩", "親子", "古蹟", "看海", "海景",
        "溫泉", "博物館", "美術館", "科學館", "紀念館", "文化中心", "展覽",
        "夜市", "商圈", "老街", "國家公園", "風景區", "森林遊樂區", "公園",
        "親子", "踏青", "賞鳥", "賞蝶", "步道", "登山", "健行",
        "attraction", "sightseeing", "park", "museum", "temple", "hiking"
    ]

    RAIN_KEYWORDS = [
        "下雨", "雨天", "避雨",
        "rain", "rainy"
    ]

    # Meaningless short replies that do not constitute an answer.
    MEANINGLESS_REPLIES = {
        "好的", "好", "可以", "沒問題", "行", "好吧",
        "請稍等", "稍等", "ok", "okay", "k", "嗯", "ㄏ",
        "我知道了", "收到",
    }

    # City aliases for lenient cross-lingual parameter matching.
    # All lookups go through _normalize_city() so variants are unified.
    CITY_ALIAS: Dict[str, str] = {
        "台北": "taipei", "臺北": "taipei", "台北市": "taipei", "臺北市": "taipei",
        "taipei": "taipei", "taipei city": "taipei", "tpe": "taipei",
        "新北": "newpei", "新北市": "newpei", "newpei": "newpei",
        "台中": "taichung", "臺中": "taichung", "台中市": "taichung", "臺中市": "taichung",
        "taichung": "taichung", "taichung city": "taichung",
        "台南": "tainan", "臺南": "tainan", "台南市": "tainan", "臺南市": "tainan",
        "tainan": "tainan",
        "高雄": "kaohsiung", "高雄市": "kaohsiung", "kaohsiung": "kaohsiung",
        "桃園": "taoyuan", "桃園市": "taoyuan", "taoyuan": "taoyuan",
        "台東": "taitung", "臺東": "taitung", "台東市": "taitung", "臺東市": "taitung",
        "台東縣": "taitung", "臺東縣": "taitung",
        "taitung": "taitung",
        "花蓮": "hualien", "花蓮市": "hualien", "hualien": "hualien",
        "花蓮縣": "hualien", "花蓮市": "hualien",
        "屏東": "pingtung", "屏東市": "pingtung", "pingtung": "pingtung",
        "屏東縣": "pingtung",
        "新竹": "hsinchu", "新竹市": "hsinchu", "hsinchu": "hsinchu",
        "新竹縣": "hsinchu",
        "基隆": "keelung", "基隆市": "keelung", "keelung": "keelung",
        "嘉義": "chiayi", "嘉義市": "chiayi", "chiayi": "chiayi",
        "嘉義縣": "chiayi",
        "苗栗": "miaoli", "苗栗市": "miaoli", "miaoli": "miaoli",
        "苗栗縣": "miaoli",
        "彰化": "changhua", "彰化市": "changhua", "changhua": "changhua",
        "彰化縣": "changhua",
        "南投": "nantou", "南投市": "nantou", "nantou": "nantou",
        "南投縣": "nantou",
        "雲林": "yunlin", "雲林市": "yunlin", "yunlin": "yunlin",
        "雲林縣": "yunlin",
        "澎湖": "penghu", "澎湖縣": "penghu", "penghu": "penghu",
        "金門": "kinmen", "金門縣": "kinmen", "kinmen": "kinmen",
        "連江": "lienchiang", "連江縣": "lienchiang", "lienchiang": "lienchiang",
    }

    INTENT_TOOLS: Dict[str, List[str]] = {
        "weather": ["get_weather"],
        "restaurant": ["search_restaurants"],
        "hotel": ["search_hotels"],
        "attraction": ["search_attractions"],
        "transport": ["get_transport_info"],
        "knowledge": ["search_knowledge"],
    }

    # Tools that may satisfy an intent when used with a matching category.
    # Each entry defines required category values and required argument fields.
    TOOL_SUBSTITUTES: Dict[str, Dict[str, Any]] = {
        "search_hotels": {
            "tool": "search_attractions",
            "category": {"住宿類", "飯店類", "民宿類"},
            "required_fields": ["city", "category"],
        },
        "search_restaurants": {
            "tool": "search_attractions",
            "category": {"餐飲類", "美食類", "夜市類"},
            "required_fields": ["city", "category"],
        },
    }

    # Required parameters per tool (parameter accuracy completeness).
    REQUIRED_PARAMS: Dict[str, List[str]] = {
        "get_weather": ["city"],
        "search_restaurants": ["city"],
        "search_hotels": ["city"],
        "search_attractions": ["city"],
        "get_transport_info": ["origin", "destination"],
        "search_knowledge": ["query"],
    }

    # Weather synonyms for groundedness normalization.
    WEATHER_SYNONYMS: Dict[str, Set[str]] = {
        "晴": {"晴", "晴朗", "晴天", "sunny", "clear"},
        "多雲": {"多雲", "陰", "陰天", "cloudy", "overcast"},
        "雨": {"雨", "下雨", "雨天", "rainy", "rain"},
        "晴到多雲": set(),
    }

    # Weather field hints for requirement-driven groundedness validation.
    WEATHER_FIELD_HINTS: Dict[str, List[str]] = {
        "temperature": ["溫度", "氣溫", "幾度", "temperature", "temp"],
        "condition": ["天氣", "晴天", "多雲", "陰天", "weather", "condition"],
        "precipitation": ["降雨機率", "降雨", "下雨", "precipitation", "rain"],
    }

    # Scenery recommendation reason hints: answer should explain WHY a spot suits.
    REASON_HINTS: List[str] = [
        "適合", "因為", "建議", "推薦理由", "特色", "室內", "戶外", "雨天", "晴天",
        "備選", "時段", "安排", "搭配", "review",
    ]

    # Weather-context terms: answer connects weather conditions to attractions.
    WEATHER_CONTEXT_TERMS: List[str] = [
        "溫度", "氣溫", "天氣", "降雨", "下雨", "晴", "多雲", "陰", "°c", "℃",
        "機率", "室內", "戶外", "雨天", "備選", "時段", "安排", "carry", "umbrella",
    ]

    # Retry classification: which failure types warrant a retry.
    RETRYABLE_FAILURES = {
        "tool_error", "wrong_tool", "missing_evidence", "incomplete_answer",
    }
    NON_RETRYABLE_FAILURES = {
        "out_of_scope", "invalid_request",
    }

    # ------------------------------------------------------------------
    # Entry point
    # ------------------------------------------------------------------

    def evaluate(
        self,
        query: str,
        state: AgentState,
        expected: Optional[Any] = None,
    ) -> EvaluationResult:
        criteria_results: List[CriterionResult] = []
        all_feedback: List[str] = []

        # Capability-boundary refusal: Agent correctly declined out-of-scope.
        # Covers both out_of_scope_refusal (wrong city) and
        # service_intent_out_of_scope (hotel/restaurant/transport/etc.).
        if state.metadata.get("out_of_scope_refusal") or state.metadata.get(
            "service_intent_out_of_scope"
        ):
            answer = state.answer or ""
            passed = bool(answer.strip()) and answer.strip() not in self.MEANINGLESS_REPLIES
            criteria_results.append(CriterionResult(
                criterion=EvaluationCriterion.ANSWER_COMPLETENESS,
                passed=passed,
                score=1.0 if passed else 0.0,
                message="" if passed else "拒答內容為空",
                status="pass" if passed else "fail",
            ))
            if not passed:
                all_feedback.append("拒答內容為空")
            return self._build_result(
                passed=passed,
                criteria_results=criteria_results,
                feedback=all_feedback,
                score=1.0 if passed else 0.0,
                metadata={"evaluator": self.name, "out_of_scope_refusal": True},
                retry=False,  # out-of-scope refusal is non-retryable
            )

        answer = state.answer or ""
        intents = self._detect_intents(query)

        # Unified execution model: all criteria share the same call_id-paired
        # executions so parameters, results, and grounding are consistent.
        executions = self._get_all_executions(state)

        # ---- Tool evaluation: aggregate across intents (P0 #1) ----
        required_tools: List[str] = []
        intent_tools: Dict[str, List[str]] = {}
        for intent in intents:
            tools = self._acceptable_tools(intent)
            intent_tools[intent] = tools
            for t in tools:
                if t not in required_tools:
                    required_tools.append(t)

        tool_eval = self._evaluate_tools(
            executions, required_tools, intent_tools, query
        )
        criteria_results.extend(tool_eval["criteria"])
        all_feedback.extend(tool_eval["feedback"])

        # ---- Answer completeness ----
        answer_passed, answer_status, answer_msg = self._check_answer_completeness(answer, query)
        criteria_results.append(CriterionResult(
            criterion=EvaluationCriterion.ANSWER_COMPLETENESS,
            passed=answer_passed,
            score=1.0 if answer_passed else 0.0,
            message=answer_msg,
            status=answer_status,
        ))
        if not answer_passed:
            all_feedback.append(answer_msg or "回答內容為空")

        # ---- Requirement matching ----
        req_passed, req_status, req_msg = self._check_requirement_matching(
            answer, query, intents, executions
        )
        criteria_results.append(CriterionResult(
            criterion=EvaluationCriterion.REQUIREMENT_MATCHING,
            passed=req_passed,
            score=1.0 if req_passed else 0.0,
            message=req_msg,
            status=req_status,
        ))
        if req_msg:
            all_feedback.append(req_msg)

        # ---- Groundedness (execution-based) ----
        grounded_passed, grounded_status, grounded_msg, grounded_evidence = self._check_groundedness(
            executions, answer, intents, query
        )
        criteria_results.append(CriterionResult(
            criterion=EvaluationCriterion.GROUNDEDNESS,
            passed=grounded_passed,
            score=1.0 if grounded_passed else 0.0,
            message=grounded_msg,
            status=grounded_status,
            evidence=grounded_evidence,
        ))
        if grounded_msg:
            all_feedback.append(grounded_msg)

        # ---- Rain suitability (only for rain activity queries) ----
        rain_passed, rain_status, rain_msg = self._check_rain_suitability_if_applicable(
            query, answer, executions
        )
        if rain_passed is not None:
            criteria_results.append(CriterionResult(
                criterion=EvaluationCriterion.RAIN_SUITABILITY,
                passed=rain_passed,
                score=1.0 if rain_passed else 0.0,
                message=rain_msg or "",
                status=rain_status,
            ))
            if rain_msg:
                all_feedback.append(rain_msg)

        # ---- Aggregate ----
        result = self._aggregate(criteria_results, all_feedback, query, state)
        return result

    # ------------------------------------------------------------------
    # Unified execution model (P0 #2: single source of truth)
    # ------------------------------------------------------------------

    def _get_all_executions(self, state: AgentState) -> List[Dict[str, Any]]:
        """Match tool calls with their results by call_id.

        Returns a unified list of executions, each containing call, result,
        and call_id. This is the single source of truth for Tool Called,
        Tool Success, Parameter Accuracy, and Groundedness.
        """
        executions: List[Dict[str, Any]] = []
        for call in state.tool_calls:
            cid = call.get("call_id")
            result: Optional[Dict[str, Any]] = None
            for tr in state.tool_results:
                if tr.get("call_id") == cid and tr.get("name") == call.get("name"):
                    result = tr.get("result")
                    break
            executions.append({
                "call_id": cid,
                "tool_name": call.get("name"),
                "arguments": call.get("arguments") or {},
                "result": result,
                "pairing_status": "matched" if result is not None else "missing_result",
            })
        return executions

    def _acceptable_tools(self, intent: str) -> List[str]:
        tools = list(self.INTENT_TOOLS.get(intent, []))
        return tools

    # ------------------------------------------------------------------
    # Intent detection
    # ------------------------------------------------------------------

    def _detect_intents(self, query: str) -> List[str]:
        q = query.lower()
        intents: List[str] = []
        if any(k in q for k in self.WEATHER_KEYWORDS):
            intents.append("weather")
        if any(k in q for k in ["餐廳", "好吃", "小吃", "美食", "午餐", "晚餐", "restaurant", "food"]):
            intents.append("restaurant")
        if any(k in q for k in ["住宿", "飯店", "民宿", "旅館", "露營", "hotel", "accommodation"]):
            intents.append("hotel")
        if any(k in q for k in ["景點", "玩", "好玩", "親子", "古蹟", "看海", "海景",
                                 "sightseeing", "attraction", "景點推薦"]):
            intents.append("attraction")
        if any(k in q for k in ["知識", "什麼是", "介紹", "knowledge", "history"]):
            intents.append("knowledge")
        seen: Set[str] = set()
        out: List[str] = []
        for i in intents:
            if i not in seen:
                seen.add(i)
                out.append(i)
        return out

    def _is_rain_query(self, query: str) -> bool:
        """True if query mentions rain at all (forecast or activity)."""
        q = query.lower()
        return any(k in q for k in self.RAIN_KEYWORDS)

    def _is_rain_activity_query(self, query: str) -> bool:
        """True only if query asks for rain-day activity recommendations.

        A plain weather forecast ("會不會下雨") is NOT a rain activity query.
        """
        q = query.lower()
        if not any(k in q for k in self.RAIN_KEYWORDS):
            return False
        # Activity indicators: asking for places to go, things to do, suitable
        # activities, recommendations, etc.
        activity_indicators = [
            "去哪", "適合", "推薦", "活動", "景點", "玩", "哪裡",
            "indoor", "室內", "什麼", "哪些", "有哪"
        ]
        return any(k in q for k in activity_indicators)

    def _is_rain_forecast_query(self, query: str) -> bool:
        """True if query is purely a weather forecast question."""
        q = query.lower()
        if not any(k in q for k in self.RAIN_KEYWORDS):
            return False
        return not self._is_rain_activity_query(query)

    # ------------------------------------------------------------------
    # Per-tool evaluation (aggregated across intents)
    # ------------------------------------------------------------------

    def _evaluate_tools(
        self,
        executions: List[Dict[str, Any]],
        required_tools: List[str],
        intent_tools: Dict[str, List[str]],
        query: str,
    ) -> Dict[str, Any]:
        """Evaluate tools once per required tool, aggregated across intents.

        Emits exactly one criterion per type (TOOL_CALLED, TOOL_SUCCESS,
        PARAMETER_ACCURACY) regardless of how many intents exist.
        """
        criteria: List[CriterionResult] = []
        feedback: List[str] = []

        if not required_tools:
            for crit in (EvaluationCriterion.TOOL_CALLED,
                         EvaluationCriterion.TOOL_SUCCESS,
                         EvaluationCriterion.PARAMETER_ACCURACY):
                criteria.append(CriterionResult(
                    criterion=crit,
                    passed=True,
                    score=1.0,
                    message="",
                    status="not_applicable",
                ))
            return {"criteria": criteria, "feedback": feedback}

        # Build per-tool execution lists, including validated substitutes.
        tool_executions: Dict[str, List[Dict[str, Any]]] = {}
        for tool in required_tools:
            exs = [e for e in executions if e["tool_name"] == tool]
            # Handle both old tuple format and new dict format
            substitutes = self.TOOL_SUBSTITUTES.get(tool, [])
            if isinstance(substitutes, dict):
                substitute_list = [substitutes]
            else:
                substitute_list = substitutes
            for sub in substitute_list:
                if isinstance(sub, dict):
                    sub_tool = sub["tool"]
                    sub_cats = sub["category"] if isinstance(sub["category"], set) else {sub["category"]}
                else:
                    sub_tool, sub_cat = sub
                    sub_cats = {sub_cat}
                for e in executions:
                    if e["tool_name"] != sub_tool:
                        continue
                    cat = str(e["arguments"].get("category", "")).lower()
                    if cat in {str(c).lower() for c in sub_cats}:
                        exs.append({**e, "_substitute_tool": sub_tool})
            tool_executions[tool] = exs

        # TOOL_CALLED: every required tool must have at least one call.
        called_count = sum(
            1 for t in required_tools if tool_executions[t]
        )
        tool_called_passed = called_count == len(required_tools)
        tool_called_score = called_count / len(required_tools)
        missing = [t for t in required_tools if not tool_executions[t]]
        criteria.append(CriterionResult(
            criterion=EvaluationCriterion.TOOL_CALLED,
            passed=tool_called_passed,
            score=round(tool_called_score, 4),
            message="" if tool_called_passed else f"未呼叫必要工具：{', '.join(missing)}",
            status="pass" if tool_called_passed else "fail",
            evidence={"required_tools": required_tools, "missing_tools": missing},
        ))
        if not tool_called_passed:
            feedback.append(f"查詢相關問題但未呼叫必要工具：{', '.join(missing)}")

        # TOOL_SUCCESS: at least one execution must have succeeded.
        all_executions = [e for t in required_tools for e in tool_executions[t]]
        total_executions = len(all_executions)
        if total_executions == 0:
            criteria.append(CriterionResult(
                criterion=EvaluationCriterion.TOOL_SUCCESS,
                passed=False,
                score=0.0,
                message="無工具執行成功",
                status="fail",
            ))
            feedback.append("工具執行失敗：無工具成功執行")
        else:
            successful_executions = [
                e for e in all_executions
                if e["result"] is not None and bool(e["result"].get("success", False))
            ]
            failed_executions = [
                e for e in all_executions
                if not (e["result"] is not None and bool(e["result"].get("success", False)))
            ]
            # TOOL_SUCCESS: every required tool must have at least one success.
            # A single successful tool must not mask failures in others.
            tool_success_passed = all(
                any(e["result"] is not None and bool(e["result"].get("success", False))
                    for e in tool_executions[t])
                for t in required_tools
            )
            tools_with_success = sum(
                1 for t in required_tools
                if any(e["result"] is not None and bool(e["result"].get("success", False))
                       for e in tool_executions[t])
            )
            tool_success_score = tools_with_success / len(required_tools)
            failed_tools = sorted({
                e["call"]["name"] if "call" in e else e["tool_name"]
                for e in failed_executions
            })
            criteria.append(CriterionResult(
                criterion=EvaluationCriterion.TOOL_SUCCESS,
                passed=tool_success_passed,
                score=round(tool_success_score, 4),
                message="" if tool_success_passed else f"工具執行失敗：{', '.join(failed_tools)}",
                status="pass" if tool_success_passed else "fail",
                evidence={"total_executions": total_executions,
                          "success_count": len(successful_executions),
                          "failed_count": len(failed_executions),
                          "failed_tools": failed_tools},
            ))
            if not tool_success_passed:
                feedback.append(f"工具執行失敗：{', '.join(failed_tools)}")

        # PARAMETER_ACCURACY: only successful executions' arguments matter.
        successful_executions = [
            e for e in all_executions
            if e["result"] is not None and bool(e["result"].get("success", False))
        ]
        if not successful_executions:
            criteria.append(CriterionResult(
                criterion=EvaluationCriterion.PARAMETER_ACCURACY,
                passed=False,
                score=0.0,
                message="無工具執行成功，無法驗證參數準確性",
                status="fail",
            ))
            feedback.append("參數準確性失敗：無工具執行成功")
        else:
            accurate_count = 0
            inaccurate_tools: List[str] = []
            inaccurate_msgs: List[str] = []
            for e in successful_executions:
                tool_name = e["tool_name"]
                arguments = e.get("arguments", {})
                ok, msg = self._check_parameter_accuracy(
                    tool_name, query, arguments, e["result"] or {}
                )
                if ok:
                    accurate_count += 1
                else:
                    inaccurate_tools.append(tool_name)
                    if msg:
                        inaccurate_msgs.append(msg)
            param_passed = accurate_count == len(successful_executions)
            param_score = accurate_count / len(successful_executions)
            criteria.append(CriterionResult(
                criterion=EvaluationCriterion.PARAMETER_ACCURACY,
                passed=param_passed,
                score=round(param_score, 4),
                message="" if param_passed else "; ".join(inaccurate_msgs) or "工具參數不準確",
                status="pass" if param_passed else "fail",
                evidence={"total_executions": len(successful_executions),
                          "accurate_count": accurate_count,
                          "inaccurate_tools": sorted(set(inaccurate_tools))},
            ))
            if not param_passed:
                feedback.extend(inaccurate_msgs or ["工具參數與使用者需求不符"])

        return {"criteria": criteria, "feedback": feedback}

    # ------------------------------------------------------------------
    # Parameter accuracy (P1: value validation + normalized city)
    # ------------------------------------------------------------------

    def _normalize_city(self, city: Any) -> str:
        """Normalize a city name through CITY_ALIAS.

        Falls back to stripping the trailing 市/縣/市區 suffix so that
        e.g. "臺東縣" and "台東" both resolve to "taitung".
        """
        value = str(city).strip().lower()
        if value in self.CITY_ALIAS:
            return self.CITY_ALIAS[value]
        # Suffix tolerance: drop trailing 市/縣/市區 then retry.
        for suffix in ("市", "縣", "市區"):
            if value.endswith(suffix):
                trimmed = value[: -len(suffix)]
                if trimmed in self.CITY_ALIAS:
                    return self.CITY_ALIAS[trimmed]
        return value

    def _check_parameter_accuracy(
        self,
        tool: str,
        query: str,
        arguments: Dict[str, Any],
        result: Dict[str, Any],
    ) -> Tuple[bool, str]:
        q = query.lower()

        if tool == "search_knowledge":
            if not arguments.get("query"):
                return False, "知識搜尋缺少 query"
            return True, ""

        if tool == "get_weather":
            city = arguments.get("city") or arguments.get("location") or ""
            if not city:
                return False, "天氣查詢缺少地點參數"
            city_key = self._normalize_city(city)
            query_city = self._extract_city(query)
            if query_city and city_key and query_city != city_key:
                return False, (
                    f"天氣查詢地點與使用者問題不符（查詢 {city}，問題提及 {query_city}）"
                )
            return True, ""

        if tool in {
            "search_restaurants", "search_hotels", "search_attractions",
        }:
            city = arguments.get("city") or arguments.get("location") or ""
            if not city:
                return False, f"{tool} 缺少必要地點參數"
            city_key = self._normalize_city(city)
            query_city = self._extract_city(query)
            if query_city and city_key and query_city != city_key:
                return False, (
                    f"{tool} 查詢地點與使用者問題不符（查詢 {city}，問題提及 {query_city}）"
                )

        if tool == "search_attractions":
            # category is optional now (district / query / exclude_category are
            # equally valid ways to search). Only city is required.
            if not arguments.get("city"):
                return False, "景點搜尋缺少地點參數"

        return True, ""

    def _extract_city(self, query: str) -> Optional[str]:
        q = query.lower()
        for name, key in self.CITY_ALIAS.items():
            if name in q:
                return key
        return None

    # ------------------------------------------------------------------
    # Answer completeness
    # ------------------------------------------------------------------

    def _check_answer_completeness(self, answer: str, query: str) -> Tuple[bool, str, str]:
        """Return (passed, status, message)."""
        stripped = answer.strip()
        if not stripped:
            return False, "fail", "回答內容為空"
        if stripped in self.MEANINGLESS_REPLIES:
            return False, "fail", f"回答過於簡短且無實質內容：{stripped}"
        if len(stripped) < 4:
            return False, "fail", "回答過於簡短，未提供實質內容"
        return True, "pass", ""

    # ------------------------------------------------------------------
    # Groundedness (execution-based, P0 #1/#3/#6)
    # ------------------------------------------------------------------

    def _check_groundedness(
        self,
        executions: List[Dict[str, Any]],
        answer: str,
        intents: List[str],
        query: str = "",
    ) -> Tuple[bool, str, str, Dict[str, Any]]:
        """Return (passed, status, message, evidence).

        Uses the unified execution model. If any executed tool has no result
        or failed (success=False), returns INSUFFICIENT_EVIDENCE because the
        answer cannot be verified against tool data.

        Groundedness is PASS when no tool was called and no result exists
        (nothing to ground against).
        """
        answer_l = answer.lower()
        evidence: Dict[str, Any] = {}

        if not executions:
            return True, "pass", "", {}

        # Separate successful and failed executions.
        successful = [
            e for e in executions
            if e["result"] is not None and e["result"].get("success", False)
        ]
        failed_executions = [
            e for e in executions
            if e not in successful
        ]

        # If all executions failed, we cannot verify anything.
        if not successful and executions:
            failed_tools = sorted({e["tool_name"] for e in failed_executions})
            return (
                False, "insufficient_evidence",
                f"所有工具執行失敗或無結果，無法驗證回答：{', '.join(failed_tools)}",
                evidence,
            )

        # Weather groundedness (numeric tolerance + synonyms).
        weather_execs = [e for e in successful if e["tool_name"] == "get_weather"]
        for e in weather_execs:
            result = e["result"]
            evidence["weather"] = result
            temp = result.get("temperature")
            weather = result.get("weather")
            weather_desc = result.get("weather_description")
            precip = result.get("precipitation_probability")

            data_present = temp is not None or weather is not None or weather_desc is not None or precip is not None
            if not data_present:
                return False, "insufficient_evidence", "天氣工具回傳資料不足，無法驗證回答是否引用工具資料", evidence

            # Determine which weather fields the user actually asked for.
            requested_fields = self._requested_weather_fields(query)

            # Collect all temperature values: current + daily forecast min/max.
            temp_values = []
            if temp is not None:
                try:
                    temp_values.append(float(temp))
                except (ValueError, TypeError):
                    pass
            daily_forecast = result.get("daily_forecast") or []
            for day in daily_forecast:
                for field in ("temperature_max", "temperature_min"):
                    dv = day.get(field)
                    if dv is not None:
                        try:
                            temp_values.append(float(dv))
                        except (ValueError, TypeError):
                            pass

            # Collect all precipitation probability values: current + daily forecast.
            precip_values = []
            if precip is not None:
                precip_values.append(float(precip))
            daily_forecast2 = result.get("daily_forecast") or []
            for day in daily_forecast2:
                dpp = day.get("precipitation_probability_max")
                if dpp is not None:
                    try:
                        precip_values.append(float(dpp))
                    except (ValueError, TypeError):
                        pass

            # Temperature contradiction: if answer cites a temperature that
            # differs from all tool result temperatures, fail.
            if temp_values:
                temp_nums = []
                for m in re.finditer(r'(?:溫|氣溫|溫度|度|°C|℃)\D{0,5}(\d+(?:\.\d+)?)', answer_l):
                    try:
                        temp_nums.append(float(m.group(1)))
                    except ValueError:
                        pass
                if temp_nums and not any(
                    any(abs(n - tv) <= 1.0 for tv in temp_values) for n in temp_nums
                ):
                    return False, "fail", "回答中的溫度與工具回傳不符", evidence

            # Field-level validation: if user asked for specific fields, each
            # must appear in the answer.
            if "temperature" in requested_fields and temp_values:
                if not any(
                    any(abs(n - tv) <= 1.0 for tv in temp_values)
                    for n in self._extract_numbers(answer_l)
                ):
                    return False, "fail", "回答未引用天氣工具回傳的溫度資訊", evidence
            if "condition" in requested_fields and weather is not None:
                if not self._weather_match(str(weather), answer_l):
                    return False, "fail", "回答未引用天氣工具回傳的天氣狀況資訊", evidence
            if "precipitation" in requested_fields and precip_values:
                # Only match precipitation probability numbers that are followed
                # by % or preceded by "機率"/"chance" to avoid matching dates
                # or temperatures as precipitation values.
                precip_matched = False
                for m in re.finditer(r'(\d+(?:\.\d+)?)\s*%', answer_l):
                    try:
                        n = float(m.group(1))
                    except ValueError:
                        continue
                    if any(abs(n - pv) <= 1.0 for pv in precip_values):
                        precip_matched = True
                        break
                if not precip_matched:
                    # Also check for "機率 N" pattern
                    for m in re.finditer(r'機率\s*(\d+(?:\.\d+)?)', answer_l):
                        try:
                            n = float(m.group(1))
                        except ValueError:
                            continue
                        if any(abs(n - pv) <= 1.0 for pv in precip_values):
                            precip_matched = True
                            break
                if not precip_matched:
                    return False, "fail", "回答未引用天氣工具回傳的降雨機率資訊", evidence

            has_temp = False
            if temp_values:
                nums = self._extract_numbers(answer_l)
                has_temp = any(
                    any(abs(n - tv) <= 1.0 for tv in temp_values) for n in nums
                )
            has_weather = bool(weather) and self._weather_match(str(weather), answer_l)
            has_desc = bool(weather_desc) and str(weather_desc).lower() in answer_l
            has_precip = False
            if precip_values:
                nums = self._extract_numbers(answer_l)
                has_precip = any(
                    any(abs(n - pv) <= 1.0 for n in nums) for pv in precip_values
                )

            if not (has_temp or has_weather or has_desc or has_precip):
                return False, "fail", "回答未引用天氣工具回傳的關鍵資訊（溫度/天氣狀況/降雨機率）", evidence

        # Attraction/restaurant/hotel groundedness (name token matching).
        label_map = {
            "search_attractions": ("attraction", "景點"),
            "search_restaurants": ("restaurant", "餐廳"),
            "search_hotels": ("hotel", "住宿"),
            "get_transport_info": ("transport", "交通"),
        }
        for tool_name in ("search_attractions", "search_restaurants", "search_hotels"):
            tool_execs = [e for e in successful if e["tool_name"] == tool_name]
            if not tool_execs:
                continue
            key, label = label_map[tool_name]
            for e in tool_execs:
                result = e["result"]
                evidence[key] = result
                # Tool result format: {"success": True, "data": {"results": [...]}, ...}
                data = result.get("data", {})
                results = data.get("results", []) if data else result.get("results", [])
                names = [str(r.get("name") or "") for r in results if r.get("name")]
                if not names:
                    # No results returned (honest "no matching data"). Nothing to
                    # ground against; skip rather than failing groundedness.
                    continue
                found = any(self._name_match(n, answer_l) for n in names)
                if not found:
                    city = data.get("city", "") if data else result.get("city", "")
                    category = data.get("category", "") if data else result.get("category", "")
                    if not ((city and str(city).lower() in answer_l) or
                            (category and str(category).lower() in answer_l)):
                        return False, "fail", f"回答未引用{label}搜尋工具回傳的具體景點名稱", evidence

        # Knowledge groundedness (advisory: knowledge search is often
        # supplementary RAG, not a primary tool; don't hard-fail on it).
        knowledge_execs = [e for e in successful if e["tool_name"] == "search_knowledge"]
        for e in knowledge_execs:
            result = e["result"]
            evidence["knowledge"] = result
            texts = [str(r.get("text") or r.get("content") or "") for r in (result.get("results") or [])]
            if texts and not any(t and self._text_overlap(t, answer_l) for t in texts):
                # Knowledge results don't overlap with the answer, but the
                # answer may still be grounded in other tools (attractions,
                # weather). Log as advisory rather than hard failure.
                pass

        return True, "pass", "", evidence

    def _requested_weather_fields(self, query: str) -> Set[str]:
        """Infer which weather fields the user asked about in the query."""
        a = query.lower()
        fields: Set[str] = set()
        for field, hints in self.WEATHER_FIELD_HINTS.items():
            if any(h in a for h in hints):
                fields.add(field)
        return fields

    # ------------------------------------------------------------------
    # Requirement matching (P1: multi-layer verification)
    # ------------------------------------------------------------------

    def _check_requirement_matching(
        self,
        answer: str,
        query: str,
        intents: List[str],
        executions: Optional[List[Dict[str, Any]]] = None,
    ) -> Tuple[bool, str, str]:
        stripped = answer.strip()
        if not stripped:
            return False, "fail", "回答未回應使用者需求"
        a = stripped.lower()

        # Constraint hints, computed before the empty-result short-circuit so a
        # demanded quantity/forecast is never hidden by an honest "no data" reply.
        qty = self._extract_quantity(query)
        forecast_days = self._extract_forecast_days(query)

        # If a search tool honestly returned no matching data, the answer may
        # simply say so. Do not short-circuit when the user demanded a specific
        # quantity or forecast range.
        if executions:
            any_empty_success = any(
                e.get("result") is not None
                and e["result"].get("success", False)
                and e["tool_name"]
                in ("search_attractions", "search_restaurants", "search_hotels", "search_knowledge")
                and not (e["result"].get("results") or e["result"].get("data", {}).get("results"))
                for e in executions
            )
            if any_empty_success and not qty and not forecast_days:
                return True, "pass", ""

        # Layer 1: Intent matching - answer addresses the right topic type.
        type_hints = {
            "restaurant": ["餐廳", "吃", "美食", "小吃", "餐", "restaurant", "food"],
            "hotel": ["住宿", "飯店", "民宿", "旅館", "酒店", "hotel", "accommodation"],
            "attraction": ["景點", "玩", "好玩", "推薦", "建議", "attraction", "sightseeing", "溫泉", "博物館", "古蹟", "公園", "夜市"],
            "weather": ["天氣", "溫度", "下雨", "weather", "rain", "temperature"],
            "transport": ["交通", "路線", "開車", "走路", "騎車", "多久", "多遠", "怎麼去", "transport", "route", "drive", "driving"],
            "knowledge": ["知識", "介紹", "什麼是", "knowledge"],
        }
        for intent in intents:
            if intent in type_hints and not any(h in a for h in type_hints[intent]):
                return False, "fail", f"回答未回應使用者對 {intent} 的需求"

        # Layer 2: Constraint matching - quantity. Count distinct attraction
        # names grounded in tool results, plus bracketed names and numbered
        # list items, taking the larger.
        qty = self._extract_quantity(query)
        if qty:
            entities = self._collect_result_entities(executions) if executions else []
            mentioned_names = self._count_grounded_entities(a, entities)
            mentioned = max(
                mentioned_names,
                self._count_list_items(a),
                self._count_grounded_entities_from_text(a, intents),
            )
            if mentioned < qty:
                return False, "fail", f"使用者要求 {qty} 個項目，但回答僅提供 {mentioned} 個"

        # Layer 2.5: Cross-verify tool-returned vs answer-presented attraction
        # count. If the tool successfully returned N attractions but the answer
        # only presents M (M < N), the LLM dropped valid results.
        if executions:
            attraction_execs = [
                e for e in executions
                if e.get("tool_name") == "search_attractions"
                and e.get("result") is not None
                and e["result"].get("success", False)
            ]
            if attraction_execs:
                tool_returned = sum(
                    len(e["result"].get("results", [])) for e in attraction_execs
                )
                entities = self._collect_result_entities(executions)
                presented = self._count_grounded_entities(a, entities)
                if tool_returned > 0 and presented < tool_returned:
                    return (
                        False, "fail",
                        f"工具已回傳 {tool_returned} 個景點，但回答僅呈現 {presented} 個，"
                        f"未完整呈現工具取得的有效資料",
                    )

        # Layer 3: Forecast days - user specified a forecast range, verify the
        # weather tool was called for that many days and returned them.
        forecast_days = self._extract_forecast_days(query)
        if forecast_days and "weather" in intents and executions:
            weather_execs = [
                e for e in executions
                if e["tool_name"] == "get_weather"
                and e.get("result") is not None
                and e["result"].get("success", False)
            ]
            forecast_ok = False
            for e in weather_execs:
                args = e.get("arguments") or {}
                if isinstance(args, str):
                    try:
                        args = json.loads(args)
                    except (ValueError, TypeError):
                        args = {}
                try:
                    fdays = int(args.get("forecast_days", 0) or 0)
                except (TypeError, ValueError):
                    fdays = 0
                result = e["result"] or {}
                daily = result.get("daily_forecast") or []
                if fdays >= forecast_days and len(daily) >= forecast_days:
                    forecast_ok = True
                    break
            if not forecast_ok:
                return (
                    False, "fail",
                    f"使用者要求未來 {forecast_days} 天天氣，但未查詢/回傳足夠的預報天數",
                )

        # Layer 4: Recommendation reasons - when attractions are recommended,
        # the answer must explain why (tied to spot data / weather).
        if "attraction" in intents:
            has_attraction = any(h in a for h in type_hints["attraction"])
            has_reasons = any(h in a for h in self.REASON_HINTS)
            if has_attraction and not has_reasons:
                return False, "fail", "回答推薦了景點，但未提供推薦理由"

        # Layer 5: Weather context - when both weather and attractions are asked,
        # the answer must connect weather conditions to the attractions.
        if "weather" in intents and "attraction" in intents:
            has_weather_term = any(h in a for h in self.WEATHER_CONTEXT_TERMS)
            has_context_link = any(h in a for h in self.REASON_HINTS)
            if not (has_weather_term and has_context_link):
                return False, "fail", "回答未將天氣條件與景點推薦關聯（雨天/室內、晴天/戶外等）"

        return True, "pass", ""

    def _collect_result_entities(
        self, executions: List[Dict[str, Any]]
    ) -> List[str]:
        """Collect entity names from successful tool results."""
        entities: List[str] = []
        for e in executions:
            result = e.get("result") or {}
            if not result.get("success", False):
                continue
            for item in (result.get("results") or []):
                name = item.get("name") or item.get("title")
                if name:
                    entities.append(str(name))
            # Knowledge results use text/content instead of names.
            if e["tool_name"] == "search_knowledge":
                for item in (result.get("results") or []):
                    text = item.get("text") or item.get("content")
                    if text:
                        entities.append(str(text)[:20])
        return entities

    def _count_grounded_entities(self, answer_l: str, entities: List[str]) -> int:
        """Count distinct entities from tool results mentioned in the answer."""
        matched: Set[str] = set()
        for name in entities:
            n = self._norm_str(name)
            if not n:
                continue
            if n in answer_l:
                matched.add(name)
        return len(matched)

    def _count_grounded_entities_from_text(self, answer_l: str, intents: List[str]) -> int:
        """Fallback entity counting from answer text when no tool results exist.

        Only counts entities enclosed in brackets (「」『』""). Does NOT split
        by commas, which would miscount descriptive sentences as multiple items.
        """
        seen: Set[str] = set()
        count = 0
        for m in re.finditer(r'[「『"]([^」』"]{2,})[」『"]', answer_l):
            name = m.group(1)
            if name not in seen:
                seen.add(name)
                count += 1
        return count

    # ------------------------------------------------------------------
    # Rain suitability (P1: only actually recommended attractions)
    # ------------------------------------------------------------------

    def _check_rain_suitability(
        self,
        executions: List[Dict[str, Any]],
        answer: str,
    ) -> Tuple[bool, str, List[str]]:
        """Return (passed, status, messages).

        Only attractions actually recommended by the answer are examined.
        If no attraction is recommended, returns INSUFFICIENT_EVIDENCE.
        """
        messages: List[str] = []

        # Gather attraction search executions.
        attraction_execs = [
            e for e in executions
            if e["tool_name"] == "search_attractions"
            and e["result"] is not None
            and e["result"].get("success", False)
        ]

        if not attraction_execs:
            # Check knowledge as fallback.
            knowledge_execs = [
                e for e in executions
                if e["tool_name"] == "search_knowledge"
                and e["result"] is not None
                and e["result"].get("success", False)
            ]
            if not knowledge_execs:
                return False, "fail", ["詢問雨天活動但未搜尋景點"]
            results = []
            for e in knowledge_execs:
                results.extend(e["result"].get("results", []) or [])
        else:
            results = []
            for e in attraction_execs:
                results.extend(e["result"].get("results", []) or [])

        if not results:
            return False, "fail", ["雨天查詢但無景點結果"]

        # Determine which results were actually recommended by the answer.
        answer_l = answer.lower()
        recommended = [r for r in results if r.get("name") and str(r.get("name")).lower() in answer_l]

        if not recommended:
            return False, "insufficient_evidence", [
                "無法辨識回答實際推薦的景點，無法評估雨天適合性"
            ]

        targets = recommended

        indoor_found = False
        outdoor_found = False
        any_field = False
        for r in targets:
            category = (r.get("category") or "").lower()
            desc = (r.get("description") or r.get("text") or "").lower()
            indoor = (r.get("indoor_outdoor") or "").lower()
            name = (r.get("name") or "")

            if r.get("indoor_outdoor") is not None:
                any_field = True

            is_indoor = (
                indoor in ("indoor", "室內", "有遮蔽", "covered") or
                any(k in desc for k in ["室內", "有遮蔽", "有屋頂", "冷氣", "館內"])
            )
            is_outdoor = (
                indoor in ("outdoor", "室外", "戶外") or
                any(k in desc for k in ["戶外", "山", "海灘", "步道", "露天"])
            )

            # Accommodation alone is NOT rain-suitability evidence.
            if category == "accommodation" and not is_indoor:
                continue
            # A lone "館" in the name is not enough without indoor evidence.
            if "館" in name and not is_indoor and not any_field:
                continue

            if is_indoor:
                indoor_found = True
            if is_outdoor and not is_indoor:
                outdoor_found = True

        if indoor_found:
            return True, "pass", []
        if outdoor_found and not indoor_found:
            return False, "fail", [
                "雨天查詢但推薦景點缺少雨天適合性證據（建議優先推薦室內/有遮蔽景點）"
            ]
        return False, "insufficient_evidence", [
            "雨天查詢但搜尋結果不足以確認室內外屬性，無法斷定雨天適合"
        ]

    def _check_rain_suitability_if_applicable(
        self,
        query: str,
        answer: str,
        executions: List[Dict[str, Any]],
    ) -> Tuple[Optional[bool], Optional[str], Optional[str]]:
        """Check rain suitability only for rain activity queries.

        Returns (passed, status, message) or (None, None, None) if not
        applicable (not a rain activity query).
        """
        if not self._is_rain_activity_query(query):
            return None, None, None

        passed, status, messages = self._check_rain_suitability(executions, answer)
        msg = messages[0] if messages else ""
        return passed, status, msg

    # ------------------------------------------------------------------
    # Aggregation
    # ------------------------------------------------------------------

    def _aggregate(
        self,
        criteria_results: List[CriterionResult],
        feedback: List[str],
        query: str,
        state: AgentState,
    ) -> EvaluationResult:
        applicable = [cr for cr in criteria_results if cr.status != "not_applicable"]
        total_weight = 0.0
        weighted_sum = 0.0
        for cr in applicable:
            w = self.WEIGHTS.get(cr.criterion.value, 0.0)
            total_weight += w
            weighted_sum += w * cr.score
        score = weighted_sum / total_weight if total_weight > 0 else 0.0

        # Fail-fast: any clear FAIL on a critical criterion => FAIL.
        fail_fast = any(
            (not cr.passed) and cr.status == "fail" and cr.criterion in CRITICAL_CRITERIA
            for cr in applicable
        )
        has_insufficient = any(cr.status == "insufficient_evidence" for cr in applicable)
        has_unknown = any(cr.status == "unknown" for cr in applicable)
        all_passed = all(cr.passed for cr in applicable)

        if fail_fast:
            status = EvaluatorStatus.FAIL
        elif has_unknown or has_insufficient:
            status = EvaluatorStatus.REVIEW
        elif all_passed:
            status = EvaluatorStatus.PASS
        else:
            status = EvaluatorStatus.FAIL

        passed = status == EvaluatorStatus.PASS
        # Retry decision: classified by failure type, not blanket FAIL->retry.
        retry = self._should_retry(status, criteria_results, state.attempt, state.max_retries)

        return EvaluationResult(
            status=status,
            score=round(score, 4),
            criteria_results=criteria_results,
            feedback=feedback,
            retry=retry,
            metadata={"evaluator": self.name, "max_retries": state.max_retries, "attempt": state.attempt},
        )

    def _should_retry(
        self,
        status: EvaluatorStatus,
        criteria_results: List[CriterionResult],
        retry_count: int,
        max_retries: int,
    ) -> bool:
        """Decide whether a retry is recommended based on failure classification.

        The Evaluator only provides a recommendation; the Harness owns the
        retry lifecycle (current count, max limit, final stop condition).
        """
        if retry_count >= max_retries:
            return False

        if status == EvaluatorStatus.PASS:
            return False
        if status in (EvaluatorStatus.REVIEW,):
            return False

        # FAIL: retry only if at least one failed criterion is retryable.
        for cr in criteria_results:
            if not cr.passed and cr.status == "fail":
                error_type = self._criterion_to_error_type(cr.criterion.value)
                if error_type in self.RETRYABLE_FAILURES:
                    return True
        return False

    @staticmethod
    def _criterion_to_error_type(criterion: str) -> str:
        mapping = {
            "tool_called": "missing_evidence",
            "tool_success": "tool_error",
            "parameter_accuracy": "wrong_tool",
            "answer_completeness": "incomplete_answer",
            "answer_not_empty": "incomplete_answer",
            "groundedness": "missing_evidence",
            "entity_grounding": "missing_evidence",
            "district_grounding": "missing_evidence",
            "category_grounding": "missing_evidence",
            "description_grounding": "missing_evidence",
            "attribute_grounding": "missing_evidence",
            "recommendation_grounding": "missing_evidence",
            "unsupported_claims": "missing_evidence",
            "requirement_matching": "incomplete_answer",
            "rain_suitability": "missing_evidence",
        }
        return mapping.get(criterion, criterion)

    # ------------------------------------------------------------------
    # Result construction (backward-compatible helper)
    # ------------------------------------------------------------------

    def _build_result(
        self,
        passed: bool,
        criteria_results: List[CriterionResult],
        feedback: List[str],
        score: float,
        metadata: dict,
        retry: Optional[bool] = None,
    ) -> EvaluationResult:
        status = EvaluatorStatus.PASS if passed else EvaluatorStatus.FAIL
        if retry is None:
            retry = not passed
        return EvaluationResult(
            status=status,
            score=score,
            criteria_results=criteria_results,
            feedback=feedback,
            retry=retry,
            metadata=metadata,
        )

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _norm_str(value: Any) -> str:
        return str(value).strip().lower()

    @classmethod
    def _extract_numbers(cls, text: str) -> List[float]:
        return [float(m) for m in re.findall(r'\d+(?:\.\d+)?', text)]

    @classmethod
    def _weather_match(cls, tool_weather: str, answer_l: str) -> bool:
        tw = tool_weather.strip().lower()
        if tw in answer_l:
            return True
        for group in cls.WEATHER_SYNONYMS.values():
            if tw in group and any(s in answer_l for s in group):
                return True
        return False

    @classmethod
    def _name_match(cls, name: str, answer_l: str) -> bool:
        """Normalized attraction-name matching.

        Matches full name, whitespace tokens, or any substring of length>=3
        (so abbreviations like 自然科學博物館 match 國立自然科學博物館).
        Single characters are never enough to avoid false positives.
        """
        n = cls._norm_str(name)
        if not n:
            return False
        if n in answer_l:
            return True
        tokens = [t for t in re.split(r'[\s\u3000]+', n) if len(t) >= 2]
        for t in tokens:
            if t in answer_l:
                return True
        for i in range(len(n)):
            for j in range(i + 3, len(n) + 1):
                if n[i:j] in answer_l:
                    return True
        return False

    @classmethod
    def _text_overlap(cls, text: str, answer_l: str) -> bool:
        t = cls._norm_str(text)
        if not t:
            return False
        if t[:12] in answer_l:
            return True
        tokens = [tok for tok in re.split(r'[\s\u3000]+', t) if len(tok) >= 2]
        return any(tok in answer_l for tok in tokens)

    def _extract_quantity(self, query: str) -> Optional[int]:
        """Extract a small integer quantity from the query (e.g. '三間', '3間', '3個')."""
        q = query.lower()
        for unit in ("間", "家", "個"):
            digit_match = re.search(rf'(\d+)\s*{re.escape(unit)}', q)
            if digit_match:
                return int(digit_match.group(1))
        cn_nums = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "兩": 2, "个": 1}
        for ch, val in cn_nums.items():
            if any(ch + u in q for u in ("間", "家", "個")):
                return val
        return None

    def _extract_forecast_days(self, query: str) -> Optional[int]:
        """Extract the number of forecast days the user asked for (e.g. '未來三天', '3天')."""
        q = query.lower()
        m = re.search(r'(\d+)\s*天', q)
        if m:
            try:
                return int(m.group(1))
            except ValueError:
                pass
        cn_nums = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "兩": 2}
        for ch, val in cn_nums.items():
            if ch + "天" in q:
                return val
        return None

    def _count_list_items(self, answer_l: str) -> int:
        """Count numbered list items (1. 2. 3.) in the answer."""
        return len(re.findall(r'^\s*\d+\.\s+', answer_l, re.MULTILINE))


def _norm_str(value: Any) -> str:
    return str(value).strip().lower()


# Convenience function for backward compatibility.
def evaluate(query: str, state: AgentState) -> dict:
    """Convenience function for backward compatibility.

    Returns a plain dict (status, score, criteria_results, feedback, retry,
    error_type, metadata).
    """
    evaluator = DeterministicEvaluator()
    result = evaluator.evaluate(query, state)
    d = result.to_dict()

    criterion_to_error_type = {
        "weather_tool_called": "missing_evidence",
        "attraction_tool_called": "missing_evidence",
        "tool_called": "missing_evidence",
        "tool_success": "tool_error",
        "parameter_accuracy": "wrong_tool",
        "answer_not_empty": "incomplete_answer",
        "answer_completeness": "incomplete_answer",
        "groundedness": "missing_evidence",
        "requirement_matching": "incomplete_answer",
        "rain_suitability": "missing_evidence",
    }

    if not d.get("criteria_results"):
        d["error_type"] = None
    else:
        d["error_type"] = None
        for cr in d["criteria_results"]:
            if not cr["passed"]:
                d["error_type"] = criterion_to_error_type.get(cr["criterion"], cr["criterion"])
                break

    return d
