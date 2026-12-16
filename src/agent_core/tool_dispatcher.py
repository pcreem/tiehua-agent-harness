"""Tool Dispatcher - Unified tool call scheduling with quota enforcement.

Replaces the monolithic `_try_rule_based_tools()` with per-tool handlers
and a single quota checkpoint that every call must pass through.

Architecture:
  ToolPolicy        - hard limit on total tool calls per run
  ToolHandler (ABC) - per-domain tool execution logic
  ToolDispatcher    - routes intents to handlers, enforces quota,
                      aggregates results and errors
"""

import logging
import re
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional

from src.state import AgentState
from src.agent_core.error_handler import ErrorHandler, ToolErrorInfo
from src.agent_core.intent_router import IntentType, RouteDecision
from src.agent_core.language_manager import language_manager
from src.geo import resolver
from src.geo.geo_extractor import GeoEntity, geo_extractor
from src.observability import get_logger, trace_tool_call
from src.tools import get_tool_registry

logger = get_logger(__name__)

ExecuteFn = Callable[[str, Dict[str, Any]], Any]


@dataclass
class ToolResult:
    """Standardized result from a tool handler."""
    tool_name: str
    success: bool
    data: Optional[Dict[str, Any]] = None
    error: Optional[str] = None
    error_type: Optional[str] = None
    retryable: bool = False
    call_id: str = ""
    args: Dict[str, Any] = field(default_factory=dict)


class ToolPolicy:
    """Enforces a hard limit on total tool calls per agent run."""

    DEFAULT_MAX_TOOL_CALLS = 4

    def __init__(self, max_tool_calls: int = DEFAULT_MAX_TOOL_CALLS):
        self.max_tool_calls = max_tool_calls
        self._count = 0

    def can_call(self) -> bool:
        return self._count < self.max_tool_calls

    def increment(self) -> None:
        self._count += 1

    @property
    def count(self) -> int:
        return self._count

    @property
    def remaining(self) -> int:
        return max(0, self.max_tool_calls - self._count)


class ToolHandler(ABC):
    """Abstract base for per-domain tool handlers."""

    @abstractmethod
    def tool_name(self) -> str:
        """Name of the underlying tool in the registry."""

    @abstractmethod
    def handles(self, decision: RouteDecision, state: AgentState) -> bool:
        """Return True if this handler should process the given decision."""

    @abstractmethod
    def handle(self, decision: RouteDecision, state: AgentState,
               policy: ToolPolicy, error_handler: ErrorHandler,
               execute_fn: Optional[ExecuteFn] = None) -> Optional[ToolResult]:
        """Execute the tool and return a ToolResult. None means skipped."""


def _normalize_result(result: Any) -> Dict[str, Any]:
    if hasattr(result, "model_dump"):
        return result.model_dump()
    if hasattr(result, "__dict__"):
        try:
            return dict(result)
        except Exception:
            pass
    if isinstance(result, dict):
        return result
    return {"success": True, "result": str(result)}


def _default_call_tool(name: str, args: Dict[str, Any]) -> Any:
    registry = get_tool_registry()
    tool = registry.get(name)
    if not tool:
        raise RuntimeError(f"{name} tool not registered")
    validated = tool.validate_input(args)
    return tool.execute(validated)


