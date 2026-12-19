"""Tool Dispatcher - Unified tool call scheduling with quota enforcement.

Single execution entry point: :meth:`ToolDispatcher.execute_tool_call`.
Every tool execution (intent-based handlers and LLM-requested tool calls)
goes through this method, which enforces quota, de-duplication (normalized
key), caching, error handling and state recording in one place.

Architecture:
  ToolPolicy        - hard limit on total tool calls per run
  ToolHandler (ABC) - per-domain tool execution logic (builds arguments only)
  ToolDispatcher    - routes intents to handlers, owns the single execution
                      entry (execute_tool_call), aggregates results and errors
"""

import hashlib
import json
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, cast

from src.state import AgentState
from src.agent_core.retry_policy import RetryPolicy
from src.agent_core.error_handler import ErrorHandler, ToolErrorInfo
from src.agent_core.intent_router import IntentType, RouteDecision
from src.observability import get_logger, trace_tool_call
from src.tools import get_tool_registry

logger = get_logger(__name__)

ExecuteFn = Callable[[str, Dict[str, Any]], Any]


@dataclass
class ToolResult:
    """Standardized result from a tool execution."""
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


class ToolHandler(ABC):
    """Abstract base for per-domain tool handlers.

    Handlers only decide *whether* to call a tool and build its arguments.
    The actual execution is delegated to ``ToolDispatcher.execute_tool_call``
    so there is a single execution entry point for the whole agent.
    """

    @abstractmethod
    def tool_name(self) -> str:
        """Name of the underlying tool in the registry."""

    @abstractmethod
    def handles(self, decision: RouteDecision, state: AgentState) -> bool:
        """Return True if this handler should process the given decision."""

    @abstractmethod
    def handle(self, decision: RouteDecision, state: AgentState) -> Optional[ToolResult]:
        """Build arguments and execute the tool via the dispatcher. None means skipped."""

    # Set by ToolDispatcher.__init__; the single execution entry point.
    _dispatcher: Optional["ToolDispatcher"] = None


class WeatherHandler(ToolHandler):
    def tool_name(self) -> str:
        return "get_weather"

    def handles(self, decision: RouteDecision, state: AgentState) -> bool:
        return IntentType.WEATHER in decision.intents and not state.has_called_tool("get_weather")

    def handle(self, decision: RouteDecision, state: AgentState) -> Optional[ToolResult]:
        dispatcher = self._dispatcher
        if dispatcher is None or not dispatcher.policy.can_call():
            return None

        city = decision.city
        if not city:
            city = state.get_conversation_memory("last_city")
        if not city:
            return ToolResult(
                tool_name=self.tool_name(),
                success=False,
                error="請問您想查詢哪個縣市的天氣？",
                error_type="missing_location",
                retryable=False,
            )

        forecast_days = 3
        q = (state.query or "").lower()
        # Out-of-range: beyond 7 days → refuse.
        out_of_range = any(k in q for k in [
            "下個月", "下下週", "下下个週", "超過 7 天", "超過七天", "未來 10 天", "10 天以上",
            "半個月", "一個月後", "next month", "next month's", "in a month",
            "one month later", "beyond 7 days", "more than 7 days",
        ])
        if out_of_range:
            return ToolResult(
                tool_name=self.tool_name(),
                success=False,
                error="目前僅支援未來 7 天內的天氣預報，無法查詢超過一週的天氣。請將日期改為未來一週內，或出發前再查詢最新預報。",
                error_type="out_of_scope",
                retryable=False,
            )
        # Farther future: next week / next weekend → up to 7 days.
        farther = ["下週", "下个", "next week", "一週後", "七天", "7天", "下週末", "下个週末"]
        if any(k in q for k in farther):
            forecast_days = 7
        # Near future: this weekend / tomorrow / day after → 3 days.
        near = ["週末", "周末", "這週", "这週", "這個週末", "本週末", "明天", "後天",
                "这幾天", "未來", "預報", "forecast"]
        if any(k in q for k in near) and forecast_days == 3:
            forecast_days = 3

        args = {"city": city, "language": state.language or "zh-TW", "forecast_days": forecast_days}
        return dispatcher.execute_tool_call(self.tool_name(), args, state, f"weather_{dispatcher.policy.count}")


