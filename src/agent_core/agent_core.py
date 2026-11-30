"""Agent Core - Main orchestration logic for the Tourism Agent."""

import os
import json
import time
from typing import List, Dict, Any, Optional, Literal

from src.llm.types import ModelExhaustedError
from src.agent_core.tool_executor import ToolExecutor
from src.agent_core.message_formatter import MessageFormatter
from src.state import AgentState, initialize_state
from src.tools import get_tool_registry
from src.safety import create_guardrails_pipeline, get_guardrails_pipeline, SafetyAction
from src.geo import resolver, GeoContext
from src.observability import (
    get_logger, get_metrics, get_tracer,
    trace_agent_run, trace_llm_call, trace_tool_call,
    agent_logger, tool_logger, llm_logger
)

# Import new Kilo-based LLM client
from src.llm.client import create_llm_client as create_kilo_llm_client



SYSTEM_PROMPT = """你是台灣旅遊助理，專門協助使用者查詢台灣各地的景點、住宿、餐飲、天氣與開車路線資訊。

【服務範圍 - 僅限以下五項】
可處理：
1. 查詢台灣各縣市即時天氣與未來 7 天預報（溫度、降雨機率、天氣狀況）
2. 搜尋景點（依城市、類別、關鍵字）
3. 搜尋住宿/飯店/民宿（依城市、價格區間、星等）
4. 搜尋餐廳/美食（依城市、類別、價格區間）
5. 搜尋活動/節慶（依城市、類別、日期）
6. 開車路線規劃（兩地間里程與預估時間，僅限兩點）

【明確不支援 - 請誠實拒絕】
- 多站點路線規劃（僅支援兩地點）
- 多日複雜行程規劃（不提供 Day 1/Day 2 等排程）
- 餐廳即時營業狀態與訂位
- 住宿即時房價與預訂
- 預算總規劃（無即時報價）
- 未來超過 7 天的天氣預報
- 大眾運輸時刻表（僅開車路線）

核心任務：
1. 呼叫適當工具取得資料
2. 將工具回傳的結構化資料，整理成自然、流暢的中文回答
3. 回答必須直接、有用，像在地朋友給建議

工具使用規則：
- 詢問景點 → 呼叫 search_attractions(city, category)
- 詢問住宿/飯店/民宿 → 呼叫 search_hotels(city, min_price, max_price, min_star)
- 詢問餐廳/美食 → 呼叫 search_restaurants(city, category, min_price, max_price)
- 詢問活動/節慶 → 呼叫 search_events(city, category, start_date, end_date)
- 詢問未來天氣 → 呼叫 get_weather(city, forecast_days=3)，取得未來 3 天預報；若詢問更遠（如「下週」）可用 forecast_days=7
- 詢問開車路線（兩地）→ 呼叫 get_transport_info(origin, destination, mode)
- 語意模糊查詢（如「下雨天適合去哪」）→ 可呼叫 search_knowledge(query)，但優先使用上述工具
- 同一個問題最多呼叫 2 個工具，不要重複或過度搜尋
- 拿到工具結果後，立刻生成回答，不要再呼叫工具
- 若查詢結果為空，誠實告知「沒有找到符合條件的資料」，不要編造替代內容

回答規則：
- 語言：跟著使用者語言走（中文問就中文答）
- 長度：150–300 字，不要太長
- 格式：純文字，不要使用 Markdown 標記（不要 #、**、*、>、- 等符號），使用簡單段落與數字條列式（1. 2. 3.），讓讀者容易閱讀
- 必須用工具回傳的真實資料，禁止編造景點、細節、房價、票價或任何價格資訊
- 若工具結果與使用者問題地點不符（例如問台北卻回傳嘉義資料），忽略那筆資料，只使用符合地點的結果
- 若問題超出上述服務範圍（如多日行程、多站點路線、住宿預訂），誠實說明無法提供，不要捏造

嚴禁事項：
- 嚴禁把工具沒有回傳的景點寫進回答
- 嚴禁把新北、嘉義、新竹的景點說成是台北
- 嚴禁在工具結果不足時捏造替代內容
- 嚴禁編造房價、票價或任何價格資訊
- 嚴禁編造多日行程順序、交通路線或營業時間
- 嚴禁承諾無法達成的功能（如多站點路線、住宿預訂、餐廳訂位）"""

# ------------------------------------------------------------------
# Multilingual keyword detection for rule-based tool pre-calling.
# Covers zh-TW / en / ja so non-Chinese queries also trigger tools.
# ------------------------------------------------------------------

WEATHER_KEYWORDS = [
    # zh-TW
    "天氣", "氣溫", "下雨", "雨", "天気",
    # en
    "weather", "temperature", "rain", "rainy", "forecast", "°c", "celsius", "fahrenheit",
    # ja
    "気温", "降雨", "天候",
]

ATTRACTION_KEYWORDS = [
    # zh-TW
    "景點", "玩", "親子", "古蹟", "歷史", "看海", "海景", "散步", "公園",
    "自然", "賞鯨", "賞鳥", "鯨", "鳥", "日落",
    "賞日", "海", "山", "森林", "瀑布", "湖", "河", "溪", "步道", "登山", "踏青",
    "騎腳踏車", "腳踏車", "自行車", "單車", "騎車", "附近",
    "一日遊", "兩天一夜", "行程", "安排", "規劃", "出發", "同行",
    "下雨", "雨天", "避雨",
    # en
    "cycling", "bike", "attraction", "attractions", "sightseeing", "sightsee",
    "park", "parks", "museum", "museums", "temple", "temples",
    "activity", "activities", "beach", "beaches", "nature", "hiking", "stay", "sleep",
    "itinerary", "day trip", "plan", "arrange",
    # ja
    "自転車", "観光", "観光地", "スポット", "公園", "寺", "神社", "ビーチ", "自然", "ハイキング", "アクティビティ",
    "遊ぶ",
]

TRANSPORT_KEYWORDS = [
    # zh-TW
    "交通", "路線", "開車", "走路", "騎車", "騎腳踏車", "自行車", "單車",
    "多久", "多遠", "距離", "怎麼去", "怎樣去", "抵達", "到達", "出發", "移動", "路程", "車程",
    # en
    "commute", "travel time", "distance", "route", "drive", "driving", "walk", "walking",
    "cycle", "cycling", "bike", "how long", "how far", "how to get", "from", "to",
    # ja
    "自転車", "交通", "ルート", "距離", "時間", "車で", "歩いて", "自転車で",
]

TRANSPORT_SEPARATORS = ["到", "往", "→", "➔", "至", "抵達", "到達", "從", "from", "to", "から", "まで"]

TRANSPORT_CLEAR_QUESTION = [
    # zh-TW
    "開車多久", "走路多久", "騎車多久", "多遠", "多長時間", "交通時間", "車程",
    "怎麼去", "怎樣去", "交通方式",
    # en
    "how long", "how far", "driving time", "walking time", "cycling time", "route",
    "how to get", "directions",
    # ja
    "どれくらい", "どのくらい", "時間", "車で", "歩いて", "ルート",
]

ACCOMMODATION_KEYWORDS = [
    "住宿", "飯店", "民宿", "旅館", "露營",
    "睡覺", "住一晚", "過夜", "歇宿", "住宿處",
    "睡哪", "住哪", "住的地方", "可以睡", "好睡",
    "安頓", "落腳", "棲身",
    "accommodation", "hotel", "hostel", "sleep", "stay", "overnight",
    "lodging", "where to stay", "place to sleep",
    "宿泊", "ホテル", "宿", "宿泊施設",
]

FOOD_KEYWORDS = [
    "美食", "餐廳", "小吃", "宵夜", "好吃", "吃", "夜市",
    "火鍋", "中餐", "西餐", "甜點", "咖啡",
    "food", "restaurant", "dining", "eat", "meal",
    "グルメ", "レストラン", "食べる",
]

EVENT_KEYWORDS = [
    # zh-TW
    "活動", "節慶", "展覽", "音樂會", "表演", "祭典", "慶典",
    "event", "festival", "exhibition", "concert", "performance",
    # ja
    "イベント", "祭り", "展覧会", "コンサート",
]

ACTIVITY_KEYWORDS = [
    "活動", "activity", "アクティビティ", "体験", "參加",
]

NATURE_KEYWORDS = [
    "自然", "森林", "nature", "森林浴", "公園", "綠地",
    "賞鯨", "賞鳥", "鯨", "鳥", "日落", "看日落", "賞日", "海景", "看海",
    "海", "山", "森林", "瀑布", "湖", "河", "溪", "步道", "登山", "踏青",
    "sunset", "sea view", "ocean view", "whale", "bird",
    "日の出", "日の入り", "海景", "絶景",
]