class WeatherHandler(ToolHandler):
    def tool_name(self) -> str:
        return "get_weather"

    def handles(self, decision: RouteDecision, state: AgentState) -> bool:
        return IntentType.WEATHER in decision.intents and not state.has_called_tool("get_weather")

    def handle(self, decision: RouteDecision, state: AgentState,
               policy: ToolPolicy, error_handler: ErrorHandler,
               execute_fn: Optional[ExecuteFn] = None) -> Optional[ToolResult]:
        if not policy.can_call():
            return None

        city = decision.city
        district = decision.district
        if not city:
            city = state.get_conversation_memory("last_city")
        if not city:
            result = ToolResult(
                tool_name=self.tool_name(),
                success=False,
                error="請問您想查詢哪個縣市的天氣？",
                error_type="missing_location",
                retryable=False,
            )
            state.add_tool_call(self.tool_name(), {"city": None}, "rule_call_weather")
            state.add_tool_result(self.tool_name(), {"city": None}, {
                "success": False, "error_type": "missing_location",
                "message": "請問您想查詢哪個縣市的天氣？",
            }, "rule_call_weather")
            return result

        # 組合更精確的地點：城市 + 區（若有），讓 geocode 能解析到區級座標
        # 天氣 API 使用 Open-Meteo 地碼，僅支援城市級查詢，不應附加行政區
        city_param = city

        forecast_days = 3
        q = (state.query or "").lower()
        farther = ["下週", "下个", "next week", "一週後", "七天", "7天"]
        # 超過 7 天的預報不在支援範圍內，直接回邊界提示而非靜默失敗
        out_of_range = any(k in q for k in ["下個月", "下下週", "下下个週", "超過 7 天", "超過七天", "未來 10 天", "10 天以上", "半個月", "一個月後",
                                            "next month", "next month's", "in a month", "one month later", "beyond 7 days", "more than 7 days"])
        if out_of_range:
            result = ToolResult(
                tool_name=self.tool_name(),
                success=False,
                error="目前僅支援未來 7 天內的天氣預報，無法查詢超過一週的天氣。請將日期改為未來一週內，或出發前再查詢最新預報。",
                error_type="out_of_scope",
                retryable=False,
            )
            state.add_tool_call(self.tool_name(), {"city": city_param, "forecast_days": None, "reason": "out_of_range"}, "rule_call_weather")
            state.add_tool_result(self.tool_name(), {"city": city_param, "forecast_days": None, "reason": "out_of_range"}, {
                "success": False,
                "error_type": "out_of_scope",
                "message": "目前僅支援未來 7 天內的天氣預報，無法查詢超過一週的天氣。",
            }, "rule_call_weather")
            return result
        if any(k in q for k in farther):
            forecast_days = 7

        args = {"city": city_param, "language": state.language or "zh-TW", "forecast_days": forecast_days}
        return self._execute(args, state, policy, error_handler, execute_fn)

    def _execute(self, args: Dict[str, Any], state: AgentState,
                 policy: ToolPolicy, error_handler: ErrorHandler,
                 execute_fn: Optional[ExecuteFn] = None) -> ToolResult:
        call_id = f"rule_call_weather_{policy.count}"
        try:
            with trace_tool_call("get_weather", args):
                result = self._call_tool(args, execute_fn)
            res_dict = _normalize_result(result)
            policy.increment()
            state.add_tool_call("get_weather", args, call_id)
            state.add_tool_result("get_weather", args, res_dict, call_id)
            state.add_message("tool", __import__("json").dumps(res_dict, ensure_ascii=False), tool_call_id=call_id)
            return ToolResult(
                tool_name="get_weather",
                success=res_dict.get("success", False),
                data=res_dict,
                error=res_dict.get("message"),
                error_type=res_dict.get("error_type"),
                retryable=res_dict.get("retryable", False),
                call_id=call_id,
                args=args,
            )
        except Exception as exc:
            err_info = error_handler.handle_tool_error("get_weather", exc, args)
            res_dict = {
                "success": False,
                "error_type": err_info.category.value,
                "message": err_info.message,
                "retryable": err_info.retryable,
            }
            state.add_tool_call("get_weather", args, call_id)
            state.add_tool_result("get_weather", args, res_dict, call_id)
            state.add_message("tool", __import__("json").dumps(res_dict, ensure_ascii=False), tool_call_id=call_id)
            return ToolResult(
                tool_name="get_weather",
                success=False,
                data=res_dict,
                error=err_info.message,
                error_type=err_info.category.value,
                retryable=err_info.retryable,
                call_id=call_id,
                args=args,
            )

    def _call_tool(self, args: Dict[str, Any],
                   execute_fn: Optional[ExecuteFn] = None) -> Any:
        if execute_fn is not None:
            return execute_fn("get_weather", args)
        return _default_call_tool("get_weather", args)


