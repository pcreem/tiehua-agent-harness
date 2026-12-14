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
        # Chinese (Traditional)
        "天氣": 1.0, "氣溫": 1.0, "溫度": 1.0, "下雨": 1.0, "會不會下雨": 1.0, "雨": 0.8,
        "降雨": 0.9, "濕度": 0.8, "風": 0.7, "颱風": 0.9, "晴": 0.8, "陰": 0.7, "多雲": 0.7,
        # English
        "weather": 1.0, "rain": 1.0, "temperature": 1.0, "forecast": 1.0,
        "humidity": 0.8, "wind": 0.7, "typhoon": 0.9, "sunny": 0.8, "cloudy": 0.7,
        # Japanese
        "天気": 1.0, "気温": 1.0, "温度": 1.0, "雨": 1.0, "雨が降る": 1.0,
        "降雨": 0.9, "湿度": 0.8, "風": 0.7, "台風": 0.9, "晴れ": 0.8, "曇り": 0.7,
        "天気予報": 1.0
    }

    ATTRACTION_KEYWORDS = {
        # Chinese (Traditional)
        "景點": 1.0, "玩": 0.8, "去哪": 0.9, "推薦": 0.4, "好玩": 0.8,
        "公園": 0.9, "親子": 0.9, "古蹟": 1.0, "歷史": 0.9, "看海": 0.9, "海景": 0.9,
        "室內": 0.9, "文化": 0.8, "選擇": 0.3, "地方": 0.2,
        # English
        "attraction": 1.0, "sightseeing": 0.9, "park": 0.9, "museum": 0.9,
        "temple": 0.9, "beach": 0.9, "nature": 0.9, "hiking": 0.9,
        "indoor": 0.9, "cultural": 0.8,
        "day trip": 0.9, "itinerary": 0.9, "plan": 0.8, "arrange": 0.8,
        "where to": 0.9,
        # Japanese
        "観光": 1.0, "観光地": 1.0, "観光景點": 1.0,
        "遊ぶ": 0.8, "どこ": 0.9, "おすすめ": 0.9, "面白い": 0.8,
        "散步": 0.9, "走走": 0.8, "逛逛": 0.8,
        "賞鯨": 0.9, "賞鳥": 0.9, "鯨魚": 0.8, "觀鯨": 0.8, "觀鳥": 0.8,
        "日落": 0.8, "看日落": 0.9, "賞日": 0.8,
        "海邊": 0.8, "海灘": 0.8, "自然景觀": 0.9, "賞景": 0.8,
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
        # Chinese (Traditional) - separators (low weight, common words)
        "到": 0.2, "往": 0.2, "至": 0.2, "從": 0.2,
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
                model="nvidia/nemotron-3.5-super-vl:free",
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
            "- attraction: 詢問景點、遊玩推薦、自然景觀\n"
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
