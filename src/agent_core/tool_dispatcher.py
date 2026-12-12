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

        forecast_days = 3
        q = (state.query or "").lower()
        farther = ["下週", "下个", "next week", "一週後", "七天", "7天"]
        if any(k in q for k in farther):
            forecast_days = 7

        args = {"city": city, "language": state.language or "zh-TW", "forecast_days": forecast_days}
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
        if IntentType.ATTRACTION not in decision.intents:
            return False
        if state.has_called_tool("search_attractions"):
            return False
        for t in ("search_hotels", "search_restaurants"):
            if state.has_called_tool(t):
                return False
        return True

    def handle(self, decision: RouteDecision, state: AgentState,
               policy: ToolPolicy, error_handler: ErrorHandler,
               execute_fn: Optional[ExecuteFn] = None) -> Optional[ToolResult]:
        if not policy.can_call():
            return None

        city, district = self._resolve_location(decision, state)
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

        category = decision.category or ""
        args: Dict[str, Any] = {
            "city": city,
            "language": state.language or "zh-TW",
        }
        if district:
            args["district"] = district
        if category:
            args["category"] = category

        q = (state.query or "").lower()
        if any(k in q for k in ["室內", "室内", "indoor"]):
            args["indoor_outdoor"] = "indoor"
        elif any(k in q for k in ["戶外", "户外", "outdoor"]):
            args["indoor_outdoor"] = "outdoor"

        if any(k in q for k in ["親子", "亲子", "家庭", "儿童", "兒童", "小孩", "兒子", "女兒", "女儿"]):
            args["family_suitability"] = "high"

        args["limit"] = 10
        return self._execute(args, state, policy, error_handler, execute_fn)

    def _resolve_location(self, decision: RouteDecision, state: AgentState) -> tuple:
        city = decision.city
        district = decision.district
        if not city:
            city = state.get_conversation_memory("last_city")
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
            if any(k in q for k in ["海景", "看海", "海邊", "海灘", "沙灘", "衝浪", "海"]):
                city = "高雄"
        return city, district

    def _execute(self, args: Dict[str, Any], state: AgentState,
                 policy: ToolPolicy, error_handler: ErrorHandler,
                 execute_fn: Optional[ExecuteFn] = None) -> ToolResult:
        call_id = f"rule_call_attraction_{policy.count}"
        try:
            with trace_tool_call("search_attractions", args):
                result = self._call_tool(args, execute_fn)
            res_dict = _normalize_result(result)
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

        args = self._parse_args(state, city)
        args["city"] = city
        args["language"] = state.language or "zh-TW"
        args["limit"] = 10
        return self._execute(args, state, policy, error_handler, execute_fn)

    def _parse_args(self, state: AgentState, city: str) -> Dict[str, Any]:
        q = state.query or ""
        query_clean = q.replace(",", "")
        price_matches = re.findall(r"-?\d+", query_clean)
        prices = [int(m) for m in price_matches if 0 <= int(m) <= 1000000]
        min_price = None
        max_price = None
        if len(prices) >= 2:
            min_price = min(prices[0], prices[1])
            max_price = max(prices[0], prices[1])
        elif len(prices) == 1:
            max_price = prices[0]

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

        args: Dict[str, Any] = {}
        if min_price is not None:
            args["min_price"] = min_price
        if max_price is not None:
            args["max_price"] = max_price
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
    """Orchestrates tool handlers with a unified call quota."""

    HANDLER_ORDER = [
        WeatherHandler,
        HotelHandler,
        RestaurantHandler,
        AttractionHandler,
        TransportHandler,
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