class AttractionHandler(ToolHandler):
    def tool_name(self) -> str:
        return "search_attractions"

    def handles(self, decision: RouteDecision, state: AgentState) -> bool:
        return IntentType.ATTRACTION in decision.intents and not state.has_called_tool("search_attractions")

    def handle(self, decision: RouteDecision, state: AgentState,
               policy: ToolPolicy, error_handler: ErrorHandler,
               execute_fn: Optional[ExecuteFn] = None) -> Optional[ToolResult]:
        if not policy.can_call():
            return None

        city, districts = self._resolve_location(decision, state)
        if not city:
            result = ToolResult(
                tool_name=self.tool_name(),
                success=False,
                error="請問您想查詢哪個縣市的景點？",
                error_type="missing_location",
                retryable=False,
            )
            state.add_tool_call(self.tool_name(), {"city": None}, "rule_call_attraction")
            state.add_tool_result(self.tool_name(), {"city": None}, {
                "success": False, "error_type": "missing_location",
                "message": "請問您想查詢哪個縣市的景點？",
            }, "rule_call_attraction")
            return result

        attraction_classes = decision.attraction_classes
        q = (state.query or "").lower()
        args: Dict[str, Any] = {
            "city": city,
            "language": state.language or "zh-TW",
        }
        if districts:
            args["districts"] = districts
        elif decision.district:
            args["district"] = decision.district
        # 優先使用多值類別代碼（AttractionClasses），避免單一 category 壓縮導致誤過濾
        if attraction_classes:
            args["attraction_classes"] = attraction_classes

        # If the query expresses exclusion ("除了…之外/以外/非/不含"), treat the
        # inferred category as an exclude filter instead of a positive filter, so
        # we don't return only the excluded category (e.g. "北投除了溫泉之外").
        exclusion_kws = ["除了", "以外", "非", "不含", "沒有", "不要", "排除"]
        has_exclusion = any(k in q for k in exclusion_kws)
        if decision.category:
            if has_exclusion:
                args.setdefault("exclude_category", [])
                if decision.category not in args["exclude_category"]:
                    args["exclude_category"].append(decision.category)
            else:
                args["category"] = decision.category

        # Support excluding categories (e.g. "除了溫泉以外的景點").
        exclude_cats = decision.metadata.get("exclude_categories")
        if exclude_cats:
            args.setdefault("exclude_category", [])
            for c in exclude_cats:
                if c not in args["exclude_category"]:
                    args["exclude_category"].append(c)

        # Free-text query triggers FTS5 multi-stage retrieval (name/description/tags).
        if any(k in q for k in ["室內", "室内", "indoor"]):
            args["query"] = (args.get("query", "") + " 室內 博物館 美術館 館 室內場館").strip()
        elif any(k in q for k in ["戶外", "户外", "outdoor"]):
            args["query"] = (args.get("query", "") + " 戶外 步道 公園 風景").strip()

        if any(k in q for k in ["親子", "亲子", "家庭", "儿童", "兒童", "小孩"]):
            args["query"] = (args.get("query", "") + " 親子 兒童 家庭").strip()

        args["limit"] = 8
        return self._execute(args, state, policy, error_handler, execute_fn)

    def _resolve_location(self, decision: RouteDecision, state: AgentState) -> tuple:
        city = decision.city
        district = decision.district
        districts = None
        if decision.metadata.get("districts"):
            districts = list(decision.metadata["districts"])
        if not city:
            city = state.get_conversation_memory("last_city")
        if not district and not districts:
            last_district = state.get_conversation_memory("last_district")
            if last_district:
                district = last_district
        if not city:
            try:
                ctx = resolver.resolve(state.query or "")
                if ctx:
                    city = city or ctx.city
                    district = district or ctx.district
            except Exception:
                pass
        if not city:
            q = (state.query or "").lower()
            # NOTE: removed the "sea -> Kaohsiung" heuristic (Taitung-era leftover).
            # The service scope is Taipei only; an unresolved city means we ask.
        if districts:
            return city, districts
        return city, [district] if district else None

    def _execute(self, args: Dict[str, Any], state: AgentState,
                 policy: ToolPolicy, error_handler: ErrorHandler,
                 execute_fn: Optional[ExecuteFn] = None) -> ToolResult:
        call_id = f"rule_call_attraction_{policy.count}"
        try:
            with trace_tool_call("search_attractions", args):
                result = self._call_tool(args, execute_fn)
            res_dict = _normalize_result(result)

            # Bug 1: 兩段式查詢降級 - 若精確查詢返回 0 筆，放寬條件重試
            if (res_dict.get("success") and res_dict.get("count", 0) == 0
                    and (args.get("category") or args.get("attraction_classes")
                         or args.get("exclude_category"))):
                broad_args = {k: v for k, v in args.items()
                              if k not in ("category", "attraction_classes",
                                           "indoor_outdoor", "family_suitability")}
                with trace_tool_call("search_attractions", broad_args):
                    result2 = self._call_tool(broad_args, execute_fn)
                res_dict2 = _normalize_result(result2)
                if res_dict2.get("success") and res_dict2.get("count", 0) > 0:
                    res_dict = res_dict2
                    args = broad_args
                    meta = res_dict.get("metadata", {}) or {}
                    meta["fallback_broad_search"] = True
                    res_dict["metadata"] = meta

            policy.increment()
            state.add_tool_call("search_attractions", args, call_id)
            state.add_tool_result("search_attractions", args, res_dict, call_id)
            state.add_message("tool", __import__("json").dumps(res_dict, ensure_ascii=False), tool_call_id=call_id)
            return ToolResult(
                tool_name="search_attractions",
                success=res_dict.get("success", False),
                data=res_dict,
                error=res_dict.get("message"),
                error_type=res_dict.get("error_type"),
                retryable=res_dict.get("retryable", False),
                call_id=call_id,
                args=args,
            )
        except Exception as exc:
            err_info = error_handler.handle_tool_error("search_attractions", exc, args)
            res_dict = {
                "success": False,
                "error_type": err_info.category.value,
                "message": err_info.message,
                "retryable": err_info.retryable,
            }
            state.add_tool_call("search_attractions", args, call_id)
            state.add_tool_result("search_attractions", args, res_dict, call_id)
            state.add_message("tool", __import__("json").dumps(res_dict, ensure_ascii=False), tool_call_id=call_id)
            return ToolResult(
                tool_name="search_attractions",
                success=False,
                data=res_dict,
                error=err_info.message,
                error_type=err_info.category.value,
                retryable=err_info.retryable,
                call_id=call_id,
                args=args,
            )

    def _call_tool(self, args: Dict[str, Any],
                   execute_fn: Optional[ExecuteFn] = None) -> Any:
        if execute_fn is not None:
            return execute_fn("search_attractions", args)
        return _default_call_tool("search_attractions", args)


