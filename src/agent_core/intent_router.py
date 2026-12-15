"""Intent Router - Classifies user intent and extracts entities.

Replaces scattered keyword checks across AgentCore with a single,
testable routing layer. Combines the existing keyword-based
IntentClassifier with LLM-based geo extraction for structured output.
"""

import logging
from dataclasses import dataclass, field
from typing import List, Optional, Dict, Any

from src.geo import resolver
from src.geo.geo_extractor import geo_extractor, GeoEntity
from src.state import AgentState

logger = logging.getLogger(__name__)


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

        # Step 4: Infer category for attraction/hotel/food queries.
        decision.category = self._infer_category(query, decision.primary_intent)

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
        q = state.query or "" if state else ""
        for district_kw, district_full in DISTRICT_ALIASES.items():
            if district_kw in q and decision.district != district_full:
                # 只有當查詢中明確提到該行政區，且 resolver 給出不同 district 時才覆寫
                decision.district = district_full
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
        # 若全部意圖皆非允許，則標記為 out_of_service_intent，交由 AgentCore 回覆禮貌拒絕。
        # 若仍有允許意圖保留，則僅忽略不支援的意圖，繼續執行合法的 weather/attraction。
        ALLOWED_INTENTS = {IntentType.WEATHER, IntentType.ATTRACTION}
        filtered_intents = [i for i in decision.intents if i in ALLOWED_INTENTS]
        if not filtered_intents and decision.intents:
            # 全部意圖皆不支援，攔截查詢
            decision.metadata["service_intent_out_of_scope"] = True
            decision.metadata["out_of_service_intents"] = list(decision.intents)
            decision.intents = []
            decision.primary_intent = IntentType.UNKNOWN
            decision.confidence = 0.0
        elif filtered_intents != decision.intents:
            # 部分意圖不支援，僅記錄並忽略，不攔截合法的 weather/attraction
            decision.metadata["out_of_service_intents_filtered"] = [
                i for i in decision.intents if i not in ALLOWED_INTENTS
            ]
        decision.intents = filtered_intents
        if decision.intents:
            decision.primary_intent = decision.intents[0]
            decision.primary_intent = IntentType.UNKNOWN
            decision.confidence = 0.0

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

    def _infer_category(self, query: str, primary_intent: str) -> Optional[str]:
        if primary_intent not in (IntentType.ATTRACTION, IntentType.HOTEL,
                                  IntentType.RESTAURANT):
            return None
        q = query.lower()

        accommodation_kws = ["住宿", "飯店", "民宿", "旅館", "露營", "睡覺", "住一晚",
                             "過夜", "歇宿", "睡哪", "住哪", "住的地方", "可以睡", "好睡",
                             "安頓", "落腳", "棲身",
                             "accommodation", "hotel", "hostel", "sleep", "stay",
                             "overnight", "lodging", "where to stay", "place to sleep",
                             "宿泊", "ホテル", "宿", "宿泊施設"]
        food_kws = ["美食", "餐廳", "小吃", "宵夜", "好吃", "吃", "夜市",
                    "火鍋", "中餐", "西餐", "甜點", "咖啡",
                    "food", "restaurant", "dining", "eat", "meal",
                    "グルメ", "レストラン", "食べる"]
        activity_kws = ["活動", "activity", "アクティビティ", "体驗", "體驗", "參加"]
        nature_kws = ["自然", "森林", "nature", "森林浴", "公園", "綠地",
                      "賞鯨", "賞鳥", "鯨", "鳥", "日落", "看日落", "賞日", "海景", "看海",
                      "海", "山", "森林", "瀑布", "湖", "河", "溪", "步道", "登山", "踏青",
                      "sunset", "sea view", "ocean view", "whale", "bird",
                      "日の出", "日の入り", "海景", "絶景"]
        relax_kws = ["躺平", "放鬆", "休息", "發呆", "吹冷氣", "避暑",
                     "溫泉", "spa", "SPA", "按摩", "足療", "汗蒸",
                     "咖啡廳", "書店", "圖書館", "商場", "百貨",
                     "悠閒", "慢活", "偷得浮生半日閒", "療癒", "解壓",
                     "偷懶", "待著", "呆著", "發呆", "不想動", "不想出門"]

        if any(k in q for k in accommodation_kws):
            return "accommodation"
        if any(k in q for k in food_kws):
            return "food"
        if any(k in q for k in activity_kws):
            return "activity"
        if any(k in q for k in nature_kws):
            return "nature"
        if any(k in q for k in relax_kws):
            return "sightseeing"
        if any(k in q for k in ["景點", "推薦", "去哪", "玩", "親子", "古蹟", "歷史",
                                "走走", "散步", "逛逛",
                                "歷史", "伝統", "文化", "古い建物", "古い", "神社",
                                "寺", "城", "史跡"]):
            return None
        return None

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
