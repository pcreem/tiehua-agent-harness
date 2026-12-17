"""Intent Router - Classifies user intent and extracts entities.

Replaces scattered keyword checks across AgentCore with a single,
testable routing layer. Combines the existing keyword-based
IntentClassifier with LLM-based geo extraction for structured output.
"""

import logging
from dataclasses import dataclass, field
from typing import List, Optional, Dict, Any, Tuple

from src.geo import resolver
from src.geo.geo_extractor import geo_extractor, GeoEntity
from src.state import AgentState

logger = logging.getLogger(__name__)


# 關鍵字到 27 官方類別代碼的映射（依交通部觀光署 AttractionClassEnum）
CATEGORY_KEYWORDS = {
    "文化類": [1],
    "生態類": [2],
    "文化資產類": [3],
    "宗教廟宇類": [4],
    "藝術類": [5],
    "商圈商店類": [6],
    "國家公園類": [7],
    "國家風景區類": [8],
    "休閒農業類": [9],
    "溫泉類": [10],
    "自然風景類": [11],
    "遊憩類": [12],
    "體育健身類": [13],
    "觀光工廠類": [14],
    "都會公園類": [15],
    "森林遊樂區類": [16],
    "平地森林園區類": [17],
    "國家自然公園類": [18],
    "公園綠地類": [19],
    "觀光遊樂業類": [20],
    "原住民文化類": [21],
    "客家文化類": [22],
    "交通場站類": [23],
    "水域環境類": [24],
    "藝文場館類": [25],
    "生態場館類": [26],
    "娛樂場館類": [27],
    "其他": [254],
}


class IntentType:
    WEATHER = "weather"
    ATTRACTION = "attraction"
    HOTEL = "hotel"
    RESTAURANT = "restaurant"
    TRANSPORT = "transport"
    UNKNOWN = "unknown"
    GENERAL = "general"
    MIXED = "mixed"


# Map from IntentClassifier output to our fine-grained intent types.
_INTENT_MAP = {
    "weather": IntentType.WEATHER,
    "attraction": IntentType.ATTRACTION,
    "hotel": IntentType.HOTEL,
    "restaurant": IntentType.RESTAURANT,
    "transport": IntentType.TRANSPORT,
    "general": IntentType.GENERAL,
    "mixed": IntentType.MIXED,
}


@dataclass
class RouteDecision:
    """Result of intent classification and routing."""
    intents: List[str] = field(default_factory=list)
    primary_intent: str = IntentType.UNKNOWN
    city: Optional[str] = None
    district: Optional[str] = None
    landmark: Optional[str] = None
    category: Optional[str] = None
    attraction_classes: Optional[List[int]] = None
    confidence: float = 0.0
    method: str = "none"
    metadata: Dict[str, Any] = field(default_factory=dict)
    out_of_service_city: Optional[str] = None