class KnowledgeHandler(ToolHandler):
    def tool_name(self) -> str:
        return "search_knowledge"

    def handles(self, decision: RouteDecision, state: AgentState) -> bool:
        return (IntentType.ATTRACTION in decision.intents
                and not state.has_called_tool("search_knowledge"))

    def handle(self, decision: RouteDecision, state: AgentState,
               policy: ToolPolicy, error_handler: ErrorHandler,
               execute_fn: Optional[ExecuteFn] = None) -> Optional[ToolResult]:
        if not policy.can_call():
            return None

        city = decision.city or state.get_conversation_memory("last_city")
        if not city:
            try:
                ctx = resolver.resolve(state.query or "")
                city = ctx.city if ctx else None
            except Exception:
                city = None

        args: Dict[str, Any] = {
            "query": state.query or "",
            "language": state.language or "zh-TW",
            "limit": 10,
        }
        if city:
            args["city"] = city
        if decision.district:
            args["district"] = decision.district
        if decision.category:
            args["category"] = decision.category

        q = (state.query or "").lower()
        if any(k in q for k in ["室內", "室内", "indoor"]):
            args["indoor_outdoor"] = "indoor"
        elif any(k in q for k in ["戶外", "户外", "outdoor"]):
            args["indoor_outdoor"] = "outdoor"

        if any(k in q for k in ["親子", "亲子", "家庭", "儿童", "兒童", "小孩"]):
            args["family_suitability"] = "high"

        return self._execute(args, state, policy, error_handler, execute_fn)

    def _execute(self, args: Dict[str, Any], state: AgentState,
                 policy: ToolPolicy, error_handler: ErrorHandler,
                 execute_fn: Optional[ExecuteFn] = None) -> ToolResult:
        call_id = f"rule_call_knowledge_{policy.count}"
        try:
            with trace_tool_call("search_knowledge", args):
                result = self._call_tool(args, execute_fn)
            res_dict = _normalize_result(result)
            policy.increment()
            state.add_tool_call("search_knowledge", args, call_id)
            state.add_tool_result("search_knowledge", args, res_dict, call_id)
            state.add_message("tool", __import__("json").dumps(res_dict, ensure_ascii=False), tool_call_id=call_id)
            return ToolResult(
                tool_name="search_knowledge",
                success=res_dict.get("success", False),
                data=res_dict,
                error=res_dict.get("message"),
                error_type=res_dict.get("error_type"),
                retryable=res_dict.get("retryable", False),
                call_id=call_id,
                args=args,
            )
        except Exception as exc:
            err_info = error_handler.handle_tool_error("search_knowledge", exc, args)
            res_dict = {
                "success": False,
                "error_type": err_info.category.value,
                "message": err_info.message,
                "retryable": err_info.retryable,
            }
            state.add_tool_call("search_knowledge", args, call_id)
            state.add_tool_result("search_knowledge", args, res_dict, call_id)
            state.add_message("tool", __import__("json").dumps(res_dict, ensure_ascii=False), tool_call_id=call_id)
            return ToolResult(
                tool_name="search_knowledge",
                success=False,
                data=res_dict,
                error=err_info.message,
                error_type=err_info.category.value,
                retryable=err_info.retryable,
                call_id=call_id,
                args=args,
            )

    def _call_tool(self, args: Dict[str, Any],
                   execute_fn: Optional[ExecuteFn] = None) -> Any:
        if execute_fn is not None:
            return execute_fn("search_knowledge", args)
        return _default_call_tool("search_knowledge", args)


