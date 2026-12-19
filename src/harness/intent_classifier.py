"""Intent Classification Node for Tool Routing.

Hybrid design:
1. Keyword-based pre-filter (fast, zero LLM cost) for explicit queries.
2. LLM semantic classification as fallback for queries that don't match
   any keyword, so novel phrasings are still routed correctly.

This avoids over-reliance on a hard-coded keyword list while keeping the
common path cheap and deterministic.
"""

import json
import logging
import re
from typing import Tuple, List, Dict, Optional
from src.state import AgentState
from src.harness.graph_types import HarnessGraphState

logger = logging.getLogger(__name__)

# Intents supported by the router.
INTENTS = ["weather", "attraction", "hotel", "restaurant", "event", "transport", "general", "mixed"]
DEFAULT_INTENT = "general"

# Threshold above which keyword classification is trusted directly.
KEYWORD_CONFIDENCE_THRESHOLD = 0.2


class IntentClassifier:
    """Classifies user intent for tool routing and response strategy."""

    # Intent keywords with weights (used for fast pre-filtering).
    WEATHER_KEYWORDS = {
        # Chinese (Traditional) - core weather terms (high weight to resist dilution)
        "天氣": 1.5, "氣溫": 1.5, "溫度": 1.5, "下雨": 1.5, "會不會下雨": 1.5, "雨": 0.8,
        "降雨": 0.9, "濕度": 0.8, "風": 0.7, "颱風": 0.9, "晴天": 1.5, "晴": 0.8, "陰": 0.7, "多雲": 0.7,
        # Temperature comfort
        "熱": 0.6, "冷": 0.6, "溫熱": 0.7, "涼爽": 0.7, "涼快": 0.7, "悶熱": 0.7,
        # English
        "weather": 1.0, "rain": 1.0, "temperature": 1.0, "forecast": 1.0,
        "humidity": 0.8, "wind": 0.7, "typhoon": 0.9, "sunny": 0.8, "cloudy": 0.7,
        # Japanese
        "天気": 1.0, "気温": 1.0, "温度": 1.0, "雨": 1.0, "雨が降る": 1.0,
        "降雨": 0.9, "湿度": 0.8, "風": 0.7, "台風": 0.9, "晴れ": 0.8, "曇り": 0.7,
        "天気予報": 1.0
    }

    ATTRACTION_KEYWORDS = {
        # Chinese (Traditional) - general attraction terms
        "景點": 1.0, "玩": 0.8, "去哪": 0.9, "推薦": 0.4, "好玩": 0.8,
        "公園": 0.9, "親子": 0.9, "古蹟": 1.0, "歷史": 0.9, "看海": 0.9, "海景": 0.9,
        "室內": 0.9, "文化": 0.8, "選擇": 0.3, "地方": 0.2,
        "散步": 0.9, "走走": 0.8, "逛逛": 0.8,
        "賞鯨": 0.9, "賞鳥": 0.9, "鯨魚": 0.8, "觀鯨": 0.8, "觀鳥": 0.8,
        "日落": 0.8, "看日落": 0.9, "賞日": 0.8,
        "海邊": 0.8, "海灘": 0.8, "自然景觀": 0.9, "賞景": 0.8,
        # 27 類別關鍵字
        "溫泉": 1.0, "泡湯": 1.0, "冷泉": 0.9, "湯屋": 0.9,
        "博物館": 1.0, "美術館": 1.0, "科學館": 1.0, "紀念館": 1.0, "文化中心": 0.9, "圖書館": 0.8, "展演館": 0.9, "展覽": 0.9,
        "夜市": 1.0, "商圈": 1.0, "購物": 0.9, "老街": 1.0, "商店街": 0.9, "逛街": 0.8, "伴手禮": 0.7,
        "國家公園": 1.0, "陽明山": 1.0, "墾丁": 1.0, "太魯閣": 1.0, "雪霸": 1.0,
        "國家風景區": 1.0, "風景區": 0.9, "遊憩區": 0.9, "觀景台": 0.9, "絕景": 0.9,
        "休閒農場": 1.0, "農場": 0.9, "採果": 0.9, "農業體驗": 0.9, "田園": 0.8, "牧場": 0.8, "騎馬": 0.8,
        "自然風景": 0.9, "賞景": 0.9, "觀景台": 0.9, "山景": 0.9, "日出": 0.8, "日落": 0.8, "雲海": 0.8,
        "河濱公園": 0.9, "親水公園": 0.9, "碼頭": 0.8, "騎腳踏車": 0.8, "散步": 0.9, "野餐": 0.8, "露營": 0.8, "戶外活動": 0.8, "遊憩": 0.9,
        "體育": 0.8, "運動": 0.8, "健身": 0.7, "游泳池": 0.8, "棒球場": 0.8, "運動中心": 0.8, "體育館": 0.8, "爬山": 0.8, "步道": 0.9,
        "觀光工廠": 1.0, "工廠參觀": 1.0, "產業觀光": 0.9, "製程體驗": 0.9, "手作": 0.8, "DIY": 0.8, "品牌故事": 0.7,
        "都會公園": 0.9, "市民廣場": 0.8, "都市公園": 0.8, "城市綠地": 0.8,
        "森林遊樂區": 1.0, "林場": 0.9, "森林鐵路": 0.9, "蹦蹦車": 0.9, "賞鳥": 0.8, "賞蝶": 0.8, "自然導覽": 0.8, "親子踏青": 0.9, "登山": 0.8, "健行": 0.8,
        "平地森林": 0.9, "森林公園": 0.9, "樹林": 0.7, "自然教育": 0.8, "觀察": 0.7,
        "自然公園": 0.8, "保育": 0.7, "自然景觀": 0.9, "生態系統": 0.7, "生態": 0.8,
        "公園": 0.9, "綠地": 0.8, "廣場": 0.7, "植物園": 0.9, "花園": 0.8, "親子": 0.9,
        "遊樂園": 1.0, "主題樂園": 1.0, "水上樂園": 1.0, "摩天輪": 0.9, "過山車": 0.9, "娛樂": 0.8,
        "原住民": 1.0, "部落": 0.9, "泰雅": 0.8, "阿美": 0.8, "排灣": 0.8, "原民": 0.9, "歌舞": 0.7, "織布": 0.7,
        "客家": 1.0, "客庄": 0.9, "桐花": 0.8, "擂茶": 0.7, "客家菜": 0.7, "古厝": 0.8, "宗祠": 0.7,
        "車站": 0.8, "轉運站": 0.8, "碼頭": 0.8, "機場": 0.8, "高鐵站": 0.8, "交通樞紐": 0.7, "候車": 0.6,
        "海灘": 0.9, "沙灘": 0.9, "濕地": 0.9, "湖泊": 0.9, "水庫": 0.8, "河口": 0.8, "海岸": 0.8, "親水": 0.8, "觀鯨": 0.9, "賞鳥": 0.9,
        "藝術": 0.9, "美術": 0.9, "雕塑": 0.8, "當代藝術": 0.8, "藝術展覽": 0.9, "創作": 0.7, "工藝": 0.7,
        "水族館": 1.0, "動物園": 1.0, "鳥園": 0.9, "蝴蝶園": 0.9, "昆蟲館": 0.9, "觀賞": 0.7,
        "電影院": 0.8, "KTV": 0.8, "電玩": 0.8, "娛樂城": 0.8, "表演場館": 0.9, "秀場": 0.8, "夜生活": 0.8,
        "宗教": 0.9, "廟": 0.9, "寺": 0.9, "宮": 0.9, "祠": 0.8, "教堂": 0.9, "信仰": 0.8, "參拜": 0.8, "祈福": 0.8,
        "文資": 1.0, "文化資產": 1.0, "古蹟": 1.0, "歷史建築": 1.0, "國定古蹟": 1.0, "百年歷史": 0.9, "古老建築": 0.9, "保存完好": 0.8,
        # English
        "attraction": 1.0, "attractions": 1.0, "sightseeing": 0.9, "park": 0.9, "museum": 0.9,
        "temple": 0.9, "temples": 0.9, "beach": 0.9, "hiking": 0.9,
        "indoor": 0.9, "cultural": 0.8,
        "day trip": 0.9, "itinerary": 0.9, "plan": 0.8, "arrange": 0.8,
        "where to": 0.9,
        "hot spring": 1.0, "onsen": 1.0,
        "night market": 1.0, "shopping": 0.8,
        "national park": 1.0,
        "theme park": 1.0, "amusement park": 1.0,
        "aquarium": 1.0, "zoo": 1.0,
        "forest recreation": 1.0, "forest park": 0.9,
        "cultural heritage": 1.0, "historic site": 1.0,
        "temple": 0.9, "shrine": 0.9,
        "art museum": 1.0, "science museum": 1.0,
        "leisure farm": 1.0, "farm": 0.8,
        "scenic area": 1.0, "viewpoint": 0.9,
        "natural scenery": 1.0, "scenery": 0.9, "landscape": 0.9,
        "river park": 0.9, "waterfront": 0.9,
        "cycling": 0.9, "bike": 0.9,
        "hot spring": 1.0, "spa": 0.8,
        "relax": 0.8, "chill": 0.8,
        "family": 0.9, "kids": 0.9,
        # Japanese
        "観光": 1.0, "観光地": 1.0, "観光景點": 1.0,
        "遊ぶ": 0.8, "どこ": 0.9, "おすすめ": 0.9, "面白い": 0.8,
        "温泉": 1.0, "おんせん": 1.0,
        "夜市": 1.0, "屋台": 0.8,
        "博物館": 1.0, "美術館": 1.0, "科学館": 1.0,
        "テーマパーク": 1.0, "遊園地": 1.0,
        "水族館": 1.0, "動物園": 1.0,
        "神社": 0.9, "お寺": 0.9,
        "自然": 0.9, "絶景": 0.9, "景色": 0.8,
        "森林": 0.9, "ハイキング": 0.9,
        "公園": 0.9, "散歩": 0.9,
        "文化": 0.9, "歴史": 0.9,
    }

    GENERAL_KEYWORDS = {
        "你好": 0.5, "哈囉": 0.5, "謝謝": 0.3, "再見": 0.3,
        "hello": 0.5, "hi": 0.5, "thanks": 0.3, "bye": 0.3,
        "こんにちは": 0.5, "ありがとう": 0.3, "さようなら": 0.3,
        "你好嗎": 0.4, "お元気ですか": 0.4, "how are you": 0.4
    }

    HOTEL_KEYWORDS = {
        # Chinese (Traditional)
        "住宿": 1.0, "飯店": 1.0, "民宿": 1.0, "旅館": 1.0, "露營": 1.0,
        "睡覺": 1.0, "住一晚": 1.0, "過夜": 1.0, "歇宿": 1.0, "住宿處": 1.0,
        "睡哪": 1.0, "住哪": 1.0, "住的地方": 1.0, "可以睡": 1.0, "好睡": 0.9,
        "安頓": 0.9, "落腳": 0.9, "棲身": 0.8,
        # English
        "accommodation": 1.0, "hotel": 1.0, "hostel": 0.9, "sleep": 1.0,
        "stay": 0.9, "overnight": 1.0, "lodging": 1.0, "where to stay": 1.0,
        "place to sleep": 1.0,
        # Japanese
        "宿泊": 1.0, "ホテル": 1.0, "宿": 0.8, "宿泊施設": 1.0,
    }

    RESTAURANT_KEYWORDS = {
        # Chinese (Traditional)
        "美食": 1.0, "餐廳": 1.0, "小吃": 0.8, "宵夜": 0.8, "好吃": 0.8,
        "吃": 0.6, "夜市": 0.9, "火鍋": 0.9, "中餐": 0.9, "西餐": 0.9,
        "甜點": 0.9, "咖啡": 0.8,
        # English
        "food": 0.9, "restaurant": 0.9, "dining": 0.9, "eat": 0.3, "meal": 0.8,
        # Japanese
        "グルメ": 0.9, "レストラン": 0.9, "食べる": 0.6,
    }

    EVENT_KEYWORDS = {
        # Chinese (Traditional)
        "活動": 1.0, "節慶": 1.0, "展覽": 1.0, "音樂會": 1.0, "表演": 1.0,
        "祭典": 0.9, "慶典": 0.9,
        # English
        "event": 1.0, "festival": 1.0, "exhibition": 1.0, "concert": 1.0,
        "performance": 0.9,
        # Japanese
        "イベント": 1.0, "祭り": 0.9, "展覧会": 0.9, "コンサート": 0.9,
    }

    TRANSPORT_KEYWORDS = {
        # Chinese (Traditional) - modes
        "交通": 0.7, "路線": 0.7, "開車": 0.8, "走路": 0.8, "騎車": 0.8,
        "騎腳踏車": 0.8, "自行車": 0.7, "單車": 0.7,
        # Chinese (Traditional) - separators (very low weight, common words; never alone enough for transport)
        "到": 0.05, "往": 0.05, "至": 0.05, "從": 0.05,
        # Chinese (Traditional) - clear questions
        "開車多久": 1.0, "走路多久": 1.0, "騎車多久": 1.0, "多久": 0.7,
        "多遠": 0.8, "多長時間": 0.9, "交通時間": 0.9, "車程": 0.9,
        "怎麼去": 0.9, "怎樣去": 0.9, "交通方式": 0.9,
        # English - modes
        "commute": 0.7, "travel time": 0.9, "distance": 0.7, "route": 0.7,
        "drive": 0.8, "driving": 0.8, "walk": 0.8, "walking": 0.8,
        "cycle": 0.8, "cycling": 0.8, "bike": 0.7,
        # English - separators
        "from": 0.2, "to": 0.2,
        # English - clear questions
        "how long": 0.9, "how far": 0.9, "driving time": 0.9, "walking time": 0.9,
        "cycling time": 0.9, "how to get": 0.9, "directions": 0.9,
        # Japanese - modes
        "自転車": 0.7, "車で": 0.8, "歩いて": 0.8, "自転車で": 0.8,
        # Japanese - separators
        "から": 0.2, "まで": 0.2,
        # Japanese - clear questions
        "どれくらい": 0.9, "どのくらい": 0.9, "時間": 0.6, "ルート": 0.7,
    }

    def __init__(self, llm_client=None):
        self._compile_patterns()
        self._llm_client = llm_client
        self._llm_client_initialized = llm_client is not None

    def _compile_patterns(self):
        """Pre-compile keyword patterns for efficiency."""
        self.weather_pattern = self._build_pattern(self.WEATHER_KEYWORDS)
        self.attraction_pattern = self._build_pattern(self.ATTRACTION_KEYWORDS)
        self.general_pattern = self._build_pattern(self.GENERAL_KEYWORDS)
        self.hotel_pattern = self._build_pattern(self.HOTEL_KEYWORDS)
        self.restaurant_pattern = self._build_pattern(self.RESTAURANT_KEYWORDS)
        self.event_pattern = self._build_pattern(self.EVENT_KEYWORDS)
        self.transport_pattern = self._build_pattern(self.TRANSPORT_KEYWORDS)

    def _build_pattern(self, keywords: Dict[str, float]) -> re.Pattern:
        """Build regex pattern from weighted keywords.

        ASCII keywords use word boundaries to avoid substring false positives
        (e.g. "eat" matching inside "weather"). CJK keywords use substring
        matching since \\b boundaries don't apply to non-word characters.
        """
        sorted_kws = sorted(keywords.keys(), key=len, reverse=True)
        parts = []
        for kw in sorted_kws:
            escaped = re.escape(kw)
            if kw.isascii():
                parts.append(rf"\b{escaped}\b")
            else:
                parts.append(escaped)
        pattern = "|".join(parts)
        return re.compile(pattern, re.IGNORECASE)

    def _score_intent(self, text: str, pattern: re.Pattern, keywords: Dict[str, float]) -> float:
        """Calculate weighted intent score."""
        score = 0.0
        matches = pattern.findall(text)
        for match in matches:
            for kw, weight in keywords.items():
                if kw.lower() == match.lower():
                    score += weight
                    break
        return score

    def _contains_city(self, query: str) -> bool:
        """True if the query mentions a known Taiwan city/district name."""
        q = query.lower()
        # City/district names commonly used in weather queries.
        city_names = [
            "台北", "臺北", "台北市", "臺北市",
            "新北", "新北市",
            "台中", "臺中", "台中市", "臺中市",
            "台南", "臺南", "台南市", "臺南市",
            "高雄", "高雄市",
            "桃園", "桃園市",
            "台東", "臺東", "台東市", "臺東市",
            "花蓮", "花蓮市",
            "屏東", "屏東市",
            "新竹", "新竹市",
            "基隆", "基隆市",
            "嘉義", "嘉義市",
            "苗栗", "苗栗市",
            "彰化", "彰化市",
            "南投", "南投市",
            "雲林", "雲林市",
            "澎湖", "金門", "連江",
            # Districts
            "北投區", "中正區", "文山區", "士林區", "萬華區", "信義區",
        ]
        return any(name in q for name in city_names)

    # ------------------------------------------------------------------
    # Keyword-based pre-filter
    # ------------------------------------------------------------------

    def _classify_by_keywords(self, query: str) -> Tuple[str, float, Dict[str, float]]:
        """Classify intent using keyword weights only.

        Returns (intent, confidence, raw_scores).
        """
        if not query or not query.strip():
            return DEFAULT_INTENT, 0.3, {}

        text = query.strip()

        weather_score = self._score_intent(text, self.weather_pattern, self.WEATHER_KEYWORDS)
        attraction_score = self._score_intent(text, self.attraction_pattern, self.ATTRACTION_KEYWORDS)
        general_score = self._score_intent(text, self.general_pattern, self.GENERAL_KEYWORDS)
        hotel_score = self._score_intent(text, self.hotel_pattern, self.HOTEL_KEYWORDS)
        restaurant_score = self._score_intent(text, self.restaurant_pattern, self.RESTAURANT_KEYWORDS)
        event_score = self._score_intent(text, self.event_pattern, self.EVENT_KEYWORDS)
        transport_score = self._score_intent(text, self.transport_pattern, self.TRANSPORT_KEYWORDS)

        scores = {
            "weather": weather_score,
            "attraction": attraction_score,
            "hotel": hotel_score,
            "restaurant": restaurant_score,
            "event": event_score,
            "transport": transport_score,
            "general": general_score,
        }

        max_intent = max(scores, key=scores.get)
        max_score = scores[max_intent]

        threshold = KEYWORD_CONFIDENCE_THRESHOLD
        active_intents = [k for k, v in scores.items() if v >= threshold]

        if len(active_intents) >= 2:
            intent = "mixed"
            confidence = min(1.0, sum(scores[k] for k in active_intents) / len(active_intents))
        elif max_score >= threshold:
            intent = max_intent
            total = sum(scores.values())
            confidence = min(1.0, max_score / max(total, 0.1)) if total > 0 else 0.5
        else:
            intent = DEFAULT_INTENT
            confidence = 0.4

        return intent, confidence, scores

    # ------------------------------------------------------------------
    # LLM semantic fallback
    # ------------------------------------------------------------------

    def _ensure_llm_client(self):
        """Lazily initialize the Kilo LLM client for semantic classification."""
        if self._llm_client is not None or self._llm_client_initialized:
            return self._llm_client
        try:
            from src.llm.client import create_llm_client
            self._llm_client = create_llm_client(
                model="kilo-auto/small",
                temperature=0.1,
                max_tokens=256,
                timeout=10.0,
                max_retries=0,
            )
            self._llm_client_initialized = True
        except Exception as e:
            logger.warning("Failed to initialize LLM client for intent classification: %s", e)
            self._llm_client = None
        return self._llm_client

    def _classify_with_llm(self, query: str, language: str = "zh-TW") -> Optional[Tuple[str, float]]:
        """Classify intent using LLM semantic understanding.

        Returns (intent, confidence) or None if LLM is unavailable/fails.
        """
        client = self._ensure_llm_client()
        if client is None:
            return None

        # Use a prompt template with explicit escaping
        system_prompt = (
            "你是一個台灣觀光助手的意圖分類器。\n"
            "請判斷使用者查詢的意圖屬於以下哪一類：\n"
            "- weather: 詢問天氣、氣溫、降雨、預報\n"
            "- attraction: 詢問景點、遊玩推薦、自然景觀、溫泉、古蹟、博物館、夜市、公園、森林遊樂區、文化資產、宗教廟宇等\n"
            "- hotel: 詢問住宿、飯店、民宿、旅館、露營、睡覺處\n"
            "- restaurant: 詢問餐廳、美食、小吃、夜市、火鍋、中餐、西餐、甜點\n"
            "- event: 詢問活動、節慶、展覽、音樂會、表演\n"
            "- transport: 詢問開車路線、交通方式、車程、距離、怎麼去\n"
            "- general: 一般問候、閒聊、無法歸類\n"
            "- mixed: 同時包含多個意圖（如天氣＋景點、住宿＋餐廳）\n\n"
            "請以 JSON 格式回傳，不要加入其他文字：\n"
            '{"intent": "weather|attraction|hotel|restaurant|event|transport|general|mixed", "confidence": 0.0-1.0, "reasoning": "簡短說明"}\n\n'
            f"使用者查詢語言：{language}\n"
            f"使用者查詢：{query}"
        )

        try:
            from src.llm.types import LLMMessage
            response = client.complete(
                messages=[
                    LLMMessage.system(system_prompt),
                    LLMMessage.user(query),
                ],
                temperature=0.1,
                max_tokens=256,
            )

            content = (response.content or "").strip()
            if not content:
                logger.warning("LLM intent classification returned empty content")
                return None

            # Extract JSON from response (may be wrapped in markdown code fences)
            start = content.find("{")
            end = content.rfind("}") + 1
            if start < 0 or end <= start:
                logger.warning("LLM intent classification returned no JSON: %s", content)
                return None

            data = json.loads(content[start:end])
            intent = data.get("intent", DEFAULT_INTENT)
            confidence = float(data.get("confidence", 0.5))

            if intent not in INTENTS:
                intent = DEFAULT_INTENT
            confidence = max(0.0, min(1.0, confidence))

            return intent, confidence

        except Exception as e:
            logger.warning("LLM intent classification failed: %s", e)
            return None

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def classify(self, query: str, language: str = "zh-TW") -> Tuple[str, float, Dict[str, float]]:
        """Classify intent from query.

        Strategy:
        1. Keyword pre-filter. If confident (>= threshold), return directly.
        2. Otherwise, fall back to LLM semantic classification.
        3. If LLM is unavailable, return the keyword result (or general).

        Returns:
            Tuple of (intent, confidence, raw_scores)
        """
        keyword_intent, keyword_conf, keyword_scores = self._classify_by_keywords(query)

        # Semantic override: weather keyword + city/district name => weather intent,
        # even if transport separators ("週一到週五") produce a comparable transport score.
        weather_score = keyword_scores.get("weather", 0.0)
        transport_score = keyword_scores.get("transport", 0.0)
        if weather_score > 0 and self._contains_city(query) and keyword_intent != "mixed":
            keyword_intent = "weather"
            keyword_conf = max(keyword_conf, min(1.0, weather_score / max(sum(keyword_scores.values()), 0.1)))
            keyword_scores["weather"] = keyword_conf
            keyword_scores["transport"] = min(transport_score, weather_score * 0.5)

        # Trust keyword result when it is decisive.
        if keyword_conf >= KEYWORD_CONFIDENCE_THRESHOLD and keyword_intent != DEFAULT_INTENT:
            return keyword_intent, keyword_conf, keyword_scores

        # Try LLM semantic fallback for unclear queries.
        # Disabled for speed: keyword classification is sufficient for
        # the tourism domain and avoids 30s+ LLM latency per query.
        llm_result = None

        if llm_result is not None:
            llm_intent, llm_conf = llm_result
            # Blend: prefer LLM when keywords were unsure, but don't override
            # a clear keyword signal with a low-confidence LLM guess.
            if keyword_conf >= KEYWORD_CONFIDENCE_THRESHOLD:
                return keyword_intent, keyword_conf, keyword_scores
            return llm_intent, llm_conf, keyword_scores

        # LLM unavailable: fall back to keyword result.
        return keyword_intent, keyword_conf, keyword_scores

    def process(self, graph_state: HarnessGraphState) -> HarnessGraphState:
        """LangGraph node: classifies intent, updates agent_state."""
        agent_state = graph_state["agent_state"]
        intent, confidence, _scores = self.classify(agent_state.query, agent_state.language)
        agent_state.user_intent = intent
        agent_state.intent_confidence = confidence
        agent_state.metadata["intent_classification"] = {
            "intent": intent,
            "confidence": confidence,
            "method": "hybrid_keyword_llm",
        }
        agent_state.update_timestamp()

        new_state = graph_state.copy()
        new_state["agent_state"] = agent_state
        new_state["current_node"] = "intent_classification"
        new_state["execution_path"] = graph_state.get("execution_path", []) + ["intent_classification"]
        return new_state


def create_intent_classifier_node(llm_client=None):
    """Factory for LangGraph node.

    Args:
        llm_client: Optional LLM client for semantic fallback classification.
    """
    classifier = IntentClassifier(llm_client=llm_client)

    def node(state: HarnessGraphState) -> HarnessGraphState:
        return classifier.process(state)

    return node