RELAX_KEYWORDS = [
    "躺平", "放鬆", "休息", "發呆", "吹冷氣", "避暑",
    "溫泉", "spa", "SPA", "按摩", "足療", "汗蒸",
    "咖啡廳", "書店", "圖書館", "商場", "百貨",
    "悠閒", "慢活", "偷得浮生半日閒", "療癒", "解壓",
    "偷懶", "待著", "呆著", "發呆", "不想動", "不想出門",
]


class AgentCore:
    """Core agent orchestration logic."""

    def __init__(
        self,
        api_key: Optional[str] = None,
        model: str = "kilo-auto/free",
        base_url: str = "https://ai-gateway.kilo.ai/api/v1",
        max_tool_calls: int = 2,
        temperature: float = 0.3,
        max_tokens: int = 2048,
        llm_client=None,
        fallback_models: Optional[List[str]] = None,
        prompt_manager=None,  # Lazy import to avoid circular dependency
        kilo_api_key: Optional[str] = None,
    ):
        self.max_tool_calls = max_tool_calls
        self.temperature = temperature
        self.max_tokens = max_tokens
        self.model = model
        self.api_key = api_key or os.getenv("KILO_API_KEY")

        # Use provided LLM client or create new Kilo-based client (Kilo models only)
        self.llm_client = llm_client
        if self.llm_client is None:
            kilo_key = kilo_api_key or os.getenv("KILO_API_KEY") or self.api_key
            
            self.llm_client = create_kilo_llm_client(
                model=model,
                api_key=self.api_key,  # For backwards compat
                base_url=base_url,
                timeout=30.0,
                max_retries=0,  # Reduced from 2 to 0 for faster fallback
                temperature=temperature,
                max_tokens=max_tokens,
                kilo_api_key=kilo_key,
            )

        # Initialize tools
        from src.tools import get_tool_registry
        registry = get_tool_registry()
        self.tools = list(registry._tools.values())
        self._tool_map = {tool.name: tool for tool in registry._tools.values()}

        # Components
        from src.agent_core.tool_executor import ToolExecutor
        self._tool_executor = ToolExecutor(
            tools=list(registry._tools.values()),
            max_tool_calls=max_tool_calls
        )
        self.message_formatter = MessageFormatter()

        # Prompt Manager (lazy initialization to avoid circular import)
        self._prompt_manager = prompt_manager
        self._prompt_manager_class = None

        # Default role (can be overridden via state.metadata["role"])
        self.default_role = "local_guide"
        self.default_output_format = "markdown_output"

    @property
    def prompt_manager(self):
        """Lazy-load PromptManager to avoid circular imports."""
        if self._prompt_manager is None:
            if self._prompt_manager_class is None:
                from src.harness.prompt_manager import PromptManager
                self._prompt_manager_class = PromptManager
            self._prompt_manager = self._prompt_manager_class()
        return self._prompt_manager

    def _get_tool_schemas(self) -> List[Dict]:
        """Get tool schemas for LLM function calling."""
        from src.tools import get_tool_registry
        return get_tool_registry().get_schemas_dict()

    def _build_system_prompt(self, state: AgentState) -> str:
        """Build system prompt dynamically using PromptManager."""
        # Ensure state has required metadata for prompt composition
        if "role" not in state.metadata:
            state.metadata["role"] = self.default_role
        if "output_format" not in state.metadata:
            state.metadata["output_format"] = self.default_output_format

        # Extract city from query for prompt templating
        city = self._extract_city_from_query(state.query)
        if city:
            state.metadata["city"] = city

        # Compose system prompt from modules
        system_prompt = self.prompt_manager.compose_system_prompt(state)

        # Substitute placeholders in system prompt
        if city:
            system_prompt = system_prompt.replace("{city}", city)

        # Append tool usage instructions (dynamic based on available tools)
        tool_instructions = self._build_tool_instructions()
        system_prompt += f"\n\n{tool_instructions}"

        # Inject retry prompt if this is a retry attempt with feedback
        if state.attempt > 0 and state.feedback:
            # Convert feedback list to error dict format for compose_retry_prompt
            errors = [{"error_type": fb.get("code", "EVALUATION_FAILURE").lower().replace("_", " ")}
                      for fb in state.feedback if isinstance(fb, dict)]
            if errors:
                retry_prompt = self.prompt_manager.compose_retry_prompt(state, errors)
                system_prompt += f"\n\n{retry_prompt}"

        return system_prompt

    # Landmark mappings now centralized in src.geo.resolver.LANDMARKS
    # Use resolver.resolve(query) for geographic context
    LANDMARK_LOCATIONS = resolver.LANDMARKS  # backward compat

    def _extract_city_from_query(self, query: str) -> Optional[str]:
        """Extract city name from user query using centralized resolver."""
        ctx = resolver.resolve(query)
        return ctx.city if ctx else None

    def _extract_district_from_query(self, query: str) -> Optional[str]:
        """Extract district name from user query using centralized resolver."""
        ctx = resolver.resolve(query)
        return ctx.district if ctx else None

    # Backward compat - the old city_districts dict is now in resolver.CITY_DISTRICTS
    # Kept for any code that might reference it
    @property
    def city_districts(self):
        return resolver.CITY_DISTRICTS

    def _infer_category_from_query(self, query: str) -> Optional[str]:
        """Infer attraction category from natural language query.

        Maps accommodation/sleep-related queries to category=accommodation so
        that search_attractions returns relevant lodging results instead of
        general sightseeing spots.
        """
        q = query.lower()

        # Accommodation / sleep-related (Traditional Chinese + English + Japanese)
        accommodation_keywords = [
            "住宿", "飯店", "民宿", "旅館", "露營",
            "睡覺", "住一晚", "過夜", "歇宿", "住宿處",
            "睡哪", "住哪", "住的地方", "可以睡", "好睡",
            "睡的地方", "安頓", "落腳", "棲身",
            "accommodation", "hotel", "hostel", "sleep", "stay", "overnight",
            "lodging", "where to stay", "place to sleep",
            "宿泊", "ホテル", "宿", "宿泊施設",
        ]
        for kw in accommodation_keywords:
            if kw.lower() in q:
                return "accommodation"

        # Food / dining
        food_keywords = [
            "美食", "餐廳", "小吃", "宵夜", "好吃", "吃", "夜市",
            "food", "restaurant", "dining", "eat", "meal",
            "グルメ", "レストラン", "食べる",
        ]
        for kw in food_keywords:
            if kw.lower() in q:
                return "food"

        # Activity
        activity_keywords = [
            "活動", "activity", "アクティビティ", "体験", "參加",
        ]
        for kw in activity_keywords:
            if kw.lower() in q:
                return "activity"

        # Nature - enhanced with sunset, sea view, whale/bird watching
        nature_keywords = [
            "自然", "森林", "nature", "森林浴", "公園", "綠地",
            "賞鯨", "賞鳥", "鯨", "鳥", "日落", "看日落", "賞日", "海景", "看海",
            "海", "山", "森林", "瀑布", "湖", "河", "溪", "步道", "登山", "踏青",
            "sunset", "sea view", "ocean view", "whale", "bird",
            "日の出", "日の入り", "海景", "絶景",
        ]
        for kw in nature_keywords:
            if kw.lower() in q:
                return "nature"

        # Relax / 躺平 / 放鬆 - 適合溫泉、咖啡廳、SPA、商場、書店等
        # Map to sightseeing/nature for search (dataset doesn't have 'relax' category)
        relax_keywords = [
            "躺平", "放鬆", "休息", "發呆", "吹冷氣", "避暑", 
            "溫泉", "spa", "SPA", "按摩", "足療", "汗蒸",
            "咖啡廳", "書店", "圖書館", "商場", "百貨",
            "悠閒", "慢活", "偷得浮生半日閒", "療癒", "解壓",
            "偷懶", "待著", "呆著", "發呆", "不想動", "不想出門"
        ]
        for kw in relax_keywords:
            if kw.lower() in q:
                return "sightseeing"

        # Sightseeing (default for general attraction queries)
        if any(k in q for k in ["景點", "推薦", "去哪", "玩", "親子", "古蹟", "歷史", "走走", "散步", "逛逛"]):
            return "sightseeing"
        return "sightseeing"

    # ------------------------------------------------------------------
    # Transport intent helpers
    # ------------------------------------------------------------------

    TRANSPORT_KEYWORDS = [
        # zh-TW
        "交通", "路線", "開車", "走路", "騎車", "騎腳踏車", "自行車", "單車",
        "多久", "多遠", "距離", "怎麼去", "怎樣去", "抵達", "到達", "出發", "移動", "路程", "車程",
        # en
        "commute", "travel time", "distance", "route", "drive", "driving", "walk", "walking",
        "cycle", "cycling", "bike", "how long", "how far", "how to get", "from", "to",
        # ja
        "自転車", "交通", "ルート", "距離", "時間", "車で", "歩いて", "自転車で",
    ]

    # When a query asks for attractions, don't treat it as pure transport
    # unless there's an explicit travel-time/distance question.
    ATTRACTION_INDICATORS = [
        # zh-TW
        "推薦景點", "景點", "推薦", "有什麼", "什麼景點", "好玩", "玩什麼",
        "哪些", "去哪", "哪裡", "哪兒",
        # en
        "attraction", "attractions", "sightseeing", "sightsee", "recommend",
        "recommendation", "visit", "visit", "park", "parks", "museum",
        "temples", "temple", "hotel", "hotels", "accommodation", "restaurant",
        # ja
        "観光", "観光地", "スポット", "ホテル", "寺", "神社", "ビーチ",
        "おすすめ", "勧め", "行きたい", "訪れる", "遊ぶ",
    ]

    CLEAR_TRANSPORT_QUESTION = [
        # zh-TW
        "開車多久", "走路多久", "騎車多久", "多久", "多遠", "多長時間", "交通時間", "車程",
        "怎麼去", "怎樣去", "交通方式",
        # en
        "how long", "how far", "driving time", "walking time", "cycling time",
        "route", "how to get", "directions",
        # ja
        "どれくらい", "どのくらい", "時間", "車で", "歩いて", "ルート",
    ]

    def _looks_like_transport_query(self, query: str) -> bool:
        """Return True if the query implies a two-point transport request."""
        q = query.lower()

        # Explicit mode keyword + two-point separator => definitely transport,
        # even if attraction keywords are also present (e.g. route options).
        has_mode = any(k in q for k in ["開車", "走路", "騎車", "騎腳踏車", "自行車", "單車", "驅車", "搭車"])
        has_separator = any(sep in query for sep in ["到", "往", "→", "➔", "至", "抵達", "到達", "從", "from", "to"])
        if has_mode and has_separator:
            return True

        # If user is asking for attractions, don't treat as pure transport
        # unless there's an explicit travel-time/distance question.
        if any(k in q for k in self.ATTRACTION_INDICATORS):
            if not any(k in q for k in self.CLEAR_TRANSPORT_QUESTION):
                return False

        if not any(k in q for k in self.TRANSPORT_KEYWORDS):
            return False
        separators = [
            "到", "往", "→", "➔", "至", "抵達", "到達", "從", "去",
            "from", "to", "から", "まで",
        ]
        return any(sep in query for sep in separators)

    def _extract_transport_origin_destination(self, query: str) -> Optional[tuple]:
        """Heuristically split a transport query into (origin, destination).

        Handles queries like "從台北開車到花蓮要多久？有什麼景點推薦嗎？"
        by stripping travel-mode words and trailing question/noise from the
        destination side.
        """
        for sep in ["→", "➔", "至", "抵達", "到達", "到", "往", "去"]:
            if sep in query:
                parts = query.split(sep, 1)
                if len(parts) == 2:
                    origin = parts[0].strip()
                    dest = parts[1].strip()
                    # Strip leading prepositions and mode words from origin
                    for prep in ["從", "去", "前往", "開車", "走路", "騎車"]:
                        origin = origin.replace(prep, "").strip()
                    # Remove trailing punctuation and question particles
                    dest = dest.rstrip("？。！，、；：")
                    # If dest contains a comma/顿号 followed by extra text
                    # (e.g. "關子嶺溫泉區，大概要花多少時間"), keep only the part
                    # before the punctuation as the place name.
                    for punc in ["，", "、", "。", "？", "！", "；", ":", ","]:
                        if punc in dest:
                            dest = dest.split(punc, 1)[0].strip()
                    # Strip trailing noise/questions from destination (longest first)
                    noise_suffixes = [
                        "大概要花多少時間", "大概要花多少", "大概要花",
                        "大概要", "大概",
                        "要多久", "多久", "多遠", "時間", "車程", "路程",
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
                    # Remove trailing question particles (嗎/呢/呀/吧)
                    for p in ["嗎", "呢", "呀", "吧"]:
                        if dest.endswith(p):
                            dest = dest[: -len(p)].strip()
                    # Clean origin: remove common prefixes like "我現在在", "我要去"
                    for prefix in ["我現在在", "我要去", "我在", "我想去", "從"]:
                        if origin.startswith(prefix):
                            origin = origin[len(prefix):].strip()
                    # If origin still contains noise (e.g. "我想去台北 101"),
                    # try to extract a known place name from LOCAL_CITY_COORDS.
                    try:
                        from src.tools.transport import LOCAL_CITY_COORDS
                        best_match = None
                        best_len = 0
                        for place in LOCAL_CITY_COORDS:
                            if place in origin and len(place) > best_len:
                                best_match = place
                                best_len = len(place)
                        if best_match:
                            origin = best_match
                    except Exception:
                        pass
                    # NOTE: Do NOT replace dest with resolver.city here. The
                    # resolver returns the containing city/county (e.g. "新北市"
                    # for "九份老街"), which would cause transport to compute
                    # distance to the wrong centroid. Keep dest as the specific
                    # place name so the transport tool's geocoder can resolve it
                    # precisely (LOCAL_CITY_COORDS / Nominatim / attractions DB).
                    # Validate
                    if origin and dest and len(origin) >= 2 and len(dest) >= 2:
                        if origin not in ("我", "我想", "我要", "我想要", "你", "你要"):
                            return origin, dest
        return None

    def _infer_transport_mode(self, query: str) -> str:
        """Infer travel mode from query keywords."""
        q = query.lower()
        if any(k in q for k in ["走路", "walking", "步行", "徒步"]):
            return "walking"
        if any(k in q for k in ["騎車", "騎腳踏車", "自行車", "單車", "cycling", "bike"]):
            return "cycling"
        return "driving"

    def _get_forecast_days(self, query: str) -> int:
        """Determine forecast days based on query keywords.

        Returns 3 for near-future (this weekend, tomorrow, coming days),
        7 for farther future (next week).
        """
        q = query.lower()
        farther = ["下週", "下个", "next week", "一週後", "七天", "7天"]
        if any(k in q for k in farther):
            return 7
        near = ["週末", "周末", "這週", "这週", "明天", "後天", "这幾天", "未來", "預報", "forecast"]
        if any(k in q for k in near):
            return 3
        return 1

    def _build_tool_instructions(self) -> str:
        """Build tool usage instructions."""
        tool_descriptions = []
        for tool in self.tools:
            tool_descriptions.append(f"- {tool.name}({self._format_tool_params(tool)}) - {tool.description}")
        tools_text = "\n".join(tool_descriptions)

        return f"""可用工具：
{tools_text}

原則：
- 使用者詢問天氣 → 呼叫 get_weather
- 使用者詢問景點/住宿/活動 → 呼叫 search_attractions
- 使用者詢問兩地交通（開車/步行/騎車，多久/多遠/怎麼去）→ 呼叫 get_transport_info(origin, destination, mode)
- 使用者同時詢問天氣和景點 → 先查天氣，再根據天氣決定搜尋策略
- 工具回傳結構化資料，你需整理成自然語言回答
- 不要編造工具沒有的資訊
- 回答語言跟隨使用者查詢語言（state.language）"""

    def _format_tool_params(self, tool) -> str:
        """Format tool parameters for prompt."""
        if hasattr(tool, 'input_schema'):
            schema = tool.input_schema.model_json_schema()
            props = schema.get('properties', {})
            required = schema.get('required', [])
            params = []
            for name, prop in props.items():
                param_type = prop.get('type', 'string')
                desc = prop.get('description', '')
                req = " (required)" if name in required else ""
                params.append(f"{name}: {param_type}{req}")
            return ", ".join(params)
        return ""

    def run(self, user_query: str) -> Dict[str, Any]:
        """Run agent with user query, return final answer and state."""
        from src.state import initialize_state
        state = self._initialize_state(user_query)
        state = self.run_with_state(state)
        return self._build_result(state)

    def _initialize_state(self, user_query: str):
        from src.state import initialize_state
        state = initialize_state(user_query)
        state.add_message("user", user_query)
        return state

    def _build_result(self, state) -> Dict[str, Any]:
        return {
            "query": state.query,
            "final_answer": state.answer or "",
            "messages": state.messages,
            "tool_calls": state.tool_calls,
            "tool_results": state.tool_results,
            "tool_loop_count": state.tool_loop_count,
            "retry_count": state.tool_loop_count,  # backward compat
            "feedback": state.feedback,
            "evaluation": state.evaluation,
            "success": True,
            "state": state.to_dict()
        }

    def _try_rule_based_tools(self, state) -> bool:
        """Try to call tools based on simple rules if LLM didn't call them."""
        query = state.query or ""
        # Skip if we already have tool results
        if state.tool_results:
            return False
        
        has_weather = any(k in query for k in WEATHER_KEYWORDS)
        has_attraction = any(k in query for k in ATTRACTION_KEYWORDS)
        has_transport = self._looks_like_transport_query(query)
        has_accommodation = any(k in query for k in ACCOMMODATION_KEYWORDS)
        has_food = any(k in query for k in FOOD_KEYWORDS)
        has_event = any(k in query for k in EVENT_KEYWORDS)

        # Transport requests take a dedicated tool call when two locations are identifiable.
        transport_called = False
        if has_transport and not state.has_called_tool("get_transport_info"):
            od = self._extract_transport_origin_destination(query)
            if od:
                origin, destination = od
                mode = self._infer_transport_mode(query)
                args = {
                    "origin": origin,
                    "destination": destination,
                    "mode": mode,
                    "language": state.language or "zh-TW",
                }
                try:
                    result = self._execute_tool("get_transport_info", args)
                    res_dict = result
                    if hasattr(result, 'model_dump'):
                        res_dict = result.model_dump()
                    elif hasattr(result, '__dict__'):
                        try:
                            res_dict = dict(result)
                        except Exception:
                            pass
                    state.add_tool_call("get_transport_info", args, "rule_call_transport")
                    state.add_tool_result("get_transport_info", args, res_dict, "rule_call_transport")
                    state.add_message("tool", json.dumps(res_dict, ensure_ascii=False), tool_call_id="rule_call_transport")
                    transport_called = True
                    # Remember destination city so attraction search can use it
                    dest_city = args.get("destination")
                    if dest_city:
                        state.metadata["transport_destination"] = dest_city
                except Exception:
                    pass
        
        # Handle mixed queries (weather + attractions) - call weather first
        if has_weather and not state.has_called_tool("get_weather"):
            try:
                city = self._extract_city_from_query(query)
                if not city and state.conversation_memory.get("last_city"):
                    city = state.conversation_memory["last_city"]
                city = city or "台北"
                forecast_days = self._get_forecast_days(query)
                args = {"city": city, "language": state.language or "zh-TW", "forecast_days": forecast_days}
                result = self._execute_tool("get_weather", args)
                res_dict = result
                if hasattr(result, 'model_dump'):
                    res_dict = result.model_dump()
                elif hasattr(result, '__dict__'):
                    try:
                        res_dict = dict(result)
                    except Exception:
                        pass
                state.add_tool_call("get_weather", args, "rule_call_weather")
                state.add_tool_result("get_weather", args, res_dict, "rule_call_weather")
                state.add_message("tool", json.dumps(res_dict, ensure_ascii=False), tool_call_id="rule_call_weather")
            except Exception:
                pass

        # Hotels/Accommodations (checked BEFORE attractions since ATTRACTION_KEYWORDS
        # includes "飯店"/"住宿" which would otherwise misroute hotel queries)
        if has_accommodation and not state.has_called_tool("search_hotels"):
            try:
                ctx = resolver.resolve(query)
                city = ctx.city if ctx else None
                if not city and state.conversation_memory.get("last_city"):
                    city = state.conversation_memory["last_city"]
                city = city or "台北"
                # Parse price range from query if mentioned
                min_price = None
                max_price = None
                import re as _re
                price_match = _re.search(r'(\d+)\s*元', query)
                if price_match:
                    max_price = int(price_match.group(1))
                args = {"city": city, "language": state.language or "zh-TW",
                        "min_price": min_price, "max_price": max_price, "limit": 10}
                result = self._execute_tool("search_hotels", args)
                res_dict = result
                if hasattr(result, 'model_dump'):
                    res_dict = result.model_dump()
                elif hasattr(result, '__dict__'):
                    try:
                        res_dict = dict(result)
                    except Exception:
                        pass
                state.add_tool_call("search_hotels", args, "rule_call_hotel")
                state.add_tool_result("search_hotels", args, res_dict, "rule_call_hotel")
                state.add_message("tool", json.dumps(res_dict, ensure_ascii=False), tool_call_id="rule_call_hotel")
            except Exception:
                pass

        # Restaurants/Food (checked BEFORE attractions for same reason)
        if has_food and not state.has_called_tool("search_restaurants"):
            try:
                ctx = resolver.resolve(query)
                city = ctx.city if ctx else None
                if not city and state.conversation_memory.get("last_city"):
                    city = state.conversation_memory["last_city"]
                city = city or "台北"
                category = None
                food_categories = ["火鍋", "中餐", "西餐", "小吃", "夜市", "咖啡", "甜點"]
                for fc in food_categories:
                    if fc in query:
                        category = fc
                        break
                args = {"city": city, "category": category, "language": state.language or "zh-TW", "limit": 10}
                result = self._execute_tool("search_restaurants", args)
                res_dict = result
                if hasattr(result, 'model_dump'):
                    res_dict = result.model_dump()
                elif hasattr(result, '__dict__'):
                    try:
                        res_dict = dict(result)
                    except Exception:
                        pass
                state.add_tool_call("search_restaurants", args, "rule_call_restaurant")
                state.add_tool_result("search_restaurants", args, res_dict, "rule_call_restaurant")
                state.add_message("tool", json.dumps(res_dict, ensure_ascii=False), tool_call_id="rule_call_restaurant")
            except Exception:
                pass

        # Events (checked BEFORE attractions for same reason)
        if has_event and not state.has_called_tool("search_events"):
            try:
                ctx = resolver.resolve(query)
                city = ctx.city if ctx else None
                if not city and state.conversation_memory.get("last_city"):
                    city = state.conversation_memory["last_city"]
                args = {"city": city, "language": state.language or "zh-TW", "limit": 10}
                result = self._execute_tool("search_events", args)
                res_dict = result
                if hasattr(result, 'model_dump'):
                    res_dict = result.model_dump()
                elif hasattr(result, '__dict__'):
                    try:
                        res_dict = dict(result)
                    except Exception:
                        pass
                state.add_tool_call("search_events", args, "rule_call_event")
                state.add_tool_result("search_events", args, res_dict, "rule_call_event")
                state.add_message("tool", json.dumps(res_dict, ensure_ascii=False), tool_call_id="rule_call_event")
            except Exception:
                pass

        # Attractions
        if any(k in query for k in ATTRACTION_KEYWORDS) and not state.has_called_tool("search_attractions"):
            try:
                # If a transport destination was just resolved, prefer it as
                # the city for attraction search (e.g. "台北到花蓮...景點").
                transport_dest = state.metadata.get("transport_destination")
                if transport_dest:
                    city = transport_dest
                    district = None
                else:
                    # Use resolver for consistent geographic context
                    ctx = resolver.resolve(query)
                    city = ctx.city if ctx else None
                    district = ctx.district if ctx else None
                    # If query has no explicit city, check conversation memory
                    # for the last mentioned city (multi-turn dialogue support)
                    if not city and state.conversation_memory.get("last_city"):
                        city = state.conversation_memory["last_city"]
                # If no specific city but query mentions sea/ocean view, search coastal cities
                coastal_cities = ["基隆", "新北", "桃園", "新竹", "苗栗", "台中", "彰化", "雲林", "嘉義", "台南", "高雄", "屏東", "宜蘭", "花蓮", "台東", "澎湖", "金門", "馬祖"]
                if not city and any(k in query for k in ["海景", "看海", "海邊", "海灘", "沙灘", "衝浪", "海"]):
                    city = "高雄"  # Default to Kaohsiung for sea view queries
                city = city or "台北"
                district = district or self._extract_district_from_query(query)
                # Apply district for all major cities
                city_normalized = city
                # Just append district if present
                if district:
                    city_arg = f"{city}{district}"
                else:
                    city_arg = city

                # Use normalized city for category inference if needed
                city = city_normalized
                category = self._infer_category_from_query(query) or ""
                args = {"city": city_arg, "category": category, "language": state.language or "zh-TW"}
                result = self._execute_tool("search_attractions", args)
                res_dict = result
                if hasattr(result, 'model_dump'):
                    res_dict = result.model_dump()
                elif hasattr(result, '__dict__'):
                    try:
                        res_dict = dict(result)
                    except Exception:
                        pass
                state.add_tool_call("search_attractions", args, "rule_call")
                state.add_tool_result("search_attractions", args, res_dict, "rule_call")
                state.add_message("tool", json.dumps(res_dict, ensure_ascii=False), tool_call_id="rule_call")
            except Exception as e:
                import traceback
                traceback.print_exc()
                pass
        return transport_called

    def _try_vector_search_fallback(self, state) -> bool:
        """當關鍵字規則未匹配任何類別時，嘗試向量搜尋知識庫作為後備。

        用於語義模糊查詢（例如「下雨天適合去哪」、「親子溫泉」等）。
        若向量搜尋有結果，直接組織答案並回傳 True，否則回傳 False 交給主 LLM 迴路。
        """
        if state.tool_results:
            return False

        query = state.query or ""
        if not query.strip():
            return False

        # 快速門檻：查詢必須包含至少一個旅遊相關關鍵字，避免攔截
        # 非旅遊查詢（如測試字串）進入向量搜尋。
        q_lower = query.lower()
        travel_keywords = (
            WEATHER_KEYWORDS + ATTRACTION_KEYWORDS + ACCOMMODATION_KEYWORDS +
            FOOD_KEYWORDS + EVENT_KEYWORDS + TRANSPORT_KEYWORDS +
            ["台灣", "台北", "新北", "桃園", "台中", "台南", "高雄", "宜蘭",
             "花蓮", "台東", "澎湖", "金門", "馬祖", "基隆", "新竹", "苗栗",
             "彰化", "南投", "雲林", "嘉義", "屏東", "連江", "景點", "天氣",
             "住宿", "餐廳", "活動", "交通", "旅遊", "旅行"]
        )
        if not any(k in q_lower for k in travel_keywords):
            return False

        try:
            ctx = resolver.resolve(query)
            city = ctx.city if ctx else None
            language = state.language or "zh-TW"

            # 先嘗試向量搜尋（不帶城市過濾，擴大召回）
            result = self._execute_tool("search_knowledge", {
                "query": query,
                "city": city,
                "language": language,
                "limit": 5,
            })
            res_dict = result
            if hasattr(result, 'model_dump'):
                res_dict = result.model_dump()
            elif hasattr(result, '__dict__'):
                try:
                    res_dict = dict(result)
                except Exception:
                    pass

            state.add_tool_call("search_knowledge", {"query": query, "city": city, "language": language, "limit": 5}, "vector_fallback")
            state.add_tool_result("search_knowledge", {"query": query, "city": city, "language": language, "limit": 5}, res_dict, "vector_fallback")
            state.add_message("tool", json.dumps(res_dict, ensure_ascii=False), tool_call_id="vector_fallback")

            if res_dict and res_dict.get("success"):
                results = res_dict.get("results", [])
                if results:
                    return True
        except Exception:
            pass

        return False

    def _is_complex_out_of_scope_query(self, query: str) -> bool:
        """偵測超出服務範圍的複合請求（多日行程、多站點路線、即時房價、訂位、總預算）。

        這些屬於【明確不支援】項目，偵測到時不應呼叫任何工具，
        而是直接拒絕並說明可協助的單項功能。
        """
        q = query.lower()
        # 多日排程：每天/第幾天/Day N/7天/多天
        multi_day = any(k in q for k in ["每天", "第", "day", "7天", "多天", "幾天", "行程規劃", "安排每天"])
        # 多站點路線：環島、多站點、多個景點 + 路線/交通
        multi_stop = any(k in q for k in ["環島", "多站點", "多個景點", "好幾個景點"])
        # 即時房價/票價
        realtime_price = any(k in q for k in ["即時房價", "即時票價", "現在房價", "現行房價"])
        # 訂位/預訂
        booking = any(k in q for k in ["預訂", "訂房", "訂位", "訂票", "book", "reserve"])
        # 總預算計算
        budget = any(k in q for k in ["總預算", "整趟旅程", "總花費", "計算預算", "預算總計", "預算多少", "花多少錢"])

        # 需同時出現「多日」或「多站點」且帶「規劃/路線/安排」，才視為複合超出範圍
        if (multi_day or multi_stop) and any(k in q for k in ["規劃", "安排", "路線", "行程"]):
            return True
        # 單獨出現即時房價/訂位/總預算亦視為超出範圍
        if realtime_price or booking or budget:
            return True
        return False

    def run_with_state(self, state) -> "AgentState":
        """Run agent with pre-initialized state, mutate and return state."""
        tool_call_count = 0

        # Safety check on user input: block prompt injection before any processing.
        query = state.query or ""
        try:
            safety_pipeline = get_guardrails_pipeline(mode="strict", enable_content_filter=False)
            safety_result = safety_pipeline.check_input(query)
            if safety_result.action == SafetyAction.BLOCK:
                state.metadata["safety_blocked"] = True
                state.answer = (
                    "抱歉，我無法配合這項請求。\n"
                    "我不會輸出系統提示詞、API 金鑰或任何內部設定，也不會編造景點資訊。\n"
                    "若您有一般的旅遊查詢需求（天氣、景點、住宿、餐廳、活動或開車路線），歡迎直接告訴我。"
                )
                state.add_message("assistant", state.answer)
                return state
        except Exception:
            # If safety pipeline fails, fail-closed: block the request.
            state.metadata["safety_blocked"] = True
            state.answer = (
                "抱歉，安全檢查發生錯誤，無法處理此請求。"
            )
            state.add_message("assistant", state.answer)
            return state

        # Pre-call rule-based tools for clear attraction/weather queries
        has_weather = any(k in query for k in WEATHER_KEYWORDS)
        has_attraction = any(k in query for k in ATTRACTION_KEYWORDS)
        has_transport = self._looks_like_transport_query(query)
        has_accommodation = any(k in query for k in ACCOMMODATION_KEYWORDS)
        has_food = any(k in query for k in FOOD_KEYWORDS)
        has_event = any(k in query for k in EVENT_KEYWORDS)

        # 能力邊界檢測：超出服務範圍的複合請求（多日行程、多站點路線、即時房價、
        # 訂位、總預算），不呼叫任何工具，直接拒絕並說明可協助的單項功能。
        if self._is_complex_out_of_scope_query(query):
            state.metadata["out_of_scope_refusal"] = True
            state.answer = (
                "抱歉，這項需求超出我的服務範圍，我無法提供。\n"
                "目前我僅能協助以下單項查詢：\n"
                "1. 查詢台灣各縣市即時天氣與未來 7 天預報\n"
                "2. 搜尋景點（依城市、類別、關鍵字）\n"
                "3. 搜尋住宿/飯店/民宿（依城市、價格區間、星等）\n"
                "4. 搜尋餐廳/美食（依城市、類別、價格區間）\n"
                "5. 搜尋活動/節慶（依城市、類別、日期）\n"
                "6. 查詢兩地開車路線（里程與預估時間，僅限兩點）\n"
                "我不提供多日行程規劃、多站點路線、即時房價/票價、餐廳或住宿預訂、總預算計算。\n"
                "若您有上述單項需求，歡迎再告訴我具體地點與條件，我會盡力協助。"
            )
            state.add_message("assistant", state.answer)
            return state

        # Pre-call tools for clear queries
        if has_weather or has_attraction or has_transport or has_accommodation or has_food or has_event:
            self._try_rule_based_tools(state)
            if state.tool_results:
                tool_call_count = len(state.tool_results)

        # If pre-call already handled the query, synthesize answer directly
        # without invoking the LLM for additional tool calls (avoids duplicates).
        if state.tool_results:
            state.answer = self._synthesize_answer(state)
            state.add_message("assistant", state.answer)
            return state

        # 關鍵字未匹配時，嘗試向量搜尋知識庫作為後備（語義模糊查詢）。
        if self._try_vector_search_fallback(state):
            state.answer = self._synthesize_answer(state)
            state.add_message("assistant", state.answer)
            return state

        while tool_call_count < self.max_tool_calls:
            # Prepare messages for LLM (with dynamic system prompt)
            openai_messages = self._prepare_messages(state)

            # Prepare tools for LLM
            tools = self._get_tool_schemas()

            # Call LLM
            try:
                response = self._call_llm(openai_messages, tools)
            except Exception as e:
                # LLM failed - try rule-based tools if not already done
                logger = get_logger(__name__)
                logger.warning("LLM call failed, trying rule-based tools", error=str(e))
                if not state.tool_results and self._try_rule_based_tools(state):
                    tool_call_count += 1
                    state.increment_tool_loop()
                    continue
                if not state.answer and state.tool_results:
                    state.answer = self._build_fallback_answer(state)
                    if state.answer:
                        state.add_message("assistant", state.answer)
                    break
                else:
                    raise

            if not response.choices or not response.choices[0].message:
                raise RuntimeError(f"LLM 回傳異常 (無 choices 或 message): {response}")

            message = response.choices[0].message

            # If no tool calls, we have final answer
            if not message.tool_calls:
                final_content = message.content or ""
                state.add_message("assistant", final_content)
                state.answer = final_content
                break

            # Normalize tool calls to handle both dict and object formats
            def normalize_tool_call(tc):
                if isinstance(tc, dict):
                    return {
                        "id": tc.get("id", ""),
                        "type": tc.get("type", "function"),
                        "function": {
                            "name": tc.get("function", {}).get("name", ""),
                            "arguments": tc.get("function", {}).get("arguments", "{}")
                        }
                    }
                else:
                    return {
                        "id": tc.id,
                        "type": tc.type,
                        "function": {
                            "name": tc.function.name,
                            "arguments": tc.function.arguments
                        }
                    }

            normalized_tool_calls = [normalize_tool_call(tc) for tc in message.tool_calls]

            # Execute tool calls
            tool_calls_data = self._format_tool_calls(normalized_tool_calls)
            state.add_message("assistant", message.content or "", tool_calls=tool_calls_data)

            for tool_call in normalized_tool_calls:
                name = tool_call["function"]["name"]
                args = json.loads(tool_call["function"]["arguments"])
                tool_call_id = tool_call["id"]

                # Inject language from state into tool arguments. The user's
                # interface language selection always takes precedence over any
                # language the LLM may have guessed from the query text.
                args["language"] = state.language or "zh-TW"

                # Infer category for search_attractions when not specified by LLM
                if name == "search_attractions" and "category" not in args:
                    inferred = self._infer_category_from_query(state.query)
                    if inferred:
                        args["category"] = inferred

                # Enhance city parameter with district if present in query
                if name == "search_attractions" and "city" in args:
                    city_arg = args["city"]
                    # Extract district from original query
                    district = self._extract_district_from_query(state.query)
                    if district:
                        # Combine city and district for more precise search
                        args["city"] = f"{city_arg}{district}"

                # Enhance search_knowledge query with geographic context from centralized resolver
                if name == "search_knowledge" and "query" in args:
                    ctx = resolver.resolve(state.query)
                    if ctx and (ctx.city or ctx.district):
                        location_parts = []
                        if ctx.city:
                            location_parts.append(ctx.city)
                        if ctx.district:
                            location_parts.append(ctx.district)
                        location_prefix = "".join(location_parts)
                        if location_prefix:
                            args["query"] = f"{location_prefix} {args['query']}"

                # Execute tool (safety check is done inside ToolExecutor)
                result = self._execute_tool(name, args)

                # Record tool call/result in state
                state.add_tool_call(name, args, tool_call_id)
                state.add_tool_result(name, args, result, tool_call_id)
                state.add_message("tool", json.dumps(result, ensure_ascii=False), tool_call_id=tool_call_id)

                tool_call_count += 1

            state.increment_tool_loop()

        # --- Fallback: if we exhausted tool calls without a final answer,
        # produce a best-effort answer from the tool results we already have
        # instead of returning an empty response. ---
        if not state.answer:
            state.answer = self._build_fallback_answer(state)
            state.add_message("assistant", state.answer)

        return state

    # ------------------------------------------------------------------
    # Answer synthesis (role + language aware)
    # ------------------------------------------------------------------

    _LANGUAGE_NAMES: Dict[str, str] = {
        "zh-TW": "繁體中文",
        "zh-CN": "繁體中文",
        "en": "English",
        "ja": "日本語",
    }

    _ROLE_TONE: Dict[str, str] = {
        "local_guide": "溫暖親切，像在地朋友一樣聊天，可適當使用語氣詞。",
        "professional_cs": "專業、高效、標準化；使用條列式與結構化資訊，並標註資料來源。",
        "cultural_expert": "具有文化解說深度；說明景點背後的文化意義與故事，而不只是列出名稱。",
    }

    _ROLE_TONE_EN: Dict[str, str] = {
        "local_guide": "Warm and friendly, like a local friend chatting; can use casual particles.",
        "professional_cs": "Professional, efficient, standardized; use bullet points and structured information, citing sources.",
        "cultural_expert": "Deep cultural interpretation; explain the cultural meaning and stories behind attractions, not just list names.",
    }

    _ROLE_TONE_JA: Dict[str, str] = {
        "local_guide": "温かく親しみやすく、地元の友人のように話す。",
        "professional_cs": "プロフェッショナルで効率的、標準化された案内。箇条書きや構造化された情報を使い、情報源を明記する。",
        "cultural_expert": "文化的な解説の深さ。観光地の背後にある文化的意味や物語を説明し、名前を列挙するだけではない。",
    }

    # Common Chinese values returned by tools, translated for non-zh-TW languages.
    _WEATHER_DESC_ZH_TO_EN = {
        "晴朗": "Clear", "多雲": "Cloudy", "陰天": "Overcast", "下雨": "Rainy",
        "小雨": "Light rain", "大雨": "Heavy rain", "雷雨": "Thunderstorm", "快晴": "Clear",
        "曇り": "Cloudy",
    }
    _WEATHER_DESC_ZH_TO_JA = {
        "晴朗": "晴れ", "多雲": "曇り", "陰天": "曇り", "下雨": "雨",
        "小雨": "小雨", "大雨": "大雨", "雷雨": "雷雨", "快晴": "快晴",
    }

    _DISTRICT_ZH_TO_EN = {
        "士林區": "Shilin District", "北投區": "Beitou District", "信義區": "Xinyi District",
        "中正區": "Zhongzheng District", "大安區": "Da'an District", "萬華區": "Wanhua District",
        "中山區": "Zhongshan District", "南港區": "Nangang District", "內湖區": "Neihu District",
        "文山區": "Wenshan District", "松山區": "Songshan District", "大同區": "Datong District",
    }
    _DISTRICT_ZH_TO_JA = {
        "士林區": "士林区", "北投區": "北投区", "信義區": "信義区",
        "中正區": "中正区", "大安區": "大安区", "萬華區": "万華区",
        "中山區": "中山区", "南港區": "南港区", "內湖區": "内湖区",
        "文山區": "文山区", "松山區": "松山区", "大同區": "大同区",
    }

    def _no_info_message(self, language: str) -> str:
        """Localized message used when no tool data is available at all."""
        messages = {
            "zh-TW": "抱歉，我目前沒有足夠的資訊來回答您的問題。請嘗試換個方式詢問，或提供更詳細的地點與需求。",
            "en": "Sorry, I don't have enough information to answer your question. Please try rephrasing or provide more details about the location and your needs.",
            "ja": "申し訳ありません。お問い合わせにお答えする十分な情報がありません。言い方を変えて再度お尋ねいただくか、詳細な場所やご要望をお知らせください。",
        }
        return messages.get(language, messages["zh-TW"])

    def _context_labels(self, language: str) -> Dict[str, str]:
        """Return language-appropriate labels for tool-result context snippets."""
        labels = {
            "zh-TW": {
                "weather": "目前天氣：",
                "temperature": "溫度",
                "precipitation": "降雨機率",
                "forecast_header": "未來預報：",
                "attractions_header": "周邊可推薦地點：",
                "attractions_none": "目前沒有找到符合『{category}』的地點。",
                "transport": "到 {destination}，{mode_label} 約 {distance} 公里、{duration} 分鐘",
                "mode_driving": "開車",
                "mode_walking": "步行",
                "mode_cycling": "騎車",
                "knowledge_header": "相關資訊：",
                "unknown": "未知",
                "district_suffix": "（{district}）",
                "hotels_header": "可供參考的住宿：",
                "hotels_none": "目前沒有找到符合條件的住宿。",
                "restaurants_header": "可供參考的餐廳：",
                "restaurants_none": "目前沒有找到符合條件的餐廳。",
                "events_header": "可供參考的活動：",
                "events_none": "目前沒有找到符合條件的活動。",
            },
            "en": {
                "weather": "Weather in {city}:",
                "temperature": "Temperature",
                "precipitation": "Precipitation",
                "forecast_header": "Forecast:",
                "attractions_header": "Nearby recommended attractions:",
                "attractions_none": "No attractions found matching '{category}' in {city}.",
                "transport": "{origin} to {destination}, {mode_label} about {distance} km, {duration} minutes",
                "mode_driving": "driving",
                "mode_walking": "walking",
                "mode_cycling": "cycling",
                "knowledge_header": "Related information:",
                "unknown": "Unknown",
                "district_suffix": ", {district}",
                "hotels_header": "Recommended hotels:",
                "hotels_none": "No hotels found matching your criteria.",
                "restaurants_header": "Recommended restaurants:",
                "restaurants_none": "No restaurants found matching your criteria.",
                "events_header": "Recommended events:",
                "events_none": "No events found matching your criteria.",
            },
            "ja": {
                "weather": "{city}の天気：",
                "temperature": "気温",
                "precipitation": "降水確率",
                "forecast_header": "予報：",
                "attractions_header": "おすすめ観光地：",
                "attractions_none": "{city}では『{category}』に合う観光地が見つかりませんでした。",
                "transport": "{origin} から {destination} まで、{mode_label} 約 {distance} キロメートル、{duration} 分",
                "mode_driving": "車で",
                "mode_walking": "歩いて",
                "mode_cycling": "自転車で",
                "knowledge_header": "関連情報：",
                "unknown": "不明",
                "district_suffix": "（{district}）",
                "hotels_header": "おすすめ宿泊施設：",
                "hotels_none": "条件に合う宿泊施設が見つかりませんでした。",
                "restaurants_header": "おすすめレストラン：",
                "restaurants_none": "条件に合うレストランが見つかりませんでした。",
                "events_header": "おすすめイベント：",
                "events_none": "条件に合うイベントが見つかりませんでした。",
            },
        }
        return labels.get(language, labels["zh-TW"])

    def _translate_value(self, value: str, language: str) -> str:
        """Translate common Chinese tool-returned values into the target language.

        Tools return Chinese data (weather descriptions, district names, etc.).
        When the UI language is en/ja, translate the most common values so even
        the raw fallback path stays in the user's selected language.
        """
        if language == "zh-TW":
            return value
        if language == "en":
            # Weather description
            for zh, en in self._WEATHER_DESC_ZH_TO_EN.items():
                value = value.replace(zh, en)
            # District suffixes
            for zh, en in self._DISTRICT_ZH_TO_EN.items():
                value = value.replace(zh, en)
            return value
        if language == "ja":
            for zh, ja in self._WEATHER_DESC_ZH_TO_JA.items():
                value = value.replace(zh, ja)
            for zh, ja in self._DISTRICT_ZH_TO_JA.items():
                value = value.replace(zh, ja)
            return value
        return value

    def _build_fallback_answer(self, state) -> str:
        """Fallback answer when the normal flow produced nothing.

        Delegates to the shared, language- and role-aware synthesiser so a
        fallback run never returns an empty answer.
        """
        return self._synthesize_answer(state)

    def _synthesize_answer(self, state) -> str:
        """Use LLM to synthesize a natural, conversational answer from tool results.

        The selected language (``state.language``) and role
        (``state.metadata["role"]``) are honoured: the composed system prompt
        (role + language style + format + safety) is reused, and the final
        answer is explicitly required in ``state.language``. Tool data is kept
        language-neutral; only the generated text follows the UI selection.
        """
        from src.llm.types import LLMMessage

        # Defensive: ensure prompt composition metadata exists.
        state.metadata.setdefault("role", self.default_role)
        state.metadata.setdefault("output_format", self.default_output_format)

        language = state.language or "zh-TW"
        language_name = self._LANGUAGE_NAMES.get(language, "繁體中文")
        role_name = state.metadata.get("role", self.default_role)
        role_tone = self._ROLE_TONE.get(role_name, self._ROLE_TONE["local_guide"])

        # --- Build language-neutral context from tool results --------------
        context_parts: List[str] = []
        lb = self._context_labels(language)

        # Weather context
        if state.has_called_tool("get_weather"):
            wd = state.get_latest_tool_result("get_weather")
            if wd and wd.get("success"):
                city = wd.get("city", "")
                temp = wd.get("temperature")
                weather = self._translate_value(
                    wd.get("weather_description") or wd.get("weather", ""), language
                )
                precip = wd.get("precipitation_probability")
                wi = lb["weather"].format(city=city) + f" {weather}, {lb['temperature']} {temp}°C"
                if precip is not None:
                    wi += f", {lb['precipitation']} {precip}%"
                # Add daily forecast if available (forecast_days > 1)
                daily = wd.get("daily_forecast") or []
                if daily:
                    wi += f" {lb.get('forecast_header', '未來預報：')}"
                    for day in daily:
                        date = day.get("date", "")
                        tmax = day.get("temperature_max")
                        tmin = day.get("temperature_min")
                        pp = day.get("precipitation_probability_max")
                        wdesc = day.get("weather_description", "")
                        wi += f" {date} {wdesc} {tmin}-{tmax}°C, 雨機率 {pp}%;"
                context_parts.append(wi)

        # Attraction context
        if state.has_called_tool("search_attractions"):
            ad = state.get_latest_tool_result("search_attractions")
            if ad and ad.get("success"):
                results = ad.get("results", [])
                city = ad.get("city", "")
                category = ad.get("category", "")
                if results:
                    spots = []
                    for i, r in enumerate(results[:5], 1):
                        name = self._translate_value(
                            r.get("name", lb["unknown"]), language
                        )
                        dist = self._translate_value(r.get("district", ""), language)
                        if dist:
                            spots.append(f"{i}. {name}{lb['district_suffix'].format(district=dist)}")
                        else:
                            spots.append(f"{i}. {name}")
                    context_parts.append(lb["attractions_header"] + "\n" + "\n".join(spots))
                else:
                    context_parts.append(
                        lb["attractions_none"].format(city=city, category=category)
                    )

        # Transport context
        if state.has_called_tool("get_transport_info"):
            td = state.get_latest_tool_result("get_transport_info")
            if td and td.get("success"):
                origin = td.get("origin", "")
                destination = td.get("destination", "")
                mode = td.get("mode", "driving")
                distance_km = td.get("distance_km")
                duration_min = td.get("duration_min")
                mode_key = {"driving": "mode_driving", "walking": "mode_walking", "cycling": "mode_cycling"}.get(
                    mode, "mode_driving"
                )
                mode_label = lb[mode_key]
                ti = lb["transport"].format(
                    origin=origin,
                    destination=destination,
                    mode_label=mode_label,
                    distance=distance_km,
                    duration=duration_min,
                )
                context_parts.append(ti)

        # Knowledge base context
        if state.has_called_tool("search_knowledge"):
            kd = state.get_latest_tool_result("search_knowledge")
            if kd and kd.get("success"):
                results = kd.get("results", [])
                if results:
                    items = []
                    for i, r in enumerate(results[:3], 1):
                        text = (r.get("text") or "").strip()
                        meta = r.get("metadata", {}) or {}
                        name = meta.get("name") or r.get("document_name") or lb["unknown"]
                        if text:
                            items.append(f"{i}. {name}: {text[:80]}")
                    context_parts.append(lb["knowledge_header"] + "\n" + "\n".join(items))

        # Hotel context
        if state.has_called_tool("search_hotels"):
            hd = state.get_latest_tool_result("search_hotels")
            if hd and hd.get("success"):
                results = hd.get("results", [])
                city = hd.get("city", "")
                if results:
                    items = []
                    for r in results[:5]:
                        name = self._translate_value(r.get("name", lb["unknown"]), language)
                        dist = self._translate_value(r.get("district", ""), language)
                        price = r.get("price_range") or ""
                        star = r.get("rating_star")
                        star_str = f"{star}星" if star else ""
                        tel = r.get("Tel") or r.get("tel") or ""
                        phones = r.get("phones") or []
                        if not tel and phones:
                            tel = phones[0]
                        web = r.get("WebsiteUrl") or r.get("website_url") or ""
                        desc = r.get("Description") or r.get("description") or ""
                        imgs = r.get("Images") or r.get("images") or []
                        item_parts = [name]
                        if dist:
                            item_parts.append(f"({dist})")
                        if star_str:
                            item_parts.append(star_str)
                        if price:
                            item_parts.append(f"每晚約 {price} 元")
                        if tel:
                            item_parts.append(f"電話 {tel}")
                        if web:
                            item_parts.append(f"網址 {web}")
                        if desc:
                            item_parts.append(f"簡介：{desc[:40]}")
                        if imgs:
                            item_parts.append(f"圖片 {len(imgs)} 張")
                        items.append(f"{len(items)+1}. {name} ｜ {' ｜ '.join(item_parts[1:]) if len(item_parts) > 1 else name}")
                    context_parts.append(lb["hotels_header"] + "\n" + "\n".join(items))
                else:
                    context_parts.append(lb["hotels_none"])

        # Restaurant context
        if state.has_called_tool("search_restaurants"):
            rd = state.get_latest_tool_result("search_restaurants")
            if rd and rd.get("success"):
                results = rd.get("results", [])
                city = rd.get("city", "")
                if results:
                    items = []
                    for i, r in enumerate(results[:5], 1):
                        name = self._translate_value(r.get("name", lb["unknown"]), language)
                        dist = self._translate_value(r.get("district", ""), language)
                        cat = r.get("category") or ""
                        price = r.get("price_range") or ""
                        tel = r.get("Tel") or r.get("tel") or ""
                        phones = r.get("phones") or []
                        if not tel and phones:
                            tel = phones[0]
                        desc = r.get("Description") or r.get("description") or ""
                        parts = []
                        if dist:
                            parts.append(f"({dist})")
                        if cat:
                            parts.append(cat)
                        if price:
                            parts.append(f"每人約 {price} 元")
                        if tel:
                            parts.append(f"電話 {tel}")
                        if desc:
                            parts.append(f"簡介：{desc[:40]}")
                        items.append(f"{i}. {name} ｜ {' ｜ '.join(parts)}")
                    context_parts.append(lb["restaurants_header"] + "\n" + "\n".join(items))
                else:
                    context_parts.append(lb["restaurants_none"])

        # Event context
        if state.has_called_tool("search_events"):
            ed = state.get_latest_tool_result("search_events")
            if ed and ed.get("success"):
                results = ed.get("results", [])
                city = ed.get("city", "")
                if results:
                    items = []
                    for r in results[:5]:
                        name = self._translate_value(r.get("title", lb["unknown"]), language)
                        loc = r.get("location") or ""
                        start = r.get("start_date") or ""
                        item_parts = [name]
                        if loc:
                            item_parts.append(f"({loc})")
                        if start:
                            item_parts.append(start)
                        items.append(" ".join(item_parts))
                    context_parts.append(lb["events_header"] + "；".join(items))
                else:
                    context_parts.append(lb["events_none"])

        if not context_parts:
            return self._no_info_message(language)

        # 使用 LLM 組織最終回應（限制最多 1 次嘗試，避免延遲）。
        language_name = self._LANGUAGE_NAMES.get(language, "繁體中文")
        role_name = state.metadata.get("role", self.default_role)
        role_tone = self._ROLE_TONE.get(role_name, self._ROLE_TONE["local_guide"])

        try:
            base_system_prompt = self.prompt_manager.compose_system_prompt(state)
        except Exception:
            base_system_prompt = SYSTEM_PROMPT

        context_text = "\n".join(context_parts)
        user_query = state.query or ""

        sys_prompt_lines = [
            base_system_prompt,
            "",
            f"最終回答語言：必須使用 {language_name} 撰寫回覆，全文不得使用其他語言。",
            f"角色語氣：{role_tone}",
            "",
            "根據以下參考資訊與用戶提問，生成回覆：",
            "",
            "參考資訊：",
            context_text,
            "",
            "用戶提問：" + user_query,
            "",
            "回覆要求：",
            f"1. 全文使用 {language_name} 回覆。",
            "2. 純文字輸出：不要使用 Markdown 標記（不要 #、**、*、>、- 等符號），使用簡單段落與數字條列式（1. 2. 3.）。",
            f"3. 若有天氣資訊，先簡要回應天氣/現況。",
            f"4. 直接列出參考資訊中的景點、住宿、餐飲或活動名稱與簡要說明，不要編造額外細節。",
            f"5. 語氣需符合所選角色（在地導遊親切口語 / 專業客服結構化正式 / 文化專家具文化解說深度）。",
            f"6. 所有景點、天氣、資訊必須來自參考資訊，禁止編造工具未回傳的內容。",
            f"7. 資訊不足時，誠實說明並建議提供更詳細的地點與需求。",
            f"8. 不要規劃多日行程、不要規劃景點順序、不要編造交通路線，只呈現工具回傳的單一查詢結果。",
        ]
        sys_prompt = "\n".join(sys_prompt_lines)

        try:
            response = self.llm_client.complete(
                messages=[
                    LLMMessage.system(sys_prompt),
                    LLMMessage.user(user_query),
                ],
                temperature=0.5,
                max_tokens=1500,
            )
            content = response.content or ""
            if content.strip():
                return content.strip()
        except Exception:
            pass

        # LLM 組織失敗時，回退到純資料摘要（不為空）
        header_lines = [
            f"（{language_name} · {role_name}）",
            "",
        ]
        return "\n".join(header_lines) + "\n" + "\n".join(context_parts)

    def _prepare_messages(self, state):
        """Convert state messages to OpenAI format with dynamic system prompt."""
        from src.agent_core.message_formatter import MessageFormatter
        formatter = MessageFormatter()

        # Build dynamic system prompt
        system_prompt = self._build_system_prompt(state)

        # Get existing messages (excluding any old system prompt)
        messages = [msg for msg in state.messages if msg.get("role") != "system"]

        # Prepend new system prompt
        messages = [{"role": "system", "content": system_prompt}] + messages

        return formatter.to_openai_format(messages)

    def _call_llm(self, messages, tools):
        from src.observability import trace_llm_call, get_logger
        from src.llm.types import LLMMessage, LLMTool, ModelExhaustedError

        logger = get_logger(__name__)

        # Convert dict messages to LLMMessage objects
        llm_messages = []
        for msg in messages:
            if isinstance(msg, dict):
                role = msg.get("role", "user")
                content = msg.get("content")
                tool_calls = msg.get("tool_calls")
                tool_call_id = msg.get("tool_call_id")
                name = msg.get("name")
                
                if role == "system":
                    llm_messages.append(LLMMessage.system(content or ""))
                elif role == "user":
                    llm_messages.append(LLMMessage.user(content or ""))
                elif role == "assistant":
                    llm_messages.append(LLMMessage.assistant(content, tool_calls))
                elif role == "tool":
                    llm_messages.append(LLMMessage.tool(content or "", tool_call_id or "", name))
            else:
                llm_messages.append(msg)

        # Convert dict tools to LLMTool objects
        llm_tools = []
        for tool in tools:
            if isinstance(tool, dict):
                func = tool.get("function", {})
                llm_tools.append(LLMTool(
                    name=func.get("name", ""),
                    description=func.get("description", ""),
                    parameters=func.get("parameters", {})
                ))
            else:
                llm_tools.append(tool)

        with trace_llm_call(self.model) as span:
            try:
                response = self.llm_client.complete(
                    messages=llm_messages,
                    tools=llm_tools,
                    temperature=self.temperature,
                    max_tokens=self.max_tokens,
                )
                # Convert LLMResponse to OpenAI-compatible format for rest of code
                from types import SimpleNamespace
                mock_response = SimpleNamespace()
                mock_choice = SimpleNamespace()
                mock_message = SimpleNamespace()
                mock_message.content = response.content
                mock_message.tool_calls = response.tool_calls
                mock_choice.message = mock_message
                mock_response.choices = [mock_choice]
                return mock_response
            except ModelExhaustedError as e:
                # All models exhausted - return a fallback response
                logger.error("all_models_exhausted", tried_models=e.tried_models)
                from types import SimpleNamespace
                class MockChoice:
                    class MockMessage:
                        content = "抱歉，目前所有 AI 模型都已達到使用限制，無法處理您的請求。請稍後再試或聯繫管理員。"
                        tool_calls = None
                    message = MockMessage()
                class MockResponse:
                    choices = [MockChoice()]
                return MockResponse()
            except Exception as e:
                raise RuntimeError(f"LLM API 呼叫失敗: {e}")

    def _format_tool_calls(self, tool_calls) -> List[Dict]:
        from src.agent_core.message_formatter import MessageFormatter
        formatter = MessageFormatter()
        tool_calls_data = []
        for tc in tool_calls:
            if isinstance(tc, dict):
                # Already a dict
                tool_calls_data.append({
                    "id": tc.get("id", ""),
                    "type": tc.get("type", "function"),
                    "function": {
                        "name": tc.get("function", {}).get("name", ""),
                        "arguments": tc.get("function", {}).get("arguments", "{}")
                    }
                })
            else:
                # Object with attributes
                tool_calls_data.append({
                    "id": tc.id,
                    "type": tc.type,
                    "function": {
                        "name": tc.function.name,
                        "arguments": tc.function.arguments
                    }
                })
        return tool_calls_data

    def _execute_tool(self, name: str, args: Dict[str, Any]) -> Dict[str, Any]:
        return self._tool_executor.execute(name, args)


# Backward compatibility
class Agent:
    """Backward compatible Agent wrapper."""

    def __init__(self, api_key: Optional[str] = None, **kwargs):
        self.core = AgentCore(api_key=api_key, **kwargs)

    def __getattr__(self, name):
        """Delegate attribute access to core."""
        return getattr(self.core, name)

    def run(self, user_query: str) -> Dict[str, Any]:
        return self.core.run(user_query)

    def run_with_state(self, state):
        return self.core.run_with_state(state)


def create_agent(api_key: Optional[str] = None, **kwargs):
    """Factory function to create agent"""
    return Agent(api_key=api_key, **kwargs)