class HotelHandler(ToolHandler):
    def tool_name(self) -> str:
        return "search_hotels"

    def handles(self, decision: RouteDecision, state: AgentState) -> bool:
        return IntentType.HOTEL in decision.intents and not state.has_called_tool("search_hotels")

    def handle(self, decision: RouteDecision, state: AgentState,
               policy: ToolPolicy, error_handler: ErrorHandler,
               execute_fn: Optional[ExecuteFn] = None) -> Optional[ToolResult]:
        if not policy.can_call():
            return None

        city = decision.city or state.get_conversation_memory("last_city")
        if not city:
            try:
                ctx = resolver.resolve(state.query or "")
                city = ctx.city if ctx else None
            except Exception:
                city = None
        if not city:
            result = ToolResult(
                tool_name=self.tool_name(),
                success=False,
                error="請問您想查詢哪個縣市的住宿？",
                error_type="missing_location",
                retryable=False,
            )
            state.add_tool_call(self.tool_name(), {"city": None}, "rule_call_hotel")
            state.add_tool_result(self.tool_name(), {"city": None}, {
                "success": False, "error_type": "missing_location",
                "message": "請問您想查詢哪個縣市的住宿？",
            }, "rule_call_hotel")
            return result

        # 地標到行政區映射：當使用者提到交通樞紐或地標時，
        # 優先過濾該地標所在或鄰近的行政區，避免推薦遠離地標的住宿。
        LANDMARK_DISTRICT_MAP = {
            "左營高鐵站": ["左營區", "鼓山區", "三民區"],
            "左營站": ["左營區", "鼓山區", "三民區"],
            "高鐵左營站": ["左營區", "鼓山區", "三民區"],
            "台北車站": ["中正區", "大同區", "松山區"],
            "台中車站": ["西區", "北區", "東區"],
        }
        district = decision.district
        q = (state.query or "")
        for landmark, districts in LANDMARK_DISTRICT_MAP.items():
            if landmark in q and not district:
                district = districts[0]
                break

        args = self._parse_args(state, city)
        args["city"] = city
        args["language"] = state.language or "zh-TW"
        args["limit"] = 10
        if district:
            args["district"] = district
        return self._execute(args, state, policy, error_handler, execute_fn)

    def _parse_args(self, state: AgentState, city: str) -> Dict[str, Any]:
        q = state.query or ""
        args: Dict[str, Any] = {}

        price_min = None
        price_max = None

        # 價格區間：X-Y元 / X元~Y元 / X元到Y元
        range_match = re.search(r"(\d+)\s*[-~到]\s*(\d+)\s*元", q)
        if range_match:
            p1, p2 = int(range_match.group(1)), int(range_match.group(2))
            price_min = min(p1, p2)
            price_max = max(p1, p2)
        else:
            # X元以下 / 以內 / 不超過 / 最多 -> 上限
            below_match = re.search(r"(\d+)\s*元\s*(以下|以內|不超過|最多)", q)
            if below_match:
                price_max = int(below_match.group(1))
            # X元以上 / 起 / 起跳 / 最少 -> 下限
            above_match = re.search(r"(\d+)\s*元\s*(以上|起|起跳|最少)", q)
            if above_match:
                price_min = int(above_match.group(1))
            # 單純 X元 (無方向詞) -> 視為上限
            if price_min is None and price_max is None:
                single_match = re.search(r"(\d+)\s*元", q)
                if single_match:
                    price_max = int(single_match.group(1))

        if price_min is not None and 0 <= price_min <= 1000000:
            args["min_price"] = price_min
        if price_max is not None and 0 <= price_max <= 1000000:
            args["max_price"] = price_max

        min_star = None
        star_match = re.search(r"([1-5])\s*星", q)
        if star_match:
            min_star = int(star_match.group(1))
        else:
            chinese_star_map = {"一星": 1, "二星": 2, "三星": 3, "四星": 4, "五星": 5}
            for cn, val in chinese_star_map.items():
                if cn in q:
                    min_star = val
                    break

        if min_star is not None:
            args["min_star"] = min_star
        return args

    def _execute(self, args: Dict[str, Any], state: AgentState,
                 policy: ToolPolicy, error_handler: ErrorHandler,
                 execute_fn: Optional[ExecuteFn] = None) -> ToolResult:
        call_id = f"rule_call_hotel_{policy.count}"
        try:
            with trace_tool_call("search_hotels", args):
                result = self._call_tool(args, execute_fn)
            res_dict = _normalize_result(result)
            policy.increment()
            state.add_tool_call("search_hotels", args, call_id)
            state.add_tool_result("search_hotels", args, res_dict, call_id)
            state.add_message("tool", __import__("json").dumps(res_dict, ensure_ascii=False), tool_call_id=call_id)
            return ToolResult(
                tool_name="search_hotels",
                success=res_dict.get("success", False),
                data=res_dict,
                error=res_dict.get("message"),
                error_type=res_dict.get("error_type"),
                retryable=res_dict.get("retryable", False),
                call_id=call_id,
                args=args,
            )
        except Exception as exc:
            err_info = error_handler.handle_tool_error("search_hotels", exc, args)
            res_dict = {
                "success": False,
                "error_type": err_info.category.value,
                "message": err_info.message,
                "retryable": err_info.retryable,
            }
            state.add_tool_call("search_hotels", args, call_id)
            state.add_tool_result("search_hotels", args, res_dict, call_id)
            state.add_message("tool", __import__("json").dumps(res_dict, ensure_ascii=False), tool_call_id=call_id)
            return ToolResult(
                tool_name="search_hotels",
                success=False,
                data=res_dict,
                error=err_info.message,
                error_type=err_info.category.value,
                retryable=err_info.retryable,
                call_id=call_id,
                args=args,
            )

    def _call_tool(self, args: Dict[str, Any],
                   execute_fn: Optional[ExecuteFn] = None) -> Any:
        if execute_fn is not None:
            return execute_fn("search_hotels", args)
        return _default_call_tool("search_hotels", args)


