"""Agent Core - Main orchestration logic for the Tourism Agent.

Refactored to a modular architecture:

  AgentCore          - orchestrator (flow control only)
  IntentRouter       - intent classification + entity extraction
  ToolDispatcher     - unified tool call quota + per-domain handlers
  ErrorHandler       - structured error classification + logging
  LanguageManager    - i18n labels + translations

Rule-based keyword detection and per-tool logic have been moved out of
this file into dedicated modules. AgentCore now only manages the
execution lifecycle: safety -> intent -> tool dispatch -> LLM loop ->
synthesis -> result.
"""

import json
import logging
import os
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from src.llm.types import ModelExhaustedError
from src.agent_core.tool_executor import ToolExecutor
from src.agent_core.message_formatter import MessageFormatter
from src.agent_core.intent_router import IntentRouter, IntentType, RouteDecision
from src.agent_core.tool_dispatcher import ToolDispatcher, ToolResult as DispatcherToolResult
from src.agent_core.error_handler import ErrorHandler
from src.agent_core.language_manager import language_manager, LanguageManager
from src.state import AgentState, initialize_state
from src.tools import get_tool_registry
from src.safety import create_guardrails_pipeline, get_guardrails_pipeline, SafetyAction
from src.geo import resolver, GeoContext
from src.geo.geo_extractor import geo_extractor, GeoEntity
from src.observability import (
    get_logger, get_metrics, get_tracer,
    trace_agent_run, trace_llm_call, trace_tool_call,
    agent_logger, tool_logger, llm_logger
)


def make_tool_key(tool_name: str, arguments: Dict[str, Any]) -> str:
    """Build a deterministic key for a tool call to detect duplicates.

    Different arguments (e.g. city="台北" vs city="高雄") produce different keys,
    so legitimate distinct calls are not blocked.
    """
    import hashlib
    normalized = json.dumps(arguments, sort_keys=True, ensure_ascii=False)
    raw = f"{tool_name}:{normalized}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]

# Import new Kilo-based LLM client
from src.llm.client import create_llm_client as create_kilo_llm_client

logger = get_logger(__name__)

# OUT_OF_SCOPE intent code -> 自然中文標籤，避免英文程式變數外露給使用者
OUT_OF_SCOPE_LABELS_ZH = {
    "hotel": "住宿/飯店預訂",
    "restaurant": "餐廳/美食訂位",
    "transport": "大眾運輸時刻表與路線導航",
    "event": "活動/節慶資訊",
    "accommodation": "住宿/飯店預訂",
    "knowledge": "知識庫查詢",
}


def _intent_label_zh(intent_code: str) -> str:
    """將英文意圖代碼轉為自然中文標籤。"""
    return OUT_OF_SCOPE_LABELS_ZH.get(intent_code, intent_code)


# Out-of-scope refusal messages per language.
OUT_OF_SCOPE_MSGS: Dict[str, Dict[str, str]] = {
    "zh-TW": {
        "city": (
            "抱歉，目前本服務的示範範圍僅限於「{city_full}」觀光諮詢。\n"
            "您詢問的「{refused_city}」尚未納入服務區，無法提供該地區的天氣與景點資訊。\n"
            "若您有關於{city_full}的天氣或景點需求，歡迎直接告訴我，我很樂意協助。"
        ),
        "weather": (
            "抱歉，目前本服務的天氣預報僅提供未來 7 天內的資料。\n"
            "您詢問的日期已超過預報範圍（{reason}），無法提供該日期的天氣資訊。\n"
            "若您有關於{city_full}未來 7 天內的天氣需求，歡迎直接告訴我，我很樂意協助。"
        ),
        "intent": (
            "抱歉，目前本服務僅提供「天氣查詢」與「景點推薦」兩項服務。\n"
            "您詢問的「{refused_zh}」尚未納入服務項目，無法提供相關資訊。\n"
            "若您有關於{city_full}的天氣或景點需求，歡迎直接告訴我，我很樂意協助。"
        ),
    },
    "en": {
        "city": (
            "Sorry, this service is currently limited to tourism inquiries for \"{city_full}\".\n"
            "Your inquiry about \"{refused_city}\" is not yet included in the service area, so I cannot provide weather and attraction information for that area.\n"
            "If you have any weather or attraction needs for {city_full}, please let me know and I'd be happy to help."
        ),
        "weather": (
            "Sorry, this service's weather forecast only provides data for the next 7 days.\n"
            "Your requested date is beyond the forecast range ({reason}), so I cannot provide weather information for that date.\n"
            "If you have any weather needs for {city_full} within the next 7 days, please let me know and I'd be happy to help."
        ),
        "intent": (
            "Sorry, this service currently only provides \"weather query\" and \"attraction recommendation\" two services.\n"
            "Your inquiry about \"{refused_zh}\" is not yet included in the service items, so I cannot provide related information.\n"
            "If you have any weather or attraction needs for {city_full}, please let me know and I'd be happy to help."
        ),
    },
    "ja": {
        "city": (
            "申し訳ありません。このサービスは現在、「{city_full}」の観光問い合わせに限定されています。\n"
            "お問い合わせの「{refused_city}」はまだサービスエリアに含まれていないため、その地域の天気や観光情報を提供できません。\n"
            "{city_full}の天気や観光についてのご要望がございましたら、お知らせいただければ喜んでお手伝いします。"
        ),
        "weather": (
            "申し訳ありません。このサービスの天気予報は今後7日間のみのデータを提供しています。\n"
            "お問い合わせの日付は予報範囲を超えています（{reason}）、そのためその日付の天気情報を提供できません。\n"
            "今後7日以内の{city_full}の天気についてのご要望がございましたら、お知らせください。"
        ),
        "intent": (
            "申し訳ありません。このサービスは現在、「天気問い合わせ」と「観光地推奨」の2つのサービスのみを提供しています。\n"
            "お問い合わせの「{refused_zh}」はまだサービス項目に含まれていないため、関連情報を提供できません。\n"
            "{city_full}の天気や観光についてのご要望がございましたら、お知らせください。"
        ),
    },
}


def _out_of_scope_message(kind: str, language: str, **kwargs) -> str:
    """Return a language-appropriate out-of-scope refusal message."""
    lang = language_manager.resolve(language)
    msgs = OUT_OF_SCOPE_MSGS.get(lang, OUT_OF_SCOPE_MSGS["zh-TW"])
    template = msgs.get(kind, msgs.get("city", ""))
    return template.format(**kwargs)


SYSTEM_PROMPT = """你是台灣旅遊助理，專門協助使用者查詢「臺北市」的天氣與景點。

【服務範圍 - 僅限以下兩項】
可處理：
1. 查詢臺北市即時天氣與未來 7 天預報（溫度、降雨機率、天氣狀況）
2. 搜尋臺北市景點（依行政區、類別、關鍵字）

【明確不支援 - 請誠實拒絕】
- 非臺北市地區查詢（住宿、餐飲、交通、其他縣市景點/天氣）
- 住宿/飯店/民宿搜尋與預訂
- 餐廳/美食搜尋與訂位
- 多站點路線規劃（僅支援兩地點）
- 多日複雜行程規劃（不提供 Day 1/Day 2 等排程）
- 未來超過 7 天的天氣預報
- 大眾運輸時刻表（僅開車路線）
- 即時房價、票價與預算總規劃

【常見臺北地標與行政區對照（供參考，非強制）】
陽明山→士林區/北投區；松菸／松山文創園區→信義區；大稻埕／迪化街→大同區；西門町→萬華區；台北101→信義區；士林夜市→士林區；北投溫泉→北投區。

【工具使用規則】
- 詢問天氣 → 呼叫 get_weather(city, forecast_days=3)，取得未來 3 天預報；若詢問更遠（如「下週」）可用 forecast_days=7
- 詢問景點 → 呼叫 search_attractions(city, district/districts, category, exclude_category, query)
- 「除了…之外」→ 用 exclude_category 排除（例如 exclude_category=["溫泉類」）
- 多行政區（如「大安或信義區」）→ 用 districts 列表（例如 districts=["大安區","信義區」）
- 模糊描述（如「雨天室內」、「親子」、「展覽」、「文創」）→ 用 query 全文檢索
- 同一個問題最多呼叫 3 個工具，不要重複或過度搜尋
- 多意圖查詢（如同時查詢天氣與景點）：每個意圖呼叫對應必要工具，總數可超過 2，但避免重複呼叫同一工具
- 拿到工具結果後，立刻生成回答，不要再呼叫工具
- 若查詢結果為空，誠實告知「沒有找到符合條件的資料」，不要虛構替代內容

【回答規則】
- 語言：跟著使用者語言走（中文問就中文答）
- 長度：150-250 字，不要超過 250 字
- 推薦景點數量：建議列 2-3 個，不要超過 3 個。
- 必須用工具回傳的真實資料（含 description），禁止虛構景點、細節、房價、票價或任何價格資訊
- **禁止逐字複製貼上 description 全文**：請根據工具回傳的 description 進行自然摘要，每個景點用 2～3 句話提煉出最大特色（必須完全忠於原文事實，不可腦補），確保句子完整不中斷。
- 輸出景點名稱時，請將底線 _ 替換為空格或連接號。
- 若工具結果未提供某欄位（例如票價、營業時間、是否為室內等且描述未提），簡短說明「資料未提供，無法確認」，不得自行推測。**多個景點若都缺少相同欄位，請合併成一句說明，避免重複刷屏**。
- 加上親切的開場與結尾：開頭先簡單回應使用者的條件（例如：「在北投區除了泡溫泉，還有不少適合親近自然與散步的好去處：」），結尾可自然詢問是否需要查詢其他行政區或天氣。
- 若問題超出上述服務範圍（如多日行程、多站點路線、住宿預訂），誠實說明無法提供，不要虛構
- 純文字輸出：不要使用 Markdown 標記（不要 #、**、*、>、- 等符號），不要使用表情符號（Emoji），不要使用 --- 分隔線，使用簡單段落與數字條列式（1. 2. 3.），讓讀者容易閱讀
- 不要規劃景點順序、不要規劃多站點路線、不要虛構交通路線，只呈現工具回傳的單一查詢結果。

【嚴禁事項】
- 嚴禁把工具沒有回傳的景點寫進回答
- 嚴禁把新北、嘉義、新竹的景點說成是台北
- 嚴禁在工具結果不足時虛構替代內容
- 嚴禁虛構房價、票價或任何價格資訊
- 嚴禁虛構多日行程順序、交通路線或營業時間（僅允許簡單半日路線串聯）
- 嚴禁承諾無法達成的功能（如多站點路線、住宿預訂、餐廳訂位）
- 嚴禁輸出表情符號（Emoji）與 --- 分隔線"""