class AttractionHandler(ToolHandler):
    def tool_name(self) -> str:
        return "search_attractions"

    def handles(self, decision: RouteDecision, state: AgentState) -> bool:
        return IntentType.ATTRACTION in decision.intents and not state.has_called_tool("search_attractions")

    def handle(self, decision: RouteDecision, state: AgentState) -> Optional[ToolResult]:
        dispatcher = self._dispatcher
        if dispatcher is None or not dispatcher.policy.can_call():
            return None

        city, districts = self._resolve_location(decision, state)
        if not city:
            return ToolResult(
                tool_name=self.tool_name(),
                success=False,
                error="請問您想查詢哪個縣市的景點？",
                error_type="missing_location",
                retryable=False,
            )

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

        exclusion_kws = ["除了", "以外", "非", "不含", "沒有", "不要", "排除"]
        has_exclusion = any(k in q for k in exclusion_kws)
        # When the query contains an exclusion (e.g. "除了溫泉之外"), do not
        # restrict by attraction_classes.  The excluded category's class code
        # (e.g. 10 for 溫泉類) appears on many non-excluded attractions too
        # (e.g. 北投文物館 has classes [1,3,10,12,25]), so restricting by it
        # would incorrectly drop most valid results.
        if attraction_classes and not has_exclusion:
            args["attraction_classes"] = attraction_classes

        if decision.category:
            if has_exclusion:
                args.setdefault("exclude_category", [])
                if decision.category not in args["exclude_category"]:
                    args["exclude_category"].append(decision.category)
            else:
                args["category"] = decision.category

        exclude_cats = decision.metadata.get("exclude_categories")
        if exclude_cats:
            args.setdefault("exclude_category", [])
            for c in exclude_cats:
                if c not in args["exclude_category"]:
                    args["exclude_category"].append(c)

        if any(k in q for k in ["室內", "室内", "indoor"]):
            args["query"] = (args.get("query", "") + " 室內 博物館 美術館 館 室內場館").strip()
        elif any(k in q for k in ["戶外", "户外", "outdoor"]):
            args["query"] = (args.get("query", "") + " 戶外 步道 公園 風景").strip()
        if any(k in q for k in ["親子", "亲子", "家庭", "儿童", "兒童", "小孩"]):
            args["query"] = (args.get("query", "") + " 親子 兒童 家庭").strip()

        args["limit"] = 20

        call_id = f"attraction_{dispatcher.policy.count}"
        result = dispatcher.execute_tool_call(self.tool_name(), args, state, call_id)
        if result.data and result.data.get("count", 0) == 0 and (
            args.get("category") or args.get("attraction_classes") or args.get("exclude_category")
        ):
            broad_args = {k: v for k, v in args.items()
                          if k not in ("category", "attraction_classes", "indoor_outdoor", "family_suitability")}
            broad_result = dispatcher.execute_tool_call(self.tool_name(), broad_args, state, call_id)
            if broad_result.data is not None and broad_result.data.get("count", 0) > 0:
                meta = broad_result.data.get("metadata", {}) or {}
                meta["fallback_broad_search"] = True
                broad_result.data["metadata"] = meta
                result = broad_result
        return result

    def _resolve_location(self, decision: RouteDecision, state: AgentState):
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
                from src.geo import resolver
                ctx = resolver.resolve(state.query or "")
                if ctx:
                    city = city or ctx.city
                    district = district or ctx.district
            except Exception:
                pass
        if districts:
            return city, districts
        return city, [district] if district else None