class RestaurantHandler(ToolHandler):
    def tool_name(self) -> str:
        return "search_restaurants"

    def handles(self, decision: RouteDecision, state: AgentState) -> bool:
        return IntentType.RESTAURANT in decision.intents and not state.has_called_tool("search_restaurants")

    def handle(self, decision: RouteDecision, state: AgentState,
               policy: ToolPolicy, error_handler: ErrorHandler,
               execute_fn: Optional[ExecuteFn] = None) -> Optional[ToolResult]:
        if not policy.can_call():
            return None

        city = decision.city or state.get_conversation_memory("last_city")
        if not city:
            try:
                ctx = resolver.resolve(state.query or "")
                city = ctx.city if ctx else None
            except Exception:
                city = None
        if not city:
            result = ToolResult(
                tool_name=self.tool_name(),
                success=False,
                error="請問您想查詢哪個縣市的餐廳？",
                error_type="missing_location",
                retryable=False,
            )
            state.add_tool_call(self.tool_name(), {"city": None}, "rule_call_restaurant")
            state.add_tool_result(self.tool_name(), {"city": None}, {
                "success": False, "error_type": "missing_location",
                "message": "請問您想查詢哪個縣市的餐廳？",
            }, "rule_call_restaurant")
            return result

        q = (state.query or "").lower()
        category = None
        food_categories = ["火鍋", "中餐", "西餐", "小吃", "夜市", "咖啡", "甜點"]
        for fc in food_categories:
            if fc in q:
                category = fc
                break

        args: Dict[str, Any] = {"city": city, "category": category,
                "language": state.language or "zh-TW", "limit": 10}
        if decision.district:
            args["district"] = decision.district
        return self._execute(args, state, policy, error_handler, execute_fn)

    def _execute(self, args: Dict[str, Any], state: AgentState,
                 policy: ToolPolicy, error_handler: ErrorHandler,
                 execute_fn: Optional[ExecuteFn] = None) -> ToolResult:
        call_id = f"rule_call_restaurant_{policy.count}"
        try:
            with trace_tool_call("search_restaurants", args):
                result = self._call_tool(args, execute_fn)
            res_dict = _normalize_result(result)
            policy.increment()
            state.add_tool_call("search_restaurants", args, call_id)
            state.add_tool_result("search_restaurants", args, res_dict, call_id)
            state.add_message("tool", __import__("json").dumps(res_dict, ensure_ascii=False), tool_call_id=call_id)
            return ToolResult(
                tool_name="search_restaurants",
                success=res_dict.get("success", False),
                data=res_dict,
                error=res_dict.get("message"),
                error_type=res_dict.get("error_type"),
                retryable=res_dict.get("retryable", False),
                call_id=call_id,
                args=args,
            )
        except Exception as exc:
            err_info = error_handler.handle_tool_error("search_restaurants", exc, args)
            res_dict = {
                "success": False,
                "error_type": err_info.category.value,
                "message": err_info.message,
                "retryable": err_info.retryable,
            }
            state.add_tool_call("search_restaurants", args, call_id)
            state.add_tool_result("search_restaurants", args, res_dict, call_id)
            state.add_message("tool", __import__("json").dumps(res_dict, ensure_ascii=False), tool_call_id=call_id)
            return ToolResult(
                tool_name="search_restaurants",
                success=False,
                data=res_dict,
                error=err_info.message,
                error_type=err_info.category.value,
                retryable=err_info.retryable,
                call_id=call_id,
                args=args,
            )

    def _call_tool(self, args: Dict[str, Any],
                   execute_fn: Optional[ExecuteFn] = None) -> Any:
        if execute_fn is not None:
            return execute_fn("search_restaurants", args)
        return _default_call_tool("search_restaurants", args)