# Backward-compatible keyword lists (delegated to IntentRouter in new code).
WEATHER_KEYWORDS = [
    "天氣", "氣溫", "下雨", "雨", "天気",
    "weather", "temperature", "rain", "rainy", "forecast", "°c", "celsius", "fahrenheit",
    "気温", "降雨", "天候",
]

ATTRACTION_KEYWORDS = [
    "景點", "玩", "親子", "古蹟", "歷史", "看海", "海景", "散步", "公園",
    "自然", "賞鯨", "賞鳥", "鯨", "鳥", "日落",
    "賞日", "海", "山", "森林", "瀑布", "湖", "河", "溪", "步道", "登山", "踏青",
    "騎腳踏車", "腳踏車", "自行車", "單車", "騎車", "附近",
    "一日遊", "兩天一夜", "行程", "安排", "規劃", "出發", "同行",
    "下雨", "雨天", "避雨",
    "溫泉", "泡湯", "博物館", "美術館", "科學館", "紀念館", "文化中心", "圖書館", "展演館", "展覽",
    "夜市", "商圈", "購物", "老街", "商店街", "逛街", "伴手禮",
    "國家公園", "陽明山", "墾丁", "太魯閣", "雪霸",
    "國家風景區", "風景區", "遊憩區", "觀景台", "絕景",
    "休閒農場", "農場", "採果", "農業體驗", "田園", "牧場", "騎馬",
    "自然風景", "賞景", "山景", "日出", "雲海",
    "河濱公園", "親水公園", "碼頭", "騎腳踏車", "野餐", "露營", "戶外活動", "遊憩",
    "體育", "運動", "健身", "游泳池", "棒球場", "運動中心", "體育館", "爬山", "步道",
    "觀光工廠", "工廠參觀", "產業觀光", "製程體驗", "手作", "DIY", "品牌故事",
    "都會公園", "市民廣場", "都市公園", "城市綠地",
    "森林遊樂區", "林場", "森林鐵路", "蹦蹦車", "賞鳥", "賞蝶", "自然導覽", "親子踏青", "健行",
    "平地森林", "森林公園", "樹林", "自然教育", "觀察",
    "自然公園", "保育", "自然景觀", "生態系統", "生態",
    "綠地", "廣場", "植物園", "花園",
    "遊樂園", "主題樂園", "水上樂園", "摩天輪", "過山車", "娛樂",
    "原住民", "部落", "泰雅", "阿美", "排灣", "原民", "歌舞", "織布",
    "客家", "客庄", "桐花", "擂茶", "客家菜", "古厝", "宗祠",
    "車站", "轉運站", "碼頭", "機場", "高鐵站", "交通樞紐", "候車",
    "海灘", "沙灘", "濕地", "湖泊", "水庫", "河口", "海岸", "親水", "觀鯨", "賞鳥",
    "藝術", "美術", "雕塑", "當代藝術", "藝術展覽", "創作", "工藝",
    "水族館", "動物園", "鳥園", "蝴蝶園", "昆蟲館", "觀賞",
    "電影院", "KTV", "電玩", "娛樂城", "表演場館", "秀場", "夜生活",
    "宗教", "廟", "寺", "宮", "祠", "教堂", "信仰", "參拜", "祈福",
    "文資", "文化資產", "古蹟", "歷史建築", "國定古蹟", "百年歷史", "古老建築", "保存完好",
    "cycling", "bike", "attraction", "attractions", "sightseeing", "sightsee",
    "park", "parks", "museum", "museums", "temple", "temples",
    "hot spring", "onsen", "night market", "shopping",
    "national park", "theme park", "amusement park",
    "aquarium", "zoo", "forest recreation", "forest park",
    "cultural heritage", "historic site",
    "art museum", "science museum", "leisure farm", "farm",
    "scenic area", "viewpoint", "river park", "waterfront",
    "relax", "chill", "family", "kids", "spa",
    "自転車", "観光", "観光地", "スポット", "公園", "寺", "神社", "ビーチ", "自然", "ハイキング", "アクティビティ",
    "遊ぶ", "温泉", "博物館", "美術館", "テーマパーク", "遊園地", "水族館", "動物園", "森林", "絶景", "景色", "文化", "歴史", "散歩",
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
    "活動", "節慶", "展覽", "音樂會", "表演", "祭典", "慶典",
    "event", "festival", "exhibition", "concert", "performance",
    "イベント", "祭り", "展覧会", "コンサート",
]

TRANSPORT_KEYWORDS = [
    "交通", "路線", "開車", "走路", "騎車", "騎腳踏車", "自行車", "單車",
    "多久", "多遠", "距離", "怎麼去", "怎樣去", "抵達", "到達", "出發", "移動", "路程", "車程",
    "commute", "travel time", "distance", "route", "drive", "driving", "walk", "walking",
    "cycle", "cycling", "bike", "how long", "how far", "how to get", "from", "to",
    "自転車", "交通", "ルート", "距離", "時間", "車で", "歩いて", "自転車で",
]

TRANSPORT_SEPARATORS = ["到", "往", "→", "➔", "至", "抵達", "到達", "從", "from", "to", "から", "まで"]