class HotelHandler(ToolHandler):
    def tool_name(self) -> str:
        return "search_hotels"

    def handles(self, decision: RouteDecision, state: AgentState) -> bool:
        return IntentType.HOTEL in decision.intents and not state.has_called_tool("search_hotels")

    def handle(self, decision: RouteDecision, state: AgentState) -> Optional[ToolResult]:
        dispatcher = self._dispatcher
        if dispatcher is None or not dispatcher.policy.can_call():
            return None

        city = decision.city or state.get_conversation_memory("last_city")
        if not city:
            try:
                from src.geo import resolver
                ctx = resolver.resolve(state.query or "")
                city = ctx.city if ctx else None
            except Exception:
                city = None
        if not city:
            return ToolResult(
                tool_name=self.tool_name(),
                success=False,
                error="請問您想查詢哪個縣市的住宿？",
                error_type="missing_location",
                retryable=False,
            )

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
        return dispatcher.execute_tool_call(self.tool_name(), args, state, f"hotel_{dispatcher.policy.count}")

    def _parse_args(self, state: AgentState, city: str) -> Dict[str, Any]:
        import re
        q = state.query or ""
        args: Dict[str, Any] = {}
        price_min = None
        price_max = None
        range_match = re.search(r"(\d+)\s*[-~到]\s*(\d+)\s*元", q)
        if range_match:
            p1, p2 = int(range_match.group(1)), int(range_match.group(2))
            price_min = min(p1, p2)
            price_max = max(p1, p2)
        else:
            below_match = re.search(r"(\d+)\s*元\s*(以下|以內|不超過|最多)", q)
            if below_match:
                price_max = int(below_match.group(1))
            above_match = re.search(r"(\d+)\s*元\s*(以上|起|起跳|最少)", q)
            if above_match:
                price_min = int(above_match.group(1))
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


class RestaurantHandler(ToolHandler):
    def tool_name(self) -> str:
        return "search_restaurants"

    def handles(self, decision: RouteDecision, state: AgentState) -> bool:
        return IntentType.RESTAURANT in decision.intents and not state.has_called_tool("search_restaurants")

    def handle(self, decision: RouteDecision, state: AgentState) -> Optional[ToolResult]:
        dispatcher = self._dispatcher
        if dispatcher is None or not dispatcher.policy.can_call():
            return None

        city = decision.city or state.get_conversation_memory("last_city")
        if not city:
            try:
                from src.geo import resolver
                ctx = resolver.resolve(state.query or "")
                city = ctx.city if ctx else None
            except Exception:
                city = None
        if not city:
            return ToolResult(
                tool_name=self.tool_name(),
                success=False,
                error="請問您想查詢哪個縣市的餐廳？",
                error_type="missing_location",
                retryable=False,
            )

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
        return dispatcher.execute_tool_call(self.tool_name(), args, state, f"restaurant_{dispatcher.policy.count}")


class TransportHandler(ToolHandler):
    def tool_name(self) -> str:
        return "get_transport_info"

    def handles(self, decision: RouteDecision, state: AgentState) -> bool:
        if IntentType.TRANSPORT not in decision.intents:
            return False
        if state.has_called_tool("get_transport_info"):
            return False
        q = (state.query or "").lower()
        transport_keywords = [
            "交通", "路線", "開車", "走路", "騎車", "多久", "多遠", "怎麼去",
            "車程", "路程", "從", "drive", "driving", "route", "transport",
        ]
        if not any(k in q for k in transport_keywords):
            return False
        return True

    def handle(self, decision: RouteDecision, state: AgentState) -> Optional[ToolResult]:
        dispatcher = self._dispatcher
        if dispatcher is None or not dispatcher.policy.can_call():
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
        return dispatcher.execute_tool_call(self.tool_name(), args, state, f"transport_{dispatcher.policy.count}")

    def _extract_od(self, query: str):
        import re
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