class TransportHandler(ToolHandler):
    def tool_name(self) -> str:
        return "get_transport_info"

    def handles(self, decision: RouteDecision, state: AgentState) -> bool:
        if IntentType.TRANSPORT not in decision.intents:
            return False
        if state.has_called_tool("get_transport_info"):
            return False
        # Transport queries must contain explicit route/distance/time keywords.
        # Single-character separators like "到" are NOT used here because they
        # appear in casual sentences (e.g. "遇到下雨") and would cause false
        # positives. Only explicit transport-related terms are matched.
        q = (state.query or "").lower()
        transport_keywords = [
            "交通", "路線", "開車", "走路", "騎車", "多久", "多遠", "怎麼去",
            "車程", "路程", "從", "ab", "drive", "driving", "route", "transport",
        ]
        if not any(k in q for k in transport_keywords):
            return False
        return True

    def handle(self, decision: RouteDecision, state: AgentState,
               policy: ToolPolicy, error_handler: ErrorHandler,
               execute_fn: Optional[ExecuteFn] = None) -> Optional[ToolResult]:
        if not policy.can_call():
            return None

        od = self._extract_od(state.query or "")
        if not od:
            return None

        origin, destination = od
        mode = self._infer_mode(state.query or "")
        args = {
            "origin": origin,
            "destination": destination,
            "mode": mode,
            "language": state.language or "zh-TW",
        }
        return self._execute(args, state, policy, error_handler, execute_fn)

    def _extract_od(self, query: str) -> Optional[tuple]:
        # Try English "from X to Y" pattern first, so question words like
        # "How long does it take to drive" are not captured as the origin.
        m = re.search(r"\bfrom\s+(.+?)\s+to\s+(.+?)(?:\?|$)", query, re.IGNORECASE)
        if m:
            origin = m.group(1).strip()
            dest = m.group(2).strip()
            for punc in ["，", "、", "。", "？", "！", "；", ":", ","]:
                if punc in dest:
                    dest = dest.split(punc, 1)[0].strip()
            noise_suffixes = [
                "大概要花多少時間", "大概要花多少", "大概要花",
                "大概要", "大概", "要多久", "多久", "多遠", "時間", "車程", "路程",
                "花多少時間", "花多少", "需要多久", "要花",
                "怎麼去", "怎樣去", "怎樣",
                "有什麼景點推薦", "景點推薦", "推薦的",
                "有什麼", "什麼", "推薦",
            ]
            for noise in noise_suffixes:
                if dest.endswith(noise):
                    dest = dest[: -len(noise)].strip()
                    dest = dest.rstrip("？。！，、；：")
                    break
            for p in ["嗎", "呢", "呀", "吧"]:
                if dest.endswith(p):
                    dest = dest[: -len(p)].strip()
            if origin and dest and len(origin) >= 2 and len(dest) >= 2:
                if origin not in ("我", "我想", "我要", "我想要", "你", "你要"):
                    return origin, dest

        separators = ["→", "➔", "至", "抵達", "到達", "到", "往", "去",
                      "從", "from", "to", "から", "まで"]
        for sep in separators:
            if sep in query:
                parts = query.split(sep, 1)
                if len(parts) == 2:
                    origin = parts[0].strip()
                    dest = parts[1].strip()
                    for prep in ["從", "去", "前往", "開車", "走路", "騎車"]:
                        origin = origin.replace(prep, "").strip()
                    dest = dest.rstrip("？。！，、；：")
                    for punc in ["，", "、", "。", "？", "！", "；", ":", ","]:
                        if punc in dest:
                            dest = dest.split(punc, 1)[0].strip()
                    noise_suffixes = [
                        "大概要花多少時間", "大概要花多少", "大概要花",
                        "大概要", "大概", "要多久", "多久", "多遠", "時間", "車程", "路程",
                        "花多少時間", "花多少", "需要多久", "要花",
                        "怎麼去", "怎樣去", "怎樣",
                        "有什麼景點推薦", "景點推薦", "推薦的",
                        "有什麼", "什麼", "推薦",
                    ]
                    for noise in noise_suffixes:
                        if dest.endswith(noise):
                            dest = dest[: -len(noise)].strip()
                            dest = dest.rstrip("？。！，、；：")
                            break
                    for p in ["嗎", "呢", "呀", "吧"]:
                        if dest.endswith(p):
                            dest = dest[: -len(p)].strip()
                    for prefix in ["我現在在", "我要去", "我在", "我想去", "從"]:
                        if origin.startswith(prefix):
                            origin = origin[len(prefix):].strip()
                    if origin and dest and len(origin) >= 2 and len(dest) >= 2:
                        if origin not in ("我", "我想", "我要", "我想要", "你", "你要"):
                            return origin, dest
        return None

    def _infer_mode(self, query: str) -> str:
        q = query.lower()
        if any(k in q for k in ["走路", "walking", "步行", "徒步"]):
            return "walking"
        if any(k in q for k in ["騎車", "騎腳踏車", "自行車", "單車", "cycling", "bike"]):
            return "cycling"
        return "driving"

    def _execute(self, args: Dict[str, Any], state: AgentState,
                 policy: ToolPolicy, error_handler: ErrorHandler,
                 execute_fn: Optional[ExecuteFn] = None) -> ToolResult:
        call_id = f"rule_call_transport_{policy.count}"
        try:
            with trace_tool_call("get_transport_info", args):
                result = self._call_tool(args, execute_fn)
            res_dict = _normalize_result(result)
            policy.increment()
            state.add_tool_call("get_transport_info", args, call_id)
            state.add_tool_result("get_transport_info", args, res_dict, call_id)
            state.add_message("tool", __import__("json").dumps(res_dict, ensure_ascii=False), tool_call_id=call_id)
            dest_city = args.get("destination")
            if dest_city:
                state.metadata["transport_destination"] = dest_city
            return ToolResult(
                tool_name="get_transport_info",
                success=res_dict.get("success", False),
                data=res_dict,
                error=res_dict.get("message"),
                error_type=res_dict.get("error_type"),
                retryable=res_dict.get("retryable", False),
                call_id=call_id,
                args=args,
            )
        except Exception as exc:
            err_info = error_handler.handle_tool_error("get_transport_info", exc, args)
            res_dict = {
                "success": False,
                "error_type": err_info.category.value,
                "message": err_info.message,
                "retryable": err_info.retryable,
            }
            state.add_tool_call("get_transport_info", args, call_id)
            state.add_tool_result("get_transport_info", args, res_dict, call_id)
            state.add_message("tool", __import__("json").dumps(res_dict, ensure_ascii=False), tool_call_id=call_id)
            return ToolResult(
                tool_name="get_transport_info",
                success=False,
                data=res_dict,
                error=err_info.message,
                error_type=err_info.category.value,
                retryable=err_info.retryable,
                call_id=call_id,
                args=args,
            )

    def _call_tool(self, args: Dict[str, Any],
                   execute_fn: Optional[ExecuteFn] = None) -> Any:
        if execute_fn is not None:
            return execute_fn("get_transport_info", args)
        return _default_call_tool("get_transport_info", args)