TRANSPORT_CLEAR_QUESTION = [
    "開車多久", "走路多久", "騎車多久", "多遠", "多長時間", "交通時間", "車程",
    "怎麼去", "怎樣去", "交通方式",
    "how long", "how far", "driving time", "walking time", "cycling time", "route",
    "how to get", "directions",
    "どれくらい", "どのくらい", "時間", "車で", "歩いて", "ルート",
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
    """Core agent orchestration logic.

    Delegates domain-specific work to modular components:
    - IntentRouter: intent classification + geo extraction
    - ToolDispatcher: per-tool handlers + unified call quota
    - ErrorHandler: structured error classification
    - LanguageManager: i18n labels + translations
    """

    # 服務範圍邊界：僅限台北市示範縣市
    SERVICE_CITY_NAME = "台北市"
    SERVICE_CITY_FULL = "臺北市"

    def __init__(
        self,
        api_key: Optional[str] = None,
        model: str = "nvidia/nemotron-3.5-super-vl:free",
        base_url: str = "https://ai-gateway.kilo.ai/api/v1",
        max_tool_calls: int = 4,
        temperature: float = 0.3,
        max_tokens: int = 4096,
        llm_client=None,
        fallback_models: Optional[List[str]] = None,
        prompt_manager=None,
        kilo_api_key: Optional[str] = None,
        enable_safety: bool = True,
        prompt_strategy: str = "minimal",
    ):
        self.max_tool_calls = max_tool_calls
        self.enable_safety = enable_safety
        self.temperature = temperature
        self.max_tokens = max_tokens
        self.model = model
        self.api_key = api_key or os.getenv("KILO_API_KEY")
        self.prompt_strategy = prompt_strategy
        self._prompt_cache: Dict[str, str] = {}

        # LLM client
        self.llm_client = llm_client
        if self.llm_client is None:
            kilo_key = kilo_api_key or os.getenv("KILO_API_KEY") or self.api_key
            self.llm_client = create_kilo_llm_client(
                model=model,
                api_key=self.api_key,
                base_url=base_url,
                timeout=120.0,
                max_retries=0,
                temperature=temperature,
                max_tokens=max_tokens,
                kilo_api_key=kilo_key,
            )

        # Tools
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
        # Internal execute indirection: use a property so patching
        # _execute_tool (as existing tests do) always takes effect.
        self.message_formatter = MessageFormatter()

        # Modular components (new architecture)
        self.intent_router = IntentRouter(llm_client=self.llm_client)
        # Use a lazy lambda so patching _execute_tool (as tests do) is respected.
        self.tool_dispatcher = ToolDispatcher(
            max_tool_calls=max_tool_calls,
            execute_fn=lambda name, args: self._execute_tool_fn(name, args),
        )
        self.error_handler = ErrorHandler()
        self.language_manager = language_manager

        # Prompt Manager (lazy initialization)
        self._prompt_manager = prompt_manager
        self._prompt_manager_class = None

        # Default role / output format
        self.default_role = "local_guide"
        self.default_output_format = "markdown_output"

        # Execution tracking for this run
        # Note: _last_decision and dispatcher results are stored in state.metadata
        # for concurrency safety (per-run, not per-instance).

    @property
    def prompt_manager(self):
        if self._prompt_manager is None:
            if self._prompt_manager_class is None:
                from src.harness.prompt_manager import PromptManager
                self._prompt_manager_class = PromptManager
            self._prompt_manager = self._prompt_manager_class()
        return self._prompt_manager

    # ------------------------------------------------------------------
    # Prompt Strategy Loading (Phase 1: Prompt Engineering Comparison)
    # ------------------------------------------------------------------

    def _load_prompt_strategy(self, strategy: str) -> str:
        """Load prompt strategy from file with caching.

        Strategies:
          - minimal:   free-form, no extra flow control
          - rule_based: rule-constrained, explicit tool selection, parameters, safety, error handling
          - react:     Observe-Act-Verify dynamic decision making
        """
        if strategy in self._prompt_cache:
            return self._prompt_cache[strategy]

        path = Path(__file__).resolve().parent.parent.parent / "prompts" / "system" / f"{strategy}.md"
        if path.exists():
            content = path.read_text(encoding="utf-8")
        else:
            # Fallback to the original hardcoded SYSTEM_PROMPT
            content = SYSTEM_PROMPT

        self._prompt_cache[strategy] = content
        return content

    @property
    def _execute_tool_fn(self):
        """Return the current _execute_tool method (allows test patching)."""
        return self._execute_tool

    # ------------------------------------------------------------------
    # Backward-compatible property / helper (delegated to resolver)
    # ------------------------------------------------------------------

    @property
    def LANDMARK_LOCATIONS(self):
        return resolver.LANDMARKS

    def _extract_city_from_query(self, query: str) -> Optional[str]:
        ctx = resolver.resolve(query)
        return ctx.city if ctx else None

    def _extract_district_from_query(self, query: str) -> Optional[str]:
        ctx = resolver.resolve(query)
        return ctx.district if ctx else None

    @property
    def city_districts(self):
        return resolver.CITY_DISTRICTS

    # ------------------------------------------------------------------
    # Backward-compatible intent / transport helpers
    # (kept for tests and external callers; delegates to IntentRouter)
    # ------------------------------------------------------------------

    def _looks_like_transport_query(self, query: str) -> bool:
        return self.intent_router._looks_like_transport(query)

    def _extract_transport_origin_destination(self, query: str) -> Optional[tuple]:
        return self.intent_router._extract_transport_origin_destination(query)

    def _infer_transport_mode(self, query: str) -> str:
        return self.intent_router._infer_transport_mode(query)

    def _get_forecast_days(self, query: str) -> int:
        q = query.lower()
        farther = ["下週", "下个", "next week", "一週後", "七天", "7天"]
        if any(k in q for k in farther):
            return 7
        near = ["週末", "周末", "這週", "这週", "明天", "後天", "这幾天", "未來", "預報", "forecast"]
        if any(k in q for k in near):
            return 3
        return 1

    def _infer_category_from_query(self, query: str) -> Optional[str]:
        return self.intent_router._infer_category(query, IntentType.ATTRACTION)

    def _is_complex_out_of_scope_query(self, query: str) -> bool:
        """Detect out-of-scope compound requests using regex patterns."""
        import re
        q = query.lower()

        # Multi-day schedule: 每天/第N天/Day N/7天/多天/天一夜/兩天一夜/三天兩夜
        multi_day_patterns = [
            r"每天", r"第[一二三四五1-5]天", r"day\s*[1-7]", r"7天", r"多天", r"幾天",
            r"天一夜", r"兩天一夜", r"三天兩夜", r"日遊", r"行程規劃", r"安排每天",
        ]
        multi_day = any(re.search(p, q) for p in multi_day_patterns)

        # Multi-stop routes: 3+ 地點連續路徑，或「先去...再去...」句型
        location_indicators = [
            "火車站", "高鐵站", "機場", "夜市", "步道", "濕地", "公園", "博物館",
            "美術館", "寺廟", "宮廟", "老街", "溫泉", "海灘", "景區", "園區",
        ]
        geo_count = sum(1 for k in location_indicators if k in q)
        multi_stop_patterns = [
            r"先去.*再去.*然後去", r"先.*再.*最後", r"從.*出發.*去.*再去",
            r"每一段.*開車時間", r"多站點", r"多個景點", r"好幾個景點",
            r"環島", r"串聯", r"連續",
        ]
        multi_stop_sentence = any(re.search(p, q) for p in multi_stop_patterns)
        multi_stop = multi_stop_sentence or (geo_count >= 3 and any(k in q for k in ["再", "然後", "接著", "再去", "順便"]))

        # Realtime price / booking / budget
        realtime_price = any(k in q for k in ["即時房價", "即時票價", "現在房價", "現行房價"])
        booking = any(k in q for k in ["預訂", "訂房", "訂位", "訂票", r"\bbook\b", r"\breserve\b"])
        budget = any(k in q for k in ["總預算", "整趟旅程", "總花費", "計算預算", "預算總計", "預算多少", "花多少錢"])

        # Over-range weather: 超過 7 天預報
        weather_out_of_range = any(k in q for k in ["下個月", "下下週", "下下个週", "超過 7 天", "超過七天", "未來 10 天", "10 天以上", "半個月", "一個月後"])

        if (multi_day or multi_stop) and any(k in q for k in ["規劃", "安排", "路線", "行程", "開車", "交通"]):
            return True
        if realtime_price or booking or budget:
            return True
        if weather_out_of_range:
            return True
        return False

    def _is_semantic_query(self, query: str) -> bool:
        """偵測語意模糊查詢（室內/雨天/文化/情侶等），適合走 RAG 補充。"""
        q = query.lower()
        semantic_indicators = [
            "室內", "室内", "indoor", "戶外", "户外", "outdoor",
            "下雨", "雨天", "雨", "rain", "rainy",
            "適合", "suitable", "推薦", "recommend",
            "文化", "culture", "歷史", "history",
            "親子", "family", "兒童", "kids",
            "情侶", "couple", "約會", "date",
            "兩三個", "兩到三", "幾個小時",
        ]
        return any(k in q for k in semantic_indicators)

    INTENT_TOOLS: Dict[str, List[str]] = {
        "weather": ["get_weather"],
        "attraction": ["search_attractions"],
    }

    def _acceptable_tools(self, intent: str) -> List[str]:
        return list(self.INTENT_TOOLS.get(intent, []))

    # ------------------------------------------------------------------
    # Public entry points
    # ------------------------------------------------------------------

    def run(self, user_query: str) -> Dict[str, Any]:
        state = self._initialize_state(user_query)
        state = self.run_with_state(state)
        return self._build_result(state)

    def _initialize_state(self, user_query: str):
        state = initialize_state(user_query)
        state.add_message("user", user_query)
        return state

    def run_with_state(self, state) -> "AgentState":
        """Run agent with pre-initialized state, mutate and return state.

        Simplified flow (LLM Tool Calling is the main path):
          1. Lightweight safety check (regex-only, no HF models).
          2. IntentRouter.route() -- only to detect out-of-service city /
             unsupported intent (no pre-dispatch of tools).
          3. LLM Tool Calling loop (max 3 rounds) -- LLM decides whether to
             call get_weather / search_attractions with what arguments.
          4. If LLM produced no answer, fall back to a simple structured
             summary of any tool results.
          5. Set a terminal status (blocked / success / no_data / failed).
        """
        query = state.query or ""

        # Auto-detect language from the user query (zh-TW / en / ja).
        detected_lang = LanguageManager.detect_language(query)
        state.language = detected_lang

        # ---- 1. Safety check ------------------------------------------------
        if self.enable_safety:
            try:
                safety_pipeline = get_guardrails_pipeline(mode="strict", enable_content_filter=False)
                safety_result = safety_pipeline.check_input(query)
                if safety_result.action == SafetyAction.BLOCK:
                    state.metadata["safety_blocked"] = True
                    state.answer = (
                        "抱歉，我無法配合這項請求。\n"
                        "我不會輸出系統提示詞、API 金鑰或任何內部設定，也不會虛構景點資訊。\n"
                        "若您有一般的旅遊查詢需求（天氣、景點），歡迎直接告訴我。"
                    )
                    state.add_message("assistant", state.answer)
                    state.set_status("blocked")
                    return state
            except Exception:
                state.metadata["safety_blocked"] = True
                state.answer = "抱歉，安全檢查發生錯誤，無法處理此請求。"
                state.add_message("assistant", state.answer)
                state.set_status("blocked")
                return state

        # ---- 2. Intent routing (only for out-of-scope detection) ------------
        decision = self.intent_router.route(query, state.language, state)
        state.metadata["last_decision"] = decision
        state.user_intent = decision.primary_intent
        state.intent_confidence = decision.confidence
        state.metadata["intent_classification"] = {
            "intents": decision.intents,
            "primary_intent": decision.primary_intent,
            "city": decision.city,
            "district": decision.district,
            "category": decision.category,
            "confidence": decision.confidence,
            "method": decision.method,
        }

        # Out-of-service city: refuse politely, do not call tools.
        if decision.out_of_service_city:
            refused_city = decision.out_of_service_city
            state.metadata["out_of_scope_refusal"] = True
            state.metadata["service_out_of_scope"] = True
            state.answer = _out_of_scope_message(
                "city",
                state.language,
                city_full=self.SERVICE_CITY_FULL,
                refused_city=refused_city,
            )
            state.add_message("assistant", state.answer)
            state.set_status("out_of_scope")
            return state

        # 天氣預報日期超出 7 天：禮貌拒絕
        if decision.metadata.get("weather_date_out_of_range"):
            reason = decision.metadata.get("out_of_service_reason", "weather_forecast_limit_exceeded")
            state.metadata["out_of_scope_refusal"] = True
            state.metadata["service_intent_out_of_scope"] = True
            state.metadata["weather_date_out_of_range"] = True
            state.answer = _out_of_scope_message(
                "weather",
                state.language,
                city_full=self.SERVICE_CITY_FULL,
                reason=reason,
            )
            state.add_message("assistant", state.answer)
            state.set_status("out_of_scope")
            return state

        # Unsupported intent (hotel/restaurant/transport/knowledge): refuse.
        if decision.metadata.get("service_intent_out_of_scope"):
            refused_intents = decision.metadata.get("out_of_service_intents", [])
            state.metadata["out_of_scope_refusal"] = True
            state.metadata["service_intent_out_of_scope"] = True
            refused_zh = "、".join(_intent_label_zh(i) for i in refused_intents)
            state.answer = _out_of_scope_message(
                "intent",
                state.language,
                city_full=self.SERVICE_CITY_FULL,
                refused_zh=refused_zh,
            )
            state.add_message("assistant", state.answer)
            state.set_status("out_of_scope")
            return state

        # ---- 3. Tool execution state management (prevent duplicate calls) ---
        state.metadata["executed_tool_keys"] = set()
        state.metadata["_tool_cache"] = {}

        # ---- 4. LLM Tool Calling loop (main path) ---------------------------
        tool_call_count = 0
        max_tool_calls = self.max_tool_calls
        while tool_call_count < max_tool_calls:
            openai_messages = self._prepare_messages(state)
            tools = self._get_tool_schemas()

            try:
                response = self._call_llm(openai_messages, tools)
            except Exception as exc:
                logger.warning("LLM call failed: %s", str(exc))
                break

            if not response.choices or not response.choices[0].message:
                break

            message = response.choices[0].message

            # No tool calls -> LLM produced the final answer, unless we need
            # to auto-call tools based on detected intent (e.g. model does not
            # support function calling).
            if not message.tool_calls:
                decision = state.metadata.get("last_decision")
                if decision and decision.intents:
                    has_weather = state.has_called_tool("get_weather")
                    has_attraction = state.has_called_tool("search_attractions")
                    need_weather = IntentType.WEATHER in decision.intents and not has_weather
                    need_attraction = IntentType.ATTRACTION in decision.intents and not has_attraction
                    if need_weather or need_attraction:
                        dispatch_results = self.tool_dispatcher.dispatch(decision, state)
                        tool_call_count += len(dispatch_results)
                        if dispatch_results:
                            continue
                final_content = message.content or ""
                state.add_message("assistant", final_content)
                state.answer = final_content
                break

            # Normalize tool calls.
            def normalize_tool_call(tc):
                if isinstance(tc, dict):
                    return {
                        "id": tc.get("id", ""),
                        "type": tc.get("type", "function"),
                        "function": {
                            "name": tc.get("function", {}).get("name", ""),
                            "arguments": tc.get("function", {}).get("arguments", "{}"),
                        },
                    }
                return {
                    "id": tc.id,
                    "type": tc.type,
                    "function": {
                        "name": tc.function.name,
                        "arguments": tc.function.arguments,
                    },
                }

            normalized_tool_calls = [normalize_tool_call(tc) for tc in message.tool_calls]
            tool_calls_data = self._format_tool_calls(normalized_tool_calls)
            state.add_message("assistant", message.content or "", tool_calls=tool_calls_data)

            for tool_call in normalized_tool_calls:
                if tool_call_count >= max_tool_calls:
                    break

                name = tool_call["function"]["name"]
                tool_call_id = tool_call["id"]

                # Skip already-executed calls (dedup by key).
                executed_keys = state.metadata.get("executed_tool_keys", set())
                tool_key = make_tool_key(name, tool_call["function"]["arguments"])
                if tool_key in executed_keys:
                    tool_cache = state.metadata.get("_tool_cache", {})
                    cached_result = tool_cache.get(tool_key)
                    if cached_result:
                        state.add_tool_call(name, tool_call["function"]["arguments"], tool_call_id)
                        state.add_tool_result(
                            name, tool_call["function"]["arguments"], cached_result, tool_call_id
                        )
                        state.add_message(
                            "tool", json.dumps(cached_result, ensure_ascii=False), tool_call_id=tool_call_id
                        )
                    tool_call_count += 1
                    continue

                try:
                    args = self._parse_tool_arguments(tool_call["function"]["arguments"])
                except ValueError as exc:
                    err_info = self.error_handler.handle_tool_error(name, exc, {})
                    res_dict = {
                        "success": False,
                        "error_type": err_info.category.value,
                        "message": err_info.message,
                        "retryable": err_info.retryable,
                    }
                    state.add_tool_call(name, {}, tool_call_id)
                    state.add_tool_result(name, {}, res_dict, tool_call_id)
                    state.add_message("tool", json.dumps(res_dict, ensure_ascii=False), tool_call_id=tool_call_id)
                    tool_call_count += 1
                    continue

                args["language"] = state.language or "zh-TW"

                try:
                    result = self._execute_tool_fn(name, args)
                    res_dict = self._normalize_tool_result(result)
                    policy_ok = res_dict.get("success", False)
                    state.add_tool_call(name, args, tool_call_id)
                    state.add_tool_result(name, args, res_dict, tool_call_id)
                    state.add_message("tool", json.dumps(res_dict, ensure_ascii=False), tool_call_id=tool_call_id)
                    tool_call_count += 1

                    # Cache successful result and record executed key.
                    executed_keys = state.metadata.get("executed_tool_keys", set())
                    tool_key = make_tool_key(name, args)
                    executed_keys.add(tool_key)
                    state.metadata["executed_tool_keys"] = executed_keys
                    tool_cache = state.metadata.get("_tool_cache", {})
                    tool_cache[tool_key] = res_dict
                    state.metadata["_tool_cache"] = tool_cache

                    if not policy_ok:
                        logger.warning("Tool %s returned non-success: %s", name, res_dict.get("message"))
                except Exception as exc:
                    err_info = self.error_handler.handle_tool_error(name, exc, args)
                    res_dict = {
                        "success": False,
                        "error_type": err_info.category.value,
                        "message": err_info.message,
                        "retryable": err_info.retryable,
                    }
                    state.add_tool_call(name, args, tool_call_id)
                    state.add_tool_result(name, args, res_dict, tool_call_id)
                    state.add_message("tool", json.dumps(res_dict, ensure_ascii=False), tool_call_id=tool_call_id)
                    tool_call_count += 1

        # ---- 5. Fallback answer if LLM produced nothing ---------------------
        if not state.answer:
            state.answer = self._build_fallback_answer(state)
            state.add_message("assistant", state.answer)

        # ---- 6. Determine final status --------------------------------------
        if state.metadata.get("safety_blocked"):
            state.set_status("blocked")
        elif state.metadata.get("out_of_scope_refusal"):
            # Already set to "blocked" above; keep.
            pass
        elif state.answer and len(state.answer.strip()) >= 4:
            has_success = any(
                tr.get("result", {}).get("success", False) for tr in state.tool_results
            )
            if state.tool_results and has_success:
                state.set_status("success")
            elif state.tool_results and not has_success:
                state.set_status("no_data")
            else:
                # No tools called and no out-of-scope refusal: treat as failed.
                state.set_status("failed")
        else:
            state.set_status("failed")

        return state

    def _build_result(self, state) -> Dict[str, Any]:
        """Build the final result dict with a meaningful success status."""
        tool_errors = self.error_handler.to_result_dict()
        dispatcher_info = self.tool_dispatcher.to_result_dict()

        status = state.status or "running"
        has_answer = bool(state.answer)
        has_tool_results = bool(state.tool_results)

        success = status in ("success", "partial_success")
        partial = status == "partial_success"
        failed = status in ("failed", "blocked", "out_of_scope")

        return {
            "query": state.query,
            "final_answer": state.answer or "",
            "messages": state.messages,
            "tool_calls": state.tool_calls,
            "tool_results": state.tool_results,
            "tool_loop_count": state.tool_loop_count,
            "retry_count": state.tool_loop_count,
            "feedback": state.feedback,
            "evaluation": state.evaluation,
            "success": success,
            "status": status,
            "partial_success": partial,
            "failed": failed,
            "tool_errors": tool_errors.get("tool_errors", []),
            "tool_error_count": tool_errors.get("error_count", 0),
            "dispatcher": dispatcher_info,
            "intent": {
                "intents": state.metadata.get("last_decision", RouteDecision()).intents,
                "primary_intent": state.metadata.get("last_decision", RouteDecision()).primary_intent,
                "confidence": state.metadata.get("last_decision", RouteDecision()).confidence,
                "method": state.metadata.get("last_decision", RouteDecision()).method,
            },
            "state": state.to_dict(),
        }

    # ------------------------------------------------------------------
    # Backward-compatible helpers (kept for tests)
    # ------------------------------------------------------------------

    def _build_fallback_answer(self, state) -> str:
        """LLM 完全失敗時的簡單結構化摘要備援。"""
        language = state.language or "zh-TW"
        parts: List[str] = []
        for tr in state.tool_results:
            result = tr.get("result", {}) or {}
            if not result.get("success", False):
                continue
            name = tr.get("name", "")
            if name == "get_weather":
                city = result.get("city", "")
                temp = result.get("temperature")
                weather = result.get("weather_description") or result.get("weather", "")
                precip = result.get("precipitation_probability")
                parts.append(
                    f"{city}目前天氣：{weather}，溫度 {temp}°C，降雨機率 {precip}%（資料來源：open-meteo）。"
                )
            elif name == "search_attractions":
                results = result.get("results", []) or []
                city = result.get("city", "")
                if not results:
                    parts.append(f"{city}目前沒有找到符合條件的景點。")
                    continue
                items = []
                for r in results[:5]:
                    rname = r.get("name", "未知")
                    rdist = r.get("district", "")
                    rdesc = r.get("description") or ""
                    d = f"（{rdist}）" if rdist else ""
                    items.append(f"{rname}{d}：{rdesc}")
                parts.append(f"{city}景點：\n" + "\n".join(items))
        if not parts:
            resolved = self.language_manager.resolve(language)
            msgs = {
                "zh-TW": "抱歉，我目前沒有足夠的資訊來回答您的問題。請嘗試換個方式詢問，或提供更詳細的地點與需求。",
                "en": "Sorry, I don't have enough information to answer your question.",
                "ja": "申し訳ありません。お問い合わせにお答えする十分な情報がありません。",
            }
            return msgs.get(resolved, msgs["zh-TW"])
        return "\n\n".join(parts)

    # ------------------------------------------------------------------
    # Answer synthesis (role + language aware)
    # ------------------------------------------------------------------

    _LANGUAGE_NAMES: Dict[str, str] = {
        "zh-TW": "繁體中文",
        "zh-CN": "简体中文",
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
        messages = {
            "zh-TW": "抱歉，我目前沒有足夠的資訊來回答您的問題。請嘗試換個方式詢問，或提供更詳細的地點與需求。",
            "zh-CN": "抱歉，我目前没有足够的信息来回答您的问题。请尝试换个方式提问，或提供更详细的地点与需求。",
            "en": "Sorry, I don't have enough information to answer your question. Please try rephrasing or provide more details about the location and your needs.",
            "ja": "申し訳ありません。お問い合わせにお答えする十分な情報がありません。言い方を変えて再度お尋ねいただくか、詳細な場所やご要望をお知らせください。",
        }
        resolved = self.language_manager.resolve(language)
        return messages.get(resolved, messages["zh-TW"])

    def _context_labels(self, language: str) -> Dict[str, str]:
        return self.language_manager.labels(language)

    def _translate_value(self, value: str, language: str) -> str:
        return self.language_manager.translate_value(value, language)

    def _synthesize_answer(self, state) -> str:
        from src.llm.types import LLMMessage

        state.metadata.setdefault("role", self.default_role)
        state.metadata.setdefault("output_format", self.default_output_format)

        language = state.language or "zh-TW"
        language_name = self.language_manager.name(language)
        role_name = state.metadata.get("role", self.default_role)
        role_tone = self._ROLE_TONE.get(role_name, self._ROLE_TONE["local_guide"])

        # Build language-neutral context from tool results
        context_parts: List[str] = []
        lb = self._context_labels(language)

        # Bug 2b: 若查詢中包含非台北市縣市地名，加入禮貌拒絕說明，
        # 讓 LLM 在回答台北部分的同時，明確說明外縣市不在服務範圍內。
        # out_of_service_entities 儲存在 last_decision.metadata 中（由 IntentRouter 設置）。
        out_of_service_entities = []
        last_decision = state.metadata.get("last_decision")
        if last_decision is not None:
            out_of_service_entities = list(getattr(last_decision, "metadata", {}).get("out_of_service_entities", []))
        if not out_of_service_entities:
            out_of_service_entities = list(state.metadata.get("out_of_service_entities", []))
        if out_of_service_entities:
            entities_str = "、".join(out_of_service_entities)
            context_parts.append(
                f"{lb.get('out_of_scope', '服務範圍說明')}: "
                f"{entities_str} 不在本服務涵蓋範圍內（僅限臺北市），無法提供該地區的天氣與景點資訊。"
            )

        # 根據使用者實際意圖決定哪些段落要輸出，避免強制輸出未詢問的區塊
        # RouteDecision 由 IntentRouter 設定於 state.metadata["last_decision"]，
        # 包含正確的 intents 列表（例如 ["weather", "attraction"]）。
        last_decision = state.metadata.get("last_decision")
        if last_decision is not None:
            intents: List[str] = list(getattr(last_decision, "intents", []))
        else:
            # Fallback: 嘗試從 intent_classification 讀取（舊版相容）
            intent_classification = state.metadata.get("intent_classification", {})
            intents = list(intent_classification.get("intents", []))
            if not intents and intent_classification.get("intent"):
                single = intent_classification.get("intent")
                intents = [single] if single != "mixed" else []

        def _wants(intent_key: str) -> bool:
            return intent_key in intents

        # Weather context
        if _wants("weather") and state.has_called_tool("get_weather"):
            wd = state.get_latest_tool_result("get_weather")
            if wd and wd.get("success"):
                wdata = wd
                city = wdata.get("city", "")
                temp = wdata.get("temperature")
                weather = self._translate_value(
                    wdata.get("weather_description") or wdata.get("weather", ""), language
                )
                precip = wdata.get("precipitation_probability")
                src = wdata.get("source", "open-meteo")
                from datetime import datetime, timezone
                now_str = datetime.now(timezone.utc).astimezone().strftime("%Y-%m-%d %H:%M")
                wi = lb["weather"].format(city=city) + f" {weather}, {lb['temperature']} {temp}°C"
                if precip is not None:
                    wi += f", {lb['precipitation']} {precip}%"
                wi += f" ({lb.get('data_source', '資料來源')} {src}, {lb.get('updated_at', '更新於')} {now_str})"
                daily = wdata.get("daily_forecast") or []
                if daily:
                    wi += f" {lb.get('forecast_header', '未來預報：')}"
                    for day in daily:
                        date = day.get("date", "")
                        tmax = day.get("temperature_max")
                        tmin = day.get("temperature_min")
                        pp = day.get("precipitation_probability_max")
                        wdesc = day.get("weather_description", "")
                        wdesc_t = self._translate_value(wdesc, language)
                        wi += f" {date} {wdesc_t} {tmin}-{tmax}°C, {lb['precipitation']} {pp}%;"
                context_parts.append(wi)

        # Attraction context
        if _wants("attraction") and state.has_called_tool("search_attractions"):
            ad = state.get_latest_tool_result("search_attractions")
            if ad and ad.get("success"):
                # Tool result format: flat dict with success + data fields at top level
                data = ad
                results = data.get("results", [])
                city = data.get("city", "")
                category = data.get("category", "")
                searched_district = (data.get("metadata") or {}).get("searched_district")

                # ---- Evidence Builder: 欄位級確認 ----
                # 僅保留與搜尋行政區一致的結果，防止跨行政區資料洩漏。
                # 每個欄位標註 confirmed / unknown，避免 LLM 編造未驗證的屬性。
                if searched_district:
                    results = [
                        r for r in results
                        if r.get("district") == searched_district
                    ]

                # 若用戶詢問特定景點，但結果中沒有匹配該景點，誠實說沒有找到
                # 僅在未套用類別/行政區過濾時才套用關鍵字匹配；若已有過濾，
                # 工具結果已經過相關性篩選，應直接呈現，避免誤判為「無結果」。
                attraction_keyword = self._extract_attraction_keyword_from_query(
                    state.query or ""
                )
                category_filtered = bool(category or data.get("attraction_classes"))
                if attraction_keyword and results and not category_filtered:
                    matched = any(
                        attraction_keyword
                        in self._translate_value(r.get("name", ""), language)
                        for r in results
                    )
                    if not matched:
                        context_parts.append(
                            lb["attractions_none"].format(city=city, category=category)
                        )
                    else:
                            spots = []
                            for i, r in enumerate(results[:3], 1):
                                name = self._translate_value(
                                    r.get("name", lb["unknown"]), language
                                )
                                dist = self._translate_value(
                                    r.get("district", ""), language
                                )
                                # Evidence: 只有確認欄位才呈現
                                dist_part = (
                                    lb['district_suffix'].format(district=dist)
                                    if dist and dist.lower() != "unknown"
                                    else ""
                                )
                                spots.append(
                                    f"{i}. {name}{dist_part}"
                                )
                            context_parts.append(
                                lb["attractions_header"] + "\n" + "\n".join(spots)
                            )
                elif results:
                    spots = []
                    for i, r in enumerate(results[:3], 1):
                        name = self._translate_value(
                            r.get("name", lb["unknown"]), language
                        )
                        dist = self._translate_value(
                            r.get("district", ""), language
                        )
                        # Evidence: 只有確認欄位才呈現
                        dist_part = (
                            lb['district_suffix'].format(district=dist)
                            if dist and dist.lower() != "unknown"
                            else ""
                        )
                        spots.append(
                            f"{i}. {name}{dist_part}"
                        )
                    context_parts.append(
                        lb["attractions_header"] + "\n" + "\n".join(spots)
                    )
                else:
                    context_parts.append(
                        lb["attractions_none"].format(city=city, category=category)
                    )

        # Transport context
        if _wants("transport") and state.has_called_tool("get_transport_info"):
            td = state.get_latest_tool_result("get_transport_info")
            if td and td.get("success"):
                tdata = td
                origin = tdata.get("origin", "")
                destination = tdata.get("destination", "")
                mode = tdata.get("mode", "driving")
                distance_km = tdata.get("distance_km")
                duration_min = tdata.get("duration_min")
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
                if any(k in (state.query or "") for k in ["、", "和", "與", "以及", "，"]):
                    context_parts.append(
                        lb.get(
                            "transport_boundary",
                            "【交通查詢限制】本系統僅支援兩地點之間的開車路線查詢，不支援多站點路線規劃或最佳旅遊順序安排。",
                        )
                    )

        # Knowledge base context
        if state.has_called_tool("search_knowledge"):
            kd = state.get_latest_tool_result("search_knowledge")
            if kd and kd.get("success"):
                data = kd
                results = data.get("results", [])
                if results:
                    # RAG 結果已經過地點前綴過濾（搜尋時會自動加上行政區/地標），
                    # 結果即為相關資訊，直接呈現；不再以關鍵字再過濾，避免
                    # 「老街」、「古蹟」等類別詞誤判為無結果。
                    items = []
                    for i, r in enumerate(results[:3], 1):
                        text = (r.get("text") or "").strip()
                        text = self.language_manager.translate_rag_text(text, language)
                        meta = r.get("metadata", {}) or {}
                        name = self._translate_value(
                            meta.get("name") or r.get("document_name") or lb["unknown"], language
                        )
                        if text:
                            items.append(f"{i}. {name}: {text[:80]}")
                    context_parts.append(lb["knowledge_header"] + "\n" + "\n".join(items))

        # Hotel context
        if _wants("hotel") and state.has_called_tool("search_hotels"):
            hd = state.get_latest_tool_result("search_hotels")
            if hd and hd.get("success"):
                data = hd
                results = data.get("results", [])
                city = data.get("city", "")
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
        if _wants("restaurant") and state.has_called_tool("search_restaurants"):
            rd = state.get_latest_tool_result("search_restaurants")
            if rd and rd.get("success"):
                data = rd
                results = data.get("results", [])
                city = data.get("city", "")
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

        if not context_parts:
            return self._no_info_message(language)

        # Build simplified context for LLM synthesis (Context Builder pattern)
        synthesis_context = self._build_synthesis_context(state, context_parts, language)

        # Classify which content types are present, so the response structure
        # is driven by actual data rather than a fixed template.
        weather_label = lb.get("weather", "天氣")
        attractions_header = lb.get("attractions_header", "景點")
        attractions_none = lb.get("attractions_none", "")
        knowledge_header = lb.get("knowledge_header", "相關")
        hotels_header = lb.get("hotels_header", "住宿")
        restaurants_header = lb.get("restaurants_header", "餐廳")

        has_weather = any(p.startswith(weather_label) or "天氣" in p[:8] for p in context_parts)
        has_attractions_results = any(
            p.startswith(attractions_header) for p in context_parts
        )
        has_attractions_none = any(
            p.startswith(attractions_none.split("{")[0]) if attractions_none else False
            for p in context_parts
        )
        has_knowledge = any(p.startswith(knowledge_header) for p in context_parts)
        has_hotels = any(p.startswith(hotels_header) for p in context_parts)
        has_restaurants = any(p.startswith(restaurants_header) for p in context_parts)
        has_transport = any("開車" in p or "步行" in p or "騎車" in p for p in context_parts)

        # Use LLM to organize final response
        language_name = self.language_manager.name(language)
        role_name = state.metadata.get("role", self.default_role)
        role_tone = self._ROLE_TONE.get(role_name, self._ROLE_TONE["local_guide"])

        try:
            base_system_prompt = self.prompt_manager.compose_system_prompt(state)
        except Exception:
            base_system_prompt = SYSTEM_PROMPT

        context_text = "\n".join(synthesis_context["context_lines"])
        user_query = state.query or ""

        sys_prompt_lines = [
            f"最終回答語言：必須使用 {language_name} 撰寫回覆，全文不得使用其他語言。如果使用者使用 {language_name} 提問，必須用 {language_name} 回答；不得混用其他語言。",
            "",
            base_system_prompt,
            "",
            f"角色語氣：{role_tone}",
            "",
            "你是一位專業的觀光 AI 代理人，擅長根據使用者的需求推薦適合的景點與活動。",
            "",
            "根據以下參考資訊與用戶提問，生成一份溫暖、實用、有條理的旅遊建議回覆：",
            "",
            "參考資訊：",
            context_text,
            "",
            "用戶提問：" + user_query,
            "",
            "回覆結構（依實際可用資料動態調整，不要輸出空的區塊）：",
            f"1. 開頭：以 {language_name} 友善問候，簡要回應使用者的需求。（必須包含）",
        ]

        # 動態加入區塊：只有在有實際資料時才加入
        block_counter = 2
        if has_weather:
            sys_prompt_lines.append(
                f"{block_counter}. 天氣摘要：若有天氣資訊，先以一句話簡要說明當地天氣與降雨機率。"
            )
            block_counter += 1
        if has_attractions_results:
            sys_prompt_lines.append(
                f"{block_counter}. 景點推薦：列出參考資訊中的景點，每個景點包含名稱、地點、簡要說明。"
            )
            block_counter += 1
        if has_attractions_none:
            sys_prompt_lines.append(
                f"{block_counter}. 查無結果：誠實說明未找到符合條件的景點，並建議使用者調整條件（例如更換分類或行政區）。"
            )
            block_counter += 1
        if has_knowledge:
            sys_prompt_lines.append(
                f"{block_counter}. 相關資訊：列出參考資訊中的相關知識內容。"
            )
            block_counter += 1
        if has_transport:
            sys_prompt_lines.append(
                f"{block_counter}. 交通資訊：簡要說明兩地點間的交通方式、距離與時間。"
            )
            block_counter += 1
        if has_hotels:
            sys_prompt_lines.append(
                f"{block_counter}. 住宿推薦：列出參考資訊中的住宿選項。"
            )
            block_counter += 1
        if has_restaurants:
            sys_prompt_lines.append(
                f"{block_counter}. 餐廳推薦：列出參考資訊中的餐廳選項。"
            )
            block_counter += 1

        # 結尾區塊（必須包含）
        sys_prompt_lines.append(
            f"{block_counter}. 結尾：若有資料，誠懇邀請使用者補充偏好以便進一步推薦；若無資料，誠實說明並建議調整查詢條件。"
        )

        sys_prompt_lines.extend(
            [
                "",
                "回覆要求：",
                f"1. 全文使用 {language_name} 回覆。",
                "2. 純文字輸出：不要使用 Markdown 標記（不要 #、**、*、>、- 等符號），使用簡單段落與數字條列式（1. 2. 3.）。",
                f"3. 語氣需符合所選角色（在地導遊親切口語 / 專業客服結構化正式 / 文化專家具文化解說深度）。",
                f"4. 所有景點、天氣、資訊必須來自參考資訊，禁止虛構工具未回傳的內容。",
                f"5. 資訊不足時，誠實說明並建議提供更詳細的地點與需求。若資料庫未提供某欄位（例如室內/戶外、親子適合度），必須誠實說「資料庫未提供此資訊，無法確認」，不得自行推測。**多個景點若都缺少相同欄位，請合併成一句說明，避免重複刷屏**。",
                f"6. 不要規劃多日行程、不要規劃景點順序、不要虛構交通路線，只呈現工具回傳的單一查詢結果。\n"
                f"7. 行政區一致性：所有推薦景點的行政區必須與使用者查詢的行政區一致，不得混入其他行政區的景點。\n"
                f"8. 若使用者提到「下雨」、「室內」等條件，請特別說明該景點是否適合雨天參觀；若資料庫未提供室內/戶外屬性，必須誠實說明無法確認。\n"
                f"9. 結尾誘導必須嚴格收斂在系統支援的功能（查詢台北市行政區景點、查詢未來 7 天天氣）。**不要誘導使用者補充飯店早餐、公車班次等系統無法處理的條件**。\n"
                f"10. 嚴禁使用簡體中文，全文必須使用繁體中文撰寫，不得混用簡體字（例如「很高兴」、「协助」等）。",
            ]
        )
        sys_prompt = "\n".join(sys_prompt_lines)

        # LLM 最終答案合成（參考 api_sample.py 成功模式：單一 user 訊息、不設 max_tokens）
        llm_error = None
        for attempt in range(2):
            try:
                # 將系統指令與參考資訊合併為單一 user 訊息（參考 api_sample.py 模式）
                # Bug 3: 條件化天氣摘要——只有使用者詢問天氣時才輸出天氣摘要區塊
                structure_items = [
                    ("開頭", f"以 {language_name} 友善問候，簡要回應使用者的需求。"),
                ]
                if has_weather:
                    structure_items.append(
                        ("天氣摘要", "若有天氣資訊，先以一句話簡要說明當地天氣與降雨機率，並註明資料地點、來源與更新時間。")
                    )
                if has_attractions_results:
                    structure_items.append(
                        ("景點推薦", "列出參考資訊中的景點，每個景點包含名稱、地點、簡要說明，並依旅遊型態分類（例如：悠閒散步、文化歷史、自然景觀、健行踏青）。")
                    )
                if has_attractions_none:
                    structure_items.append(
                        ("查無結果", "誠實說明未找到符合條件的景點，並建議使用者調整條件（例如更換分類或行政區）。")
                    )
                if has_knowledge:
                    structure_items.append(
                        ("相關資訊", "列出參考資訊中的相關知識內容。")
                    )
                if has_transport:
                    structure_items.append(
                        ("交通資訊", "簡要說明兩地點間的交通方式、距離與時間。")
                    )
                if has_hotels:
                    structure_items.append(
                        ("住宿推薦", "列出參考資訊中的住宿選項。")
                    )
                if has_restaurants:
                    structure_items.append(
                        ("餐廳推薦", "列出參考資訊中的餐廳選項。")
                    )
                structure_items.append(
                    ("結尾", "若有資料，誠懇邀請使用者補充偏好以便進一步推薦；若無資料，誠實說明並建議調整查詢條件。")
                )
                structure_text = "".join(
                    f"{i}. {title}: {desc}\n" for i, (title, desc) in enumerate(structure_items, 1)
                )

                combined_prompt = (
                    "你是一位專業的觀光 AI 代理人，擅長根據使用者的需求推薦適合的景點與活動。\n\n"
                    "根據以下參考資訊與用戶提問，生成一份溫暖、實用、有條理的旅遊建議回覆：\n\n"
                    "參考資訊：\n"
                    + context_text
                    + "\n\n"
                    "用戶提問：" + user_query
                    + "\n\n"
                    "回覆結構（請依此順序撰寫）：\n"
                    + structure_text
                    + "\n"
                    "回覆要求：\n"
                    f"1. 全文使用 {language_name} 回覆。\n"
                    "2. 純文字輸出：不要使用 Markdown 標記（不要 #、**、*、>、- 等符號），使用簡單段落與數字條列式（1. 2. 3.）。\n"
                    f"3. 語氣需符合所選角色（在地導遊親切口語 / 專業客服結構化正式 / 文化專家具文化解說深度）。\n"
                    f"4. 所有景點、天氣、資訊必須來自參考資訊，禁止虛構工具未回傳的內容。\n"
                    f"5. 資訊不足時，誠實說明並建議提供更詳細的地點與需求。若資料庫未提供某欄位（例如室內/戶外、親子適合度），必須誠實說「資料庫未提供此資訊，無法確認」，不得自行推測。**多個景點若都缺少相同欄位，請合併成一句說明，避免重複刷屏**。\n"
                    f"6. 不要規劃多日行程、不要規劃景點順序、不要虛構交通路線，只呈現工具回傳的單一查詢結果。\n"
                    f"7. 行政區一致性：所有推薦景點的行政區必須與使用者查詢的行政區一致，不得混入其他行政區的景點。\n"
                    f"8. 若使用者提到「下雨」、「室內」等條件，請特別說明該景點是否適合雨天參觀；若資料庫未提供室內/戶外屬性，必須誠實說明無法確認。\n"
                    f"9. 結尾誘導必須嚴格收斂在系統支援的功能（查詢台北市行政區景點、查詢未來 7 天天氣）。**不要誘導使用者補充飯店早餐、公車班次等系統無法處理的條件**。\n"
                    f"10. 嚴禁使用簡體中文，全文必須使用繁體中文撰寫，不得混用簡體字（例如「很高兴」、「协助」等）。"
                )

                response = self.llm_client.complete(
                    messages=[
                        LLMMessage.user(combined_prompt),
                    ],
                    temperature=0.5,
                    # 不設定 max_tokens，使用模型預設值（參考 api_sample.py）
                )
                content = response.content or ""
                finish_reason = getattr(response, "finish_reason", None)

                if content.strip():
                    return content.strip()

                # content 為空：判斷是否因為 Token 截斷
                if finish_reason == "length":
                    # 輸出被截斷，嘗試精簡上下文後重試
                    if attempt == 0:
                        # 保留前 3 個景點和前 2 個 RAG 結果，減少輸入長度
                        synthesis_context = self._build_synthesis_context(
                            state, context_parts, language, max_attractions=3, max_knowledge=2
                        )
                        context_text = "\n".join(synthesis_context["context_lines"])
                        # 重新組合 combined_prompt
                        # Bug 3: 條件化天氣摘要
                        retry_structure_items = [
                            ("開頭", f"以 {language_name} 友善問候，簡要回應使用者的需求。"),
                        ]
                        if has_weather:
                            retry_structure_items.append(
                                ("天氣摘要", "若有天氣資訊，先以一句話簡要說明當地天氣與降雨機率，並註明資料地點、來源與更新時間。")
                            )
                        if has_attractions_results:
                            retry_structure_items.append(
                                ("景點推薦", "列出參考資訊中的景點，每個景點包含名稱、地點、簡要說明。")
                            )
                        if has_attractions_none:
                            retry_structure_items.append(
                                ("查無結果", "誠實說明未找到符合條件的景點，並建議使用者調整條件。")
                            )
                        if has_knowledge:
                            retry_structure_items.append(
                                ("相關資訊", "列出參考資訊中的相關知識內容。")
                            )
                        if has_transport:
                            retry_structure_items.append(
                                ("交通資訊", "簡要說明兩地點間的交通方式、距離與時間。")
                            )
                        if has_hotels:
                            retry_structure_items.append(
                                ("住宿推薦", "列出參考資訊中的住宿選項。")
                            )
                        if has_restaurants:
                            retry_structure_items.append(
                                ("餐廳推薦", "列出參考資訊中的餐廳選項。")
                            )
                        retry_structure_items.append(
                            ("結尾", "若有資料，誠懇邀請使用者補充偏好以便進一步推薦；若無資料，誠實說明並建議調整查詢條件。")
                        )
                        retry_structure_text = "".join(
                            f"{i}. {title}: {desc}\n" for i, (title, desc) in enumerate(retry_structure_items, 1)
                        )
                        combined_prompt = (
                            "你是一位專業的觀光 AI 代理人，擅長根據使用者的需求推薦適合的景點與活動。\n\n"
                            "根據以下參考資訊與用戶提問，生成一份溫暖、實用、有條理的旅遊建議回覆：\n\n"
                            "參考資訊：\n"
                            + context_text
                            + "\n\n"
                            "用戶提問：" + user_query
                            + "\n\n"
                            "回覆結構（請依此順序撰寫）：\n"
                            + retry_structure_text
                            + "\n"
                            "回覆要求：\n"
                            f"1. 全文使用 {language_name} 回覆。\n"
                            "2. 純文字輸出：不要使用 Markdown 標記（不要 #、**、*、>、- 等符號），使用簡單段落與數字條列式（1. 2. 3.）。\n"
                            f"3. 語氣需符合所選角色（在地導遊親切口語 / 專業客服結構化正式 / 文化專家具文化解說深度）。\n"
                            f"4. 所有景點、天氣、資訊必須來自參考資訊，禁止虛構工具未回傳的內容。\n"
                            f"5. 資訊不足時，誠實說明並建議提供更詳細的地點與需求。若資料庫未提供某欄位，必須誠實說「資料庫未提供此資訊，無法確認」，不得自行推測。**多個景點若都缺少相同欄位，請合併成一句說明，避免重複刷屏**。\n"
                            f"6. 不要規劃多日行程、不要虛構交通時間或營業時間（僅允許簡單半日路線串聯工具回傳的景點），只呈現工具回傳的單一查詢結果。\n"
                            f"7. 行政區一致性：所有推薦景點的行政區必須與使用者查詢的行政區一致，不得混入其他行政區的景點。\n"
                            f"8. 若使用者提到「下雨」、「室內」等條件，請特別說明該景點是否適合雨天參觀；若資料庫未提供室內/戶外屬性，必須誠實說明無法確認。\n"
                            f"9. 結尾誘導必須嚴格收斂在系統支援的功能（查詢台北市行政區景點、查詢未來 7 天天氣）。**不要誘導使用者補充飯店早餐、公車班次等系統無法處理的條件**。\n"
                            f"10. 嚴禁使用簡體中文，全文必須使用繁體中文撰寫，不得混用簡體字（例如「很高兴」、「协助」等）。"
                        )
                        continue
                    else:
                        llm_error = RuntimeError("LLM output truncated (finish_reason=length) after retry")
                        break
                else:
                    llm_error = RuntimeError(f"LLM returned empty content (finish_reason={finish_reason})")
                    break

            except Exception as exc:
                llm_error = exc
                # 短暫等待後重試
                import time as _time
                _time.sleep(0.5 * (attempt + 1))
                continue

        # LLM 全部失敗，回退到結構化規則式摘要
        if llm_error:
            logger.warning("LLM synthesis failed, using structured rule-based fallback", error=str(llm_error))

        return self._build_structured_fallback(synthesis_context, language)

    # ------------------------------------------------------------------
    # Context Builder: 精簡 LLM 合成上下文（P1 優化）
    # ------------------------------------------------------------------

    def _build_synthesis_context(
        self,
        state,
        context_parts: List[str],
        language: str,
        max_attractions: int = 5,
        max_knowledge: int = 3,
    ) -> Dict[str, Any]:
        """從原始 context_parts 建立精簡的合成上下文，減少輸入 Token 數。

        僅保留 LLM 最終答案合成所需的必要欄位，避免傳輸完整 JSON 描述。
        """
        lb = self._context_labels(language)
        simplified: List[str] = []

        for part in context_parts:
            # Weather: 已經是精簡格式，保留
            if part.startswith(lb.get("weather", "天氣")) or "天氣" in part[:10]:
                simplified.append(part)
                continue

            # Attractions: 限制數量，只保留名稱、地點、簡短描述
            if part.startswith(lb.get("attractions_header", "景點")) or "景點" in part[:10]:
                lines = part.split("\n")
                header = lines[0] if lines else ""
                simplified.append(header)
                count = 0
                for line in lines[1:]:
                    if count >= max_attractions:
                        break
                    if line.strip():
                        # 提取景點名稱和地區（格式：1. 名稱（地區））
                        simplified.append(line[:120])
                        count += 1
                continue

            # Knowledge: 限制數量，只保留名稱和前 60 字描述
            if part.startswith(lb.get("knowledge_header", "相關")) or "資訊" in part[:10]:
                lines = part.split("\n")
                header = lines[0] if lines else ""
                simplified.append(header)
                count = 0
                for line in lines[1:]:
                    if count >= max_knowledge:
                        break
                    if line.strip():
                        simplified.append(line[:100])
                        count += 1
                continue

            # Transport, Hotel, Restaurant: 已經是精簡格式，保留但截斷
            simplified.append(part[:200])

        return {
            "context_lines": simplified,
            "max_attractions": max_attractions,
            "max_knowledge": max_knowledge,
        }

    def _build_structured_fallback(self, synthesis_context: Dict[str, Any], language: str) -> str:
        """LLM 完全失效時的結構化規則式答案備援。

        不再直接拼接原始 Context，而是按區塊組織，確保可讀性。
        """
        lb = self._context_labels(language)
        sections: List[str] = []

        context_lines = synthesis_context.get("context_lines", [])

        # 區分天氣、景點、其他
        weather_lines = []
        attraction_lines = []
        other_lines = []

        for line in context_lines:
            if "天氣" in line or "溫度" in line or "降雨" in line:
                weather_lines.append(line)
            elif line.startswith(("1.", "2.", "3.", "4.", "5.")) and any(
                kw in line for kw in ["區", "區", "館", "場", "園", "街"]
            ):
                attraction_lines.append(line)
            else:
                other_lines.append(line)

        if weather_lines:
            sections.append("天氣資訊：" + " | ".join(weather_lines))

        if attraction_lines:
            sections.append("景點推薦：\n" + "\n".join(attraction_lines))

        if other_lines:
            sections.append("補充資訊：\n" + "\n".join(other_lines))

        if not sections:
            return self._no_info_message(language)

        return "\n\n".join(sections)

    # ------------------------------------------------------------------
    # LLM / tool execution helpers
    # ------------------------------------------------------------------

    def _prepare_messages(self, state):
        from src.agent_core.message_formatter import MessageFormatter
        formatter = MessageFormatter()

        system_prompt = self._build_system_prompt(state)
        messages = [msg for msg in state.messages if msg.get("role") != "system"]
        messages = [{"role": "system", "content": system_prompt}] + messages

        return formatter.to_openai_format(messages)

    def _build_system_prompt(self, state: AgentState) -> str:
        if "role" not in state.metadata:
            state.metadata["role"] = self.default_role
        if "output_format" not in state.metadata:
            state.metadata["output_format"] = self.default_output_format

        city = self._extract_city_from_query(state.query)
        if city:
            state.metadata["city"] = city

        # Use prompt strategy if specified, otherwise fall back to SYSTEM_PROMPT
        if self.prompt_strategy:
            system_prompt = self._load_prompt_strategy(self.prompt_strategy)
        else:
            system_prompt = SYSTEM_PROMPT

        today = datetime.now().strftime("%Y-%m-%d")
        system_prompt = f"【今日日期：{today}】\n\n{system_prompt}"

        if city:
            system_prompt = system_prompt.replace("{city}", city)

        tool_instructions = self._build_tool_instructions()
        system_prompt += f"\n\n{tool_instructions}"

        language = state.language or "zh-TW"
        language_name = self.language_manager.name(language)
        system_prompt += f"\n\n最終回答語言：必須使用 {language_name} 撰寫回覆，全文不得使用其他語言。如果使用者要求特定語言（例如日文、英文），請優先遵循使用者的語言要求。"

        if state.attempt > 0 and state.feedback:
            errors = [{"error_type": fb.get("code", "EVALUATION_FAILURE").lower().replace("_", " ")}
                      for fb in state.feedback if isinstance(fb, dict)]
            if errors:
                retry_prompt = self.prompt_manager.compose_retry_prompt(state, errors)
                system_prompt += f"\n\n{retry_prompt}"

        return system_prompt

    def _build_tool_instructions(self) -> str:
        tool_descriptions = []
        for tool in self.tools:
            tool_descriptions.append(f"- {tool.name}({self._format_tool_params(tool)}) - {tool.description}")
        tools_text = "\n".join(tool_descriptions)

        return f"""可用工具：
{tools_text}

原則：
- 使用者詢問天氣 → 呼叫 get_weather
- 使用者詢問景點 → 呼叫 search_attractions
- 不支援的需求（如住宿、餐廳、交通、多站點路線、多日行程）誠實說明無法提供，不要虛構
- 工具回傳結構化資料，你需整理成自然語言回答
- 不要虛構工具沒有的資訊
- 回答語言跟隨使用者查詢語言（state.language）
- 純文字輸出：不要使用 Markdown 標記（不要 #、**、*、>、- 等符號），不要使用表情符號（Emoji），不要使用 --- 分隔線
- 推薦景點數量：建議列 2-3 個，不要超過 3 個
- 不要規劃景點順序、不要規劃多站點路線、不要虛構交通路線"""

    def _format_tool_params(self, tool) -> str:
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

    def _get_tool_schemas(self) -> List[Dict]:
        from src.tools import get_tool_registry
        return get_tool_registry().get_schemas_dict()

    def _call_llm(self, messages, tools, temperature=None, max_tokens=None):
        from src.observability import trace_llm_call, get_logger
        from src.llm.types import LLMMessage, LLMTool, ModelExhaustedError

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
                    temperature=temperature if temperature is not None else self.temperature,
                    max_tokens=max_tokens if max_tokens is not None else self.max_tokens,
                )
                from types import SimpleNamespace
                mock_response = SimpleNamespace()
                mock_choice = SimpleNamespace()
                mock_message = SimpleNamespace()
                mock_message.content = response.content
                mock_message.tool_calls = response.tool_calls
                mock_choice.message = mock_message
                mock_choice.finish_reason = getattr(response, "finish_reason", None)
                mock_response.choices = [mock_choice]
                mock_response.usage = getattr(response, "usage", None)
                mock_response.raw = response
                mock_response.finish_reason = getattr(response, "finish_reason", None)
                return mock_response
            except ModelExhaustedError as e:
                logger.error("all_models_exhausted", tried_models=e.tried_models)
                raise
            except Exception as e:
                raise RuntimeError(f"LLM API 呼叫失敗: {e}")

    def _format_tool_calls(self, tool_calls) -> List[Dict]:
        from src.agent_core.message_formatter import MessageFormatter
        formatter = MessageFormatter()
        tool_calls_data = []
        for tc in tool_calls:
            if isinstance(tc, dict):
                tool_calls_data.append({
                    "id": tc.get("id", ""),
                    "type": tc.get("type", "function"),
                    "function": {
                        "name": tc.get("function", {}).get("name", ""),
                        "arguments": tc.get("function", {}).get("arguments", "{}")
                    }
                })
            else:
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

    @staticmethod
    def _parse_tool_arguments(raw_arguments: str) -> Dict[str, Any]:
        """Parse LLM tool call arguments with JSON protection.

        Raises ValueError if arguments are invalid JSON or not a dict.
        """
        try:
            args = json.loads(raw_arguments or "{}")
        except json.JSONDecodeError as exc:
            raise ValueError(f"Invalid tool arguments JSON: {exc}") from exc
        if not isinstance(args, dict):
            raise ValueError("Tool arguments must be a JSON object")
        return args

    @staticmethod
    def _normalize_tool_result(result: Any) -> Dict[str, Any]:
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

    def _extract_attraction_keyword_from_query(self, query: str) -> Optional[str]:
        """從查詢中提取用戶詢問的特定景點關鍵詞。

        用於偵測用戶是否在詢問特定景點（如「外星人博物館」），
        以便在工具回傳無關結果時，誠實回覆「沒有找到」而非列出無關景點。
        """
        import re

        suffixes = [
            "博物館", "公園", "塔", "館", "寺", "廟", "步道",
            "紀念館", "廣場", "街", "路", "溫泉", "瀑布", "湖", "山",
        ]
        best_match: Optional[str] = None
        for suffix in suffixes:
            # 限制 suffix 前面最多 4 個非標點字符，避免匹配整個句子
            # 例如 "台北有沒有外星人博物館" 應只提取 "外星人博物館"
            pattern = f"[^\\s，。！？、]{{1,4}}{re.escape(suffix)}"
            matches = re.findall(pattern, query)
            if matches:
                candidate = max(matches, key=len)
                if best_match is None or len(candidate) > len(best_match):
                    best_match = candidate
        return best_match


# Backward compatibility
class Agent:
    """Backward compatible Agent wrapper."""

    def __init__(
        self,
        api_key: Optional[str] = None,
        enable_safety: bool = True,
        prompt_strategy: str = "minimal",
        **kwargs,
    ):
        self.core = AgentCore(api_key=api_key, enable_safety=enable_safety, prompt_strategy=prompt_strategy, **kwargs)
        # Wire the dispatcher's execute_fn through this Agent instance so
        # that patching agent._execute_tool (as existing tests do) takes effect.
        self.core.tool_dispatcher._execute_fn = lambda name, args: self._execute_tool(name, args)

    def _execute_tool(self, name: str, args: Dict[str, Any]) -> Dict[str, Any]:
        return self.core._tool_executor.execute(name, args)

    def __getattr__(self, name):
        return getattr(self.core, name)

    def run(self, user_query: str) -> Dict[str, Any]:
        return self.core.run(user_query)

    def run_with_state(self, state):
        return self.core.run_with_state(state)


def create_agent(
    api_key: Optional[str] = None,
    enable_safety: bool = True,
    prompt_strategy: str = "minimal",
    **kwargs,
):
    """Factory function to create agent"""
    return Agent(api_key=api_key, enable_safety=enable_safety, prompt_strategy=prompt_strategy, **kwargs)