class IntentRouter:
    """Routes a user query to one or more intent types.

    Strategy:
    1. Keyword pre-filter via IntentClassifier (fast, zero LLM cost).
    2. LLM-based geo entity extraction for city/district/landmark.
    3. Falls back gracefully when LLM is unavailable.
    """

    def __init__(self, llm_client=None):
        # Use keyword-only intent classification to avoid consuming
        # the LLM client's responses that the tool-calling loop needs.
        from src.harness.intent_classifier import IntentClassifier
        self._classifier = IntentClassifier(llm_client=None)

    def route(self, query: str, language: str = "zh-TW",
              state: Optional[AgentState] = None) -> RouteDecision:
        """Classify intent and extract entities from a query.

        Returns a RouteDecision with intents, entities, and confidence.
        """
        decision = RouteDecision()

        if not query or not query.strip():
            decision.primary_intent = IntentType.UNKNOWN
            decision.confidence = 0.0
            return decision

        # Step 1: Keyword-based intent classification.
        intent, confidence, scores = self._classifier.classify(query, language)
        decision.primary_intent = _INTENT_MAP.get(intent, IntentType.UNKNOWN)
        from src.harness.intent_classifier import KEYWORD_CONFIDENCE_THRESHOLD as _THRESHOLD
        threshold = _THRESHOLD
        if intent == "mixed":
            # Mixed intent: include every keyword-detected intent above threshold,
            # instead of hardcoding weather+attraction.
            active = [k for k, v in scores.items() if v >= threshold and k != "general"]
            mapped = [_INTENT_MAP[k] for k in active if k in _INTENT_MAP]
            if mapped:
                decision.intents = mapped
                decision.primary_intent = mapped[0]
            else:
                decision.intents = [IntentType.WEATHER, IntentType.ATTRACTION]
                decision.primary_intent = IntentType.ATTRACTION
        else:
            decision.intents = [decision.primary_intent] if decision.primary_intent != IntentType.UNKNOWN else []
        decision.confidence = confidence
        decision.method = "keyword"

        # Step 2: LLM-based geo extraction for entities.
        geo: Optional[GeoEntity] = None
        try:
            geo = geo_extractor.extract(query)
        except Exception as e:
            logger.warning("Geo extraction failed: %s", e)

        if geo:
            if geo.city:
                decision.city = resolver.CITY_NORMALIZATION.get(geo.city, geo.city)
            if geo.district:
                decision.district = geo.district
            if geo.landmark:
                decision.landmark = geo.landmark
            if geo.confidence > decision.confidence:
                decision.confidence = geo.confidence
                decision.method = "keyword+geo"

        # Fall back to dictionary resolver when LLM geo extraction unavailable.
        if not decision.city:
            try:
                ctx = resolver.resolve(query)
                if ctx and ctx.city:
                    decision.city = ctx.city
                if not decision.district and ctx and ctx.district:
                    decision.district = ctx.district
                if decision.city and decision.method == "none":
                    decision.method = "keyword+resolver"
            except Exception as e:
                logger.warning("Resolver fallback failed: %s", e)

        # Step 3: Fall back to conversation memory for city if none found.
        if not decision.city and state is not None:
            last_city = state.get_conversation_memory("last_city")
            if last_city:
                decision.city = last_city
                decision.metadata["city_source"] = "conversation_memory"

        # Step 3a: Fall back to conversation memory for district when the query
        # uses anaphoric references (e.g. "那附近", "那邊", "當地") and no district
        # is explicitly mentioned in the current turn.
        if not decision.district and state is not None:
            last_district = state.get_conversation_memory("last_district")
            if last_district:
                q = (state.query or "")
                anaphora = ["附近", "那邊", "當地", "這裡", "那裡", "這邊", "這附近", "那附近"]
                if any(k in q for k in anaphora):
                    decision.district = last_district
                    decision.metadata["district_source"] = "conversation_memory"

        # Step 3b: Restore previous intent from conversation memory when current
        # query has no clear intent (e.g., follow-up like "再找3個，不要重複").
        if decision.primary_intent in (IntentType.UNKNOWN, IntentType.GENERAL) and state is not None:
            last_intent = state.get_conversation_memory("last_intent")
            if last_intent and last_intent in (
                IntentType.WEATHER, IntentType.ATTRACTION, IntentType.HOTEL,
                IntentType.RESTAURANT, IntentType.TRANSPORT,
            ):
                decision.primary_intent = last_intent
                decision.intents = [last_intent]
                decision.confidence = max(decision.confidence, 0.6)
                decision.metadata["intent_source"] = "conversation_memory"

        # Step 4: Infer category and attraction_classes for attraction/hotel/food queries.
        # For mixed intents (e.g. weather + attraction), primary_intent may be weather,
        # so we check if ATTRACTION is in intents to still infer the attraction category.
        if IntentType.ATTRACTION in decision.intents:
            decision.category, decision.attraction_classes = self._infer_category(query, IntentType.ATTRACTION)
        else:
            decision.category, decision.attraction_classes = self._infer_category(query, decision.primary_intent)

        # Step 5: Refine intent based on detected category.
        # The keyword classifier lumps hotel/food/event into "attraction",
        # so we refine using the category inferred from the query.
        if decision.primary_intent == IntentType.ATTRACTION and decision.category:
            category_intent_map = {
                "accommodation": IntentType.HOTEL,
                "food": IntentType.RESTAURANT,
                "activity": IntentType.ATTRACTION,
            }
            if decision.category in category_intent_map:
                refined = category_intent_map[decision.category]
                decision.primary_intent = refined
                decision.intents = [refined]

        # Step 6: Detect transport intent separately (classifier doesn't cover it).
        if self._looks_like_transport(query):
            if IntentType.TRANSPORT not in decision.intents:
                decision.intents.append(IntentType.TRANSPORT)
            if IntentType.TRANSPORT not in [decision.primary_intent]:
                # If primary is unknown but transport detected, promote it.
                if decision.primary_intent == IntentType.UNKNOWN:
                    decision.primary_intent = IntentType.TRANSPORT

        # Final normalization: run city through resolver for consistent character forms.
        if decision.city:
            try:
                ctx = resolver.resolve(decision.city)
                if ctx and ctx.city:
                    decision.city = ctx.city
            except Exception:
                pass

        # 多語系地名正規化：將日文/英文地名統一為標準繁體中文，供工具層查詢
        CITY_ALIASES = {
            # 日文
            "北投区": "臺北市", "北投區": "臺北市", "ベイトウ区": "臺北市",
            "台北": "臺北市", "臺北": "臺北市",
            "高雄": "高雄市", "台中": "臺中市", "台南": "臺南市",
            "宜蘭": "宜蘭縣", "屏東": "屏東縣", "花蓮": "花蓮縣",
            # 英文
            "Taipei": "臺北市", "Kaohsiung": "高雄市", "Taichung": "臺中市",
            "Tainan": "臺南市", "Yilan": "宜蘭縣", "Pingtung": "屏東縣",
            "Hualien": "花蓮縣", "Beitou": "臺北市",
        }
        if decision.city:
            normalized = CITY_ALIASES.get(decision.city, decision.city)
            # 去掉「市/縣」後再映射，再補回標準全名
            short = normalized.replace("市", "").replace("縣", "")
            short_norm = CITY_ALIASES.get(short, short)
            city_map_full = {
                "台北": "臺北市", "新北": "新北市", "桃園": "桃園市", "台中": "臺中市",
                "台南": "臺南市", "高雄": "高雄市", "宜蘭": "宜蘭縣", "屏東": "屏東縣",
                "花蓮": "花蓮縣", "台東": "臺東縣", "基隆": "基隆市", "新竹": "新竹市",
                "苗栗": "苗栗縣", "彰化": "彰化縣", "南投": "南投縣", "雲林": "雲林縣",
                "嘉義": "嘉義市", "連江": "連江縣", "澎湖": "澎湖縣", "金門": "金門縣",
            }
            decision.city = city_map_full.get(short_norm, normalized)

        # 行政區正規化：當 resolver 把 district 解析錯誤（例如「北投101」→信義區），
        # 根據查詢中明確提到的行政區關鍵字修正 district
        DISTRICT_ALIASES = {
            # 台北市各區
            "北投": "北投區", "信義": "信義區", "中正": "中正區", "大同": "大同區",
            "中山": "中山區", "萬華": "萬華區", "文山": "文山區", "南港": "南港區",
            "內湖": "內湖區", "士林": "士林區", "大安": "大安區",
        }
        if decision.district:
            # 如果 district 已經正確，保持不變
            pass
        # 檢查查詢中是否有明確的行政區關鍵字，與 resolver 結果不同時以查詢中的為準
        q = (state.query or "") if state else query
        q_lower = q.lower()
        for district_kw, district_full in DISTRICT_ALIASES.items():
            if district_kw in q and decision.district != district_full:
                # 只有當查詢中明確提到該行政區，且 resolver 給出不同 district 時才覆寫
                decision.district = district_full
                break
        # 英文行政區名稱對應（例如 "Da'an District" → 大安區）
        EN_DISTRICT_MAP = {
            "da'an": "大安區", "daan": "大安區",
            "xinyi": "信義區", "xin yi": "信義區",
            "zhongshan": "中山區", "zhong shan": "中山區",
            "zhongzheng": "中正區", "zhong zheng": "中正區",
            "songshan": "松山區", "song shan": "松山區",
            "datong": "大同區", "da tong": "大同區",
            "wenshan": "文山區", "wen shan": "文山區",
            "neihu": "內湖區", "nei hu": "內湖區",
            "nangang": "南港區", "nan gang": "南港區",
            "beitou": "北投區", "bei tou": "北投區",
            "shilin": "士林區", "shi lin": "士林區",
            "wanhua": "萬華區", "wan hua": "萬華區",
        }
        if not decision.district:
            for en_kw, zh_full in EN_DISTRICT_MAP.items():
                if en_kw in q_lower:
                    decision.district = zh_full
                    break

        # 日文行政區名稱對應（日文用「区」代替繁體「區」）。
        # 僅保留對應到台北市行政區的條目，避免誤將宜蘭縣大同鄉等外縣市
        # 地名當作台北市。台北市是本服務唯一涵蓋縣市。
        JA_DISTRICT_MAP = {
            "大同区": "大同區",
            "北投区": "北投區",
            "内湖区": "內湖區",
            "信义区": "信義區",
            "中正区": "中正區",
            "中山区": "中山區",
            "松山区": "松山區",
            "文山区": "文山區",
            "南港区": "南港區",
            "士林区": "士林區",
            "大安区": "大安區",
            "万华区": "萬華區",
        }
        taipei_districts = set(resolver.CITY_DISTRICTS.get("台北", []))
        matched_taipei_district = None
        for jp_kw, zh_full in JA_DISTRICT_MAP.items():
            if jp_kw in q and zh_full in taipei_districts:
                matched_taipei_district = zh_full
                break
        if matched_taipei_district:
            decision.district = matched_taipei_district
            decision.city = "臺北市"

        # Infer city from district when city is not yet determined.
        # E.g. district="大同區" -> city="臺北市" (only Taipei is in service scope).
        if not decision.city and decision.district:
            for city_short, districts in resolver.CITY_DISTRICTS.items():
                if decision.district in districts:
                    decision.city = resolver.CITY_NORMALIZATION.get(city_short, city_short)
                    break

        # Persist resolved intent and city/district for multi-turn context restoration.
        if state is not None:
            if decision.primary_intent not in (
                IntentType.UNKNOWN, IntentType.GENERAL,
            ):
                state.update_conversation_memory("last_intent", decision.primary_intent)
            if decision.city:
                state.update_conversation_memory("last_city", decision.city)
            if decision.district:
                state.update_conversation_memory("last_district", decision.district)

        # ---- 跨縣市黑名單掃描：偵測查詢中是否提及非台北市縣市地名 ----
        # 即使 city 被解析為 臺北市，只要句中出現外縣市地名，就標記為
        # out_of_service_entities，讓 AgentCore 在回答台北部分的同時，
        # 明確拒絕外縣市查詢（而非整句 blocked）。
        OUT_OF_SERVICE_CITY_KEYWORDS = [
            "新北", "淡水", "板橋", "九份", "桃園", "台中", "台南", "高雄",
            "基隆", "新竹", "苗栗", "彰化", "南投", "雲林", "嘉義", "屏東",
            "宜蘭", "花蓮", "台東", "澎湖", "金門", "連江",
            "新北市", "桃園市", "台中市", "台南市", "高雄市", "基隆市",
            "新竹市", "苗栗縣", "彰化縣", "南投縣", "雲林縣", "嘉義市", "嘉義縣",
            "屏東縣", "宜蘭縣", "花蓮縣", "台東縣", "澎湖縣", "金門縣", "連江縣",
        ]
        out_of_service_entities = []
        q_router = (state.query or "") if state else query
        for kw in OUT_OF_SERVICE_CITY_KEYWORDS:
            if kw in q_router and kw not in out_of_service_entities:
                out_of_service_entities.append(kw)
        if out_of_service_entities:
            decision.metadata["out_of_service_entities"] = out_of_service_entities

        # ---- 服務範圍邊界：僅限台北市示範縣市 ----
        # 非台北市查詢直接標記為 out_of_service，交由 AgentCore 回覆禮貌拒絕，
        # 避免亂抓其他縣市資料充數。
        SERVICE_CITY = "臺北市"
        if decision.city and decision.city != SERVICE_CITY:
            decision.out_of_service_city = decision.city
            decision.intents = []
            decision.primary_intent = IntentType.UNKNOWN
            decision.confidence = 0.0
            decision.metadata["service_out_of_scope"] = True

        # ---- 服務項目邊界：僅限天氣與景點查詢 ----
        # 僅允許 weather 與 attraction 意圖，其他（hotel/restaurant/transport/knowledge）
        # 若查詢中包含任何不支援的意圖，即使同時也有 weather/attraction 關鍵字，
        # 也必須直接攔截為 out_of_scope，避免誤進 Agent Core 撈取無關景點充數。
        ALLOWED_INTENTS = {IntentType.WEATHER, IntentType.ATTRACTION}
        NON_ALLOWED_INTENTS = {
            IntentType.HOTEL, IntentType.RESTAURANT, IntentType.TRANSPORT,
        }
        filtered_intents = [i for i in decision.intents if i in ALLOWED_INTENTS]
        has_non_allowed = any(i in NON_ALLOWED_INTENTS for i in decision.intents)

        if has_non_allowed:
            # 只要出現飯店/餐廳/交通/活動等不支援意圖，直接攔截，
            # 不管是否同時也有景點/天氣關鍵字。
            decision.metadata["service_intent_out_of_scope"] = True
            decision.metadata["out_of_service_intents"] = [
                i for i in decision.intents if i in NON_ALLOWED_INTENTS
            ]
            decision.intents = []
            decision.primary_intent = IntentType.UNKNOWN
            decision.confidence = 0.0
        elif not filtered_intents and decision.intents:
            # 全部意圖皆不支援（且無非允許意圖，理論上不會走到這裡，但保留防禦）
            decision.metadata["service_intent_out_of_scope"] = True
            decision.metadata["out_of_service_intents"] = list(decision.intents)
            decision.intents = []
            decision.primary_intent = IntentType.UNKNOWN
            decision.confidence = 0.0
        elif filtered_intents != decision.intents:
            # 部分意圖不支援（但僅是 non-allowed 已在上面攔截，這裡應該不會執行）
            decision.metadata["out_of_service_intents_filtered"] = [
                i for i in decision.intents if i not in ALLOWED_INTENTS
            ]
        decision.intents = filtered_intents
        if decision.intents:
            decision.primary_intent = decision.intents[0]
        else:
            decision.primary_intent = IntentType.UNKNOWN
            decision.confidence = 0.0

        # ---- 天氣預報日期範圍邊界：僅限未來 7 天 ----
        # 若查詢明確提及超過 7 天的日期（下個月、下週、明年、聖誕節等），
        # 標記為 weather_date_out_of_range，讓 AgentCore 回覆禮貌拒絕。
        if IntentType.WEATHER in decision.intents:
            q = (state.query or "") if state else query
            out_of_range_keywords = [
                "下個月", "下週", "下禮拜", "明年", "去年",
                "聖誕節", "元旦", "農曆新年", "春節",
            ]
            for kw in out_of_range_keywords:
                if kw in q:
                    decision.metadata["weather_date_out_of_range"] = True
                    decision.metadata["service_intent_out_of_scope"] = True
                    decision.metadata["out_of_service_reason"] = f"weather_forecast_limit_exceeded: {kw}"
                    decision.intents = []
                    decision.primary_intent = IntentType.UNKNOWN
                    decision.confidence = 0.0
                    break

        return decision

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    def _looks_like_transport(self, query: str) -> bool:
        q = query.lower()
        mode_kws = ["開車", "走路", "騎車", "騎腳踏車", "自行車", "單車", "驅車", "搭車",
                    "drive", "driving", "walk", "walking", "cycle", "cycling", "bike",
                    "車で", "歩いて", "自転車で"]
        sep_kws = ["到", "往", "→", "➔", "至", "抵達", "到達", "從", "go", "from", "to",
                   "から", "まで", "經由", "via"]
        clear_q = ["開車多久", "走路多久", "騎車多久", "多遠", "多長時間", "交通時間", "車程",
                   "怎麼去", "怎樣去", "交通方式",
                   "how long", "how far", "driving time", "walking time", "cycling time",
                   "route", "how to get", "directions",
                   "どれくらい", "どのくらい", "時間", "車で", "歩いて", "ルート"]
        has_mode = any(k in q for k in mode_kws)
        has_sep = any(s in query for s in sep_kws)
        if has_mode and has_sep:
            return True
        if any(k in q for k in clear_q):
            return True
        return False

    def _infer_category(self, query: str, primary_intent: str) -> Tuple[Optional[str], Optional[List[int]]]:
        if primary_intent not in (IntentType.ATTRACTION, IntentType.HOTEL,
                                  IntentType.RESTAURANT):
            return None, None
        q = query.lower()

        # 住宿/飯店 -> 不在 27 類別中，由 Hotel 獨立資料集處理
        accommodation_kws = ["住宿", "飯店", "民宿", "旅館", "露營", "睡覺", "住一晚",
                             "過夜", "歇宿", "睡哪", "住哪", "住的地方", "可以睡", "好睡",
                             "安頓", "落腳", "棲身",
                             "accommodation", "hotel", "hostel", "sleep", "stay",
                             "overnight", "lodging", "where to stay", "place to sleep",
                             "宿泊", "ホテル", "宿", "宿泊施設"]
        # 餐飲 -> 不在 27 類別中，由 Restaurant 獨立資料集處理
        food_kws = ["美食", "餐廳", "小吃", "宵夜", "好吃", "吃", "夜市",
                    "火鍋", "中餐", "西餐", "甜點", "咖啡",
                    "food", "restaurant", "dining", "meal",
                    "グルメ", "レストラン", "食べる"]
        # 活動/體驗類關鍵字
        activity_kws = ["活動", "activity", "アクティビティ", "体驗", "體驗", "參加"]
        # 自然/戶外類關鍵字
        nature_kws = ["自然", "森林", "nature", "自然景觀", "自然風光", "綠意", "景觀",
                      "森林浴", "公園", "綠地",
                      "賞鯨", "賞鳥", "鯨", "鳥", "日落", "看日落", "賞日", "海景", "看海",
                      "海", "山", "森林", "瀑布", "湖", "河", "溪", "步道", "登山", "踏青",
                      "sunset", "sea view", "ocean view", "whale", "bird",
                      "natural scenery", "natural landscape", "greenery", "outdoor", "park",
                      "scenic", "scenery", "landscape",
                      "日の出", "日の入り", "海景", "絶景"]
        # 休閒/療癒類關鍵字
        relax_kws = ["躺平", "放鬆", "休息", "發呆", "吹冷氣", "避暑",
                     "spa", "SPA", "按摩", "足療", "汗蒸",
                     "咖啡廳", "書店", "圖書館", "商場", "百貨",
                     "悠閒", "慢活", "偷得浮生半日閒", "療癒", "解壓",
                     "偷懶", "待著", "呆著", "發呆", "不想動", "不想出門"]
        hot_spring_kws = ["溫泉", "泡湯", "hot spring", "温泉"]

        # 直接映射到 27 類別
        if any(k in q for k in hot_spring_kws):
            return "溫泉類", CATEGORY_KEYWORDS["溫泉類"]
        if any(k in q for k in ["古蹟", "歷史建築", "文資", "國定古蹟", "百年歷史", "古老建築", "保存完好", "史跡"]):
            return "文化資產類", CATEGORY_KEYWORDS["文化資產類"]
        if any(k in q for k in ["廟", "寺", "宮", "祠", "教堂", "宗教", "信仰", "參拜", "祈福"]):
            return "宗教廟宇類", CATEGORY_KEYWORDS["宗教廟宇類"]
        if any(k in q for k in ["博物館", "美術館", "科學館", "紀念館", "文化中心", "圖書館", "展演館", "展覽", "室內", "冷氣"]):
            return "藝文場館類", CATEGORY_KEYWORDS["藝文場館類"]
        if any(k in q for k in ["夜市", "商圈", "購物", "老街", "商店街", "逛街", "伴手禮"]):
            return "商圈商店類", CATEGORY_KEYWORDS["商圈商店類"]
        if any(k in q for k in ["國家公園", "陽明山", "墾丁", "太魯閣", "雪霸"]):
            return "國家公園類", CATEGORY_KEYWORDS["國家公園類"]
        if any(k in q for k in ["國家風景區", "風景區", "遊憩區", "觀景台", "絕景"]):
            return "國家風景區類", CATEGORY_KEYWORDS["國家風景區類"]
        if any(k in q for k in ["休閒農場", "農場", "採果", "農業體驗", "田園", "牧場", "騎馬"]):
            return "休閒農業類", CATEGORY_KEYWORDS["休閒農業類"]
        if any(k in q for k in ["自然風景", "賞景", "觀景台", "山景", "海景", "日出", "日落", "雲海"]):
            return "自然風景類", CATEGORY_KEYWORDS["自然風景類"]
        if any(k in q for k in ["河濱公園", "親水公園", "碼頭", "騎腳踏車", "散步", "野餐", "露營", "戶外活動", "遊憩"]):
            return "遊憩類", CATEGORY_KEYWORDS["遊憩類"]
        if any(k in q for k in ["體育", "運動", "健身", "游泳池", "棒球場", "運動中心", "體育館", "爬山", "步道"]):
            return "體育健身類", CATEGORY_KEYWORDS["體育健身類"]
        if any(k in q for k in ["觀光工廠", "工廠參觀", "產業觀光", "製程體驗", "手作", "DIY", "品牌故事"]):
            return "觀光工廠類", CATEGORY_KEYWORDS["觀光工廠類"]
        if any(k in q for k in ["都會公園", "市民廣場", "都市公園", "城市綠地"]):
            return "都會公園類", CATEGORY_KEYWORDS["都會公園類"]
        if any(k in q for k in ["森林遊樂區", "林場", "森林鐵路", "蹦蹦車", "賞鳥", "賞蝶", "自然導覽", "親子踏青", "登山", "健行"]):
            return "森林遊樂區類", CATEGORY_KEYWORDS["森林遊樂區類"]
        if any(k in q for k in ["平地森林", "森林公園", "樹林", "自然教育", "觀察"]):
            return "平地森林園區類", CATEGORY_KEYWORDS["平地森林園區類"]
        if any(k in q for k in ["自然公園", "保育", "自然景觀", "生態系統", "生態"]):
            return "生態類", CATEGORY_KEYWORDS["生態類"]
        if any(k in q for k in ["公園", "綠地", "廣場", "植物園", "花園", "親子", "散步", "野餐"]):
            return "公園綠地類", CATEGORY_KEYWORDS["公園綠地類"]
        if any(k in q for k in ["遊樂園", "主題樂園", "水上樂園", "摩天輪", "過山車", "親子", "娛樂"]):
            return "觀光遊樂業類", CATEGORY_KEYWORDS["觀光遊樂業類"]
        if any(k in q for k in ["原住民", "部落", "泰雅", "阿美", "排灣", "原民", "文化", "體驗", "歌舞", "織布"]):
            return "原住民文化類", CATEGORY_KEYWORDS["原住民文化類"]
        if any(k in q for k in ["客家", "客庄", "客家文化", "桐花", "擂茶", "客家菜", "古厝", "宗祠"]):
            return "客家文化類", CATEGORY_KEYWORDS["客家文化類"]
        if any(k in q for k in ["車站", "轉運站", "碼頭", "機場", "高鐵站", "交通樞紐", "候車"]):
            return "交通場站類", CATEGORY_KEYWORDS["交通場站類"]
        if any(k in q for k in ["海灘", "沙灘", "濕地", "湖泊", "水庫", "河口", "海岸", "親水", "觀鯨", "賞鳥"]):
            return "水域環境類", CATEGORY_KEYWORDS["水域環境類"]
        if any(k in q for k in ["藝術", "美術", "雕塑", "當代藝術", "藝術展覽", "創作", "工藝"]):
            return "藝術類", CATEGORY_KEYWORDS["藝術類"]
        if any(k in q for k in ["水族館", "動物園", "鳥園", "蝴蝶園", "昆蟲館", "親子", "教育", "室內", "觀賞"]):
            return "生態場館類", CATEGORY_KEYWORDS["生態場館類"]
        if any(k in q for k in ["電影院", "KTV", "電玩", "娛樂城", "表演場館", "秀場", "夜生活", "娛樂"]):
            return "娛樂場館類", CATEGORY_KEYWORDS["娛樂場館類"]
        if any(k in q for k in activity_kws):
            return "活動類", CATEGORY_KEYWORDS.get("活動類", [20])  # fallback
        if any(k in q for k in nature_kws):
            return "自然風景類", CATEGORY_KEYWORDS["自然風景類"]
        if any(k in q for k in relax_kws):
            return "公園綠地類", CATEGORY_KEYWORDS["公園綠地類"]
        if any(k in q for k in ["景點", "推薦", "去哪", "玩", "親子", "古蹟", "歷史",
                                "走走", "散步", "逛逛",
                                "歷史", "伝統", "文化", "古い建物", "古い", "神社",
                                "寺", "城", "史跡",
                                "attraction", "recommend", "visit", "walk", "stroll",
                                "sightseeing", "tourist", "place to go"]):
            return None, None
        if any(k in q for k in accommodation_kws):
            return "住宿類", []  # 不在 27 類別，由 Hotel 處理
        if any(k in q for k in food_kws):
            return "餐飲類", []  # 不在 27 類別，由 Restaurant 處理
        return None, None

    def _extract_transport_origin_destination(self, query: str) -> Optional[tuple]:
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

    def _infer_transport_mode(self, query: str) -> str:
        q = query.lower()
        if any(k in q for k in ["走路", "walking", "步行", "徒步"]):
            return "walking"
        if any(k in q for k in ["騎車", "騎腳踏車", "自行車", "單車", "cycling", "bike"]):
            return "cycling"
        return "driving"