class ToolDispatcher:
    """Orchestrates tool handlers with a unified call quota.

    Only WeatherHandler and AttractionHandler are registered: the service
    scope covers Taipei weather and Taipei attractions only.
    """

    HANDLER_ORDER = [
        WeatherHandler,
        AttractionHandler,
    ]

    def __init__(
        self,
        max_tool_calls: int = 2,
        execute_fn: Optional[ExecuteFn] = None,
        retry_policy: Optional[RetryPolicy] = None,
    ):
        self.policy = ToolPolicy(max_tool_calls)
        self.error_handler = ErrorHandler()
        self._execute_fn = execute_fn
        self._handlers: List[ToolHandler] = [h() for h in self.HANDLER_ORDER]
        for handler in self._handlers:
            handler._dispatcher = self  # type: ignore[attr-defined]
        self.results: List[ToolResult] = []
        self.retry_policy = retry_policy or RetryPolicy()

    def can_call(self) -> bool:
        return self.policy.can_call()

    def get_handler(self, tool_name: str) -> Optional[ToolHandler]:
        """Return the registered handler for a tool name (public lookup API)."""
        for handler in self._handlers:
            if handler.tool_name() == tool_name:
                return handler
        return None

    # ------------------------------------------------------------------
    # Single execution entry point
    # ------------------------------------------------------------------

    @staticmethod
    def _normalize_args(args: Dict[str, Any]) -> Dict[str, Any]:
        """Return a normalized copy of args (language applied, sorted)."""
        normalized = dict(args)
        return normalized

    @classmethod
    def make_key(cls, tool_name: str, args: Dict[str, Any]) -> str:
        """Build a deterministic, normalized dedup key.

        Arguments are JSON-parsed/normalized *before* the key is computed so
        that equivalent calls (same values, different key order) share a key,
        and ``language`` (added at execution time) participates in the key.
        """
        normalized = json.dumps(args, sort_keys=True, ensure_ascii=False)
        raw = f"{tool_name}:{normalized}"
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]

    def execute_tool_call(
        self,
        name: str,
        args: Dict[str, Any],
        state: AgentState,
        call_id: Optional[str] = None,
    ) -> ToolResult:
        """Execute a single tool call through the unified entry point.

        Enforces the call quota, de-duplicates by normalized key, serves
        cached results for repeats, runs through ``execute_fn``, classifies
        errors via :class:`ErrorHandler`, and records the call/result in
        ``state``. Returns a :class:`ToolResult`.
        """
        call_id = call_id or f"{name}_{self.policy.count}"

        # Ensure language is part of the execution args so the dedup key is
        # stable across the LLM path (raw args) and the handler path (args
        # already carry language).
        exec_args = dict(args)
        exec_args.setdefault("language", getattr(state, "language", None) or "zh-TW")

        key = self.make_key(name, exec_args)
        executed_keys = state.metadata.setdefault("executed_tool_keys", set())
        tool_cache = state.metadata.setdefault("_tool_cache", {})

        if key in executed_keys:
            cached = tool_cache.get(key)
            if isinstance(cached, dict):
                state.add_tool_call(name, exec_args, call_id)
                state.add_tool_result(name, exec_args, cached, call_id)
                state.add_message(
                    "tool", json.dumps(cached, ensure_ascii=False), tool_call_id=call_id
                )
                return ToolResult(
                    tool_name=name,
                    success=bool(cached.get("success", False)),
                    data=cached,
                    error=cached.get("message"),
                    error_type=cached.get("error_type"),
                    retryable=bool(cached.get("retryable", False)),
                    call_id=call_id,
                    args=exec_args,
                )
            # Executed before but not cached: skip without recounting.
            return ToolResult(
                tool_name=name,
                success=False,
                error="duplicate_call",
                error_type="duplicate_call",
                retryable=False,
                call_id=call_id,
                args=exec_args,
            )

        if not self.policy.can_call():
            res_dict = {
                "success": False,
                "error_type": "tool_call_limit",
                "message": "已達工具呼叫上限，停止進一步呼叫。",
                "retryable": False,
            }
            state.add_tool_call(name, exec_args, call_id)
            state.add_tool_result(name, exec_args, res_dict, call_id)
            state.add_message("tool", json.dumps(res_dict, ensure_ascii=False), tool_call_id=call_id)
            return ToolResult(
                tool_name=name,
                success=False,
                error="tool_call_limit",
                error_type="tool_call_limit",
                retryable=False,
                call_id=call_id,
                args=exec_args,
            )

        try:
            with trace_tool_call(name, exec_args):
                result = self._call_tool(name, exec_args)
            res_dict = _normalize_result(result)
        except Exception as exc:
            err_info = self.error_handler.handle_tool_error(name, exc, exec_args)
            res_dict = {
                "success": False,
                "error_type": err_info.category.value,
                "message": err_info.message,
                "retryable": err_info.retryable,
            }

        self.policy.increment()
        executed_keys.add(key)
        tool_cache[key] = res_dict

        state.add_tool_call(name, exec_args, call_id)
        state.add_tool_result(name, exec_args, res_dict, call_id)
        state.add_message("tool", json.dumps(res_dict, ensure_ascii=False), tool_call_id=call_id)

        return ToolResult(
            tool_name=name,
            success=bool(res_dict.get("success", False)),
            data=res_dict,
            error=cast(Optional[str], res_dict.get("message")),
            error_type=cast(Optional[str], res_dict.get("error_type")),
            retryable=bool(res_dict.get("retryable", False)),
            call_id=call_id,
            args=exec_args,
        )

    def retry_tool_call(
        self,
        name: str,
        args: Dict[str, Any],
        state: AgentState,
        call_id: Optional[str] = None,
    ) -> ToolResult:
        """Retry a previously executed tool call with retry policy.

        Clears the dedup key and cached result for the given (name, args)
        before re-executing via ``execute_tool_call``.  Quota and dedup are
        still enforced by ``execute_tool_call`` itself, so retries count
        against the same quota as any other call.

        Uses RetryPolicy for retry limits and backoff strategy.
        """
        # Check if we've exceeded retry limits for this tool
        retry_key = f"retry_count_{self.make_key(name, args)}"
        retry_count = state.metadata.get(retry_key, 0)
        max_retries = self.retry_policy.max_attempts - 1  # 2 retries for tools

        if retry_count >= max_retries:
            logger.warning(
                "Retry limit exceeded for %s (max %d retries)", name, max_retries
            )
            # Return a failed result
            return ToolResult(
                tool_name=name,
                success=False,
                data=None,
                error=f"Retry limit exceeded (max {max_retries})",
                error_type="retry_limit_exceeded",
                retryable=False,
                call_id=call_id or "",
                args=args,
            )

        # Increment retry counter
        state.metadata[retry_key] = retry_count + 1

        exec_args = dict(args)
        exec_args.setdefault("language", getattr(state, "language", None) or "zh-TW")
        key = self.make_key(name, exec_args)

        executed_keys = state.metadata.setdefault("executed_tool_keys", set())
        tool_cache = state.metadata.setdefault("_tool_cache", {})

        executed_keys.discard(key)
        tool_cache.pop(key, None)

        # Apply backoff if not the first retry
        if retry_count > 0:
            delay = self.retry_policy.delay_for(retry_count - 1)
            logger.info("Retrying %s after %.1fs delay (attempt %d/%d)",
                       name, delay, retry_count + 1, max_retries)
            import time
            time.sleep(delay)

        return self.execute_tool_call(name, exec_args, state, call_id)

    def _call_tool(self, name: str, args: Dict[str, Any]) -> Any:
        if self._execute_fn is not None:
            return self._execute_fn(name, args)
        return _default_call_tool(name, args)

    # ------------------------------------------------------------------
    # Intent-based routing (convenience over execute_tool_call)
    # ------------------------------------------------------------------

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
            result = handler.handle(decision, state)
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