class ToolDispatcher:
    """Orchestrates tool handlers with a unified call quota.

    Only WeatherHandler and AttractionHandler are registered: the service
    scope covers Taipei weather and Taipei attractions only.
    """

    HANDLER_ORDER = [
        WeatherHandler,
        AttractionHandler,
    ]

    def __init__(self, max_tool_calls: int = 2, execute_fn: Optional[ExecuteFn] = None):
        self.policy = ToolPolicy(max_tool_calls)
        self.error_handler = ErrorHandler()
        self._handlers: List[ToolHandler] = [h() for h in self.HANDLER_ORDER]
        self.results: List[ToolResult] = []
        self._execute_fn = execute_fn

    def can_call(self) -> bool:
        return self.policy.can_call()

    def dispatch(self, decision: RouteDecision, state: AgentState) -> List[ToolResult]:
        """Run all applicable handlers, respecting the tool call quota.

        Returns a list of ToolResult objects (may include errors).
        """
        self.results.clear()
        self.error_handler.clear()

        for handler in self._handlers:
            if not self.policy.can_call():
                break
            if not handler.handles(decision, state):
                continue
            result = handler.handle(decision, state, self.policy, self.error_handler, self._execute_fn)
            if result is not None:
                self.results.append(result)

        return self.results

    def get_errors(self) -> List[ToolErrorInfo]:
        return self.error_handler.get_errors()

    def has_errors(self) -> bool:
        return self.error_handler.has_errors()

    def to_result_dict(self) -> Dict[str, Any]:
        return {
            "tool_results": [
                {
                    "tool_name": r.tool_name,
                    "success": r.success,
                    "data": r.data,
                    "error": r.error,
                    "error_type": r.error_type,
                    "retryable": r.retryable,
                    "call_id": r.call_id,
                    "args": r.args,
                }
                for r in self.results
            ],
            "tool_errors": self.error_handler.to_result_dict(),
            "tool_call_count": self.policy.count,
            "tool_call_limit": self.policy.max_tool_calls,
        }
