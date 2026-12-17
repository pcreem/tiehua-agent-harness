"""Language Manager - Centralized i18n support.

Fixes:
- zh-CN now maps to Simplified Chinese (was incorrectly 繁體中文).
- All labels live here; tools return language-neutral data.
- Translation dictionaries for weather descriptions, district names, etc.
"""

import re
from typing import Dict, Optional


class LanguageManager:
    """Manages language names, labels, and translations."""

    # ISO language code -> human-readable name.
    LANGUAGE_NAMES: Dict[str, str] = {
        "zh-TW": "繁體中文",
        "zh-CN": "简体中文",
        "en": "English",
        "ja": "日本語",
    }

    # Default fallback language.
    DEFAULT_LANGUAGE = "zh-TW"

    # Context labels per language (used by ResponseSynthesizer).
    _CONTEXT_LABELS: Dict[str, Dict[str, str]] = {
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
            "transport_boundary": "【交通查詢限制】本系統僅支援兩地點之間的開車路線查詢，不支援多站點路線規劃或最佳旅遊順序安排。",
        },
        "zh-CN": {
            "weather": "当前天气：",
            "temperature": "温度",
            "precipitation": "降雨概率",
            "forecast_header": "未来预报：",
            "attractions_header": "周边可推荐地点：",
            "attractions_none": "目前没有找到符合『{category}』的地点。",
            "transport": "到 {destination}，{mode_label} 约 {distance} 公里、{duration} 分钟",
            "mode_driving": "开车",
            "mode_walking": "步行",
            "mode_cycling": "骑车",
            "knowledge_header": "相关信息：",
            "unknown": "未知",
            "district_suffix": "（{district}）",
            "hotels_header": "可供参考的住宿：",
            "hotels_none": "目前没有找到符合条件的住宿。",
            "restaurants_header": "可供参考的餐厅：",
            "restaurants_none": "目前没有找到符合条件的餐厅。",
            "transport_boundary": "【交通查询限制】本系统仅支持两地点之间的开车路线查询，不支持多站点路线规划或最佳旅游顺序安排。",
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
            "transport_boundary": "【Transport limit】This system only supports two-point driving route queries. Multi-stop route planning or optimal itinerary sequencing is not supported.",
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
            "transport_boundary": "【交通制限】このシステムは二地点間の自動車ルートのみ対応しています。複数地点のルート計画や最適な観光順序の手配には対応していません。",
        },
    }

    # Weather description translation: zh-TW -> target language.
    _WEATHER_DESC_ZH_TO_EN: Dict[str, str] = {
        "晴朗": "Clear", "多雲": "Cloudy", "陰天": "Overcast", "下雨": "Rainy",
        "小雨": "Light rain", "大雨": "Heavy rain", "雷雨": "Thunderstorm", "快晴": "Clear",
    }
    _WEATHER_DESC_ZH_TO_JA: Dict[str, str] = {
        "晴朗": "晴れ", "多雲": "曇り", "陰天": "曇り", "下雨": "雨",
        "小雨": "小雨", "大雨": "大雨", "雷雨": "雷雨", "快晴": "快晴",
    }

    # District name translation: zh-TW -> target language.
    _DISTRICT_ZH_TO_EN: Dict[str, str] = {
        "士林區": "Shilin District", "北投區": "Beitou District", "信義區": "Xinyi District",
        "中正區": "Zhongzheng District", "大安區": "Da'an District", "萬華區": "Wanhua District",
        "中山區": "Zhongshan District", "南港區": "Nangang District", "內湖區": "Neihu District",
        "文山區": "Wenshan District", "松山區": "Songshan District", "大同區": "Datong District",
    }
    _DISTRICT_ZH_TO_JA: Dict[str, str] = {
        "士林區": "士林区", "北投區": "北投区", "信義區": "信義区",
        "中正區": "中正区", "大安區": "大安区", "萬華區": "万華区",
        "中山區": "中山区", "南港區": "南港区", "內湖區": "内湖區",
        "文山區": "文山区", "松山區": "松山区", "大同區": "大同區",
    }

    # Service status translation: zh-TW -> English.
    _SERVICE_STATUS_ZH_TO_EN: Dict[str, str] = {
        "正常營運": "Operating normally",
        "封閉或暫停營業": "Closed or suspended",
        "營業中": "Operating normally",
        "休館中": "Closed",
        "暫停營業": "Suspended",
    }

    # RAG document field label translations: zh-TW label -> English label.
    _RAG_FIELD_LABELS_ZH_TO_EN: Dict[str, str] = {
        "景點名稱：": "Attraction name: ",
        "地點：": "Location: ",
        "類別：": "Category: ",
        "標籤：": "Tags: ",
        "場域：": "Venue: ",
        "適用對象：": "Target audience: ",
        "服務狀態：": "Service status: ",
        "描述：": "Description: ",
        "費用：": "Fee: ",
        "營業時間：": "Business hours: ",
        "暫停營運提醒：": "Suspension notice: ",
    }

    def __init__(self, default_language: str = DEFAULT_LANGUAGE):
        self.default_language = default_language

    def resolve(self, language: Optional[str]) -> str:
        """Resolve a language code, falling back to default if invalid."""
        if language and language in self.LANGUAGE_NAMES:
            return language
        return self.default_language

    def name(self, language: str) -> str:
        """Return the human-readable name for a language code."""
        return self.LANGUAGE_NAMES.get(language, self.LANGUAGE_NAMES[self.DEFAULT_LANGUAGE])

    def labels(self, language: str) -> Dict[str, str]:
        """Return the label dictionary for a language."""
        resolved = self.resolve(language)
        return self._CONTEXT_LABELS.get(resolved, self._CONTEXT_LABELS[self.DEFAULT_LANGUAGE])

    def translate_value(self, value: str, language: str) -> str:
        """Translate common Chinese tool-returned values into the target language.

        Tools return Chinese data (weather descriptions, district names, etc.).
        When the UI language is en/ja, translate the most common values so even
        the raw fallback path stays in the user's selected language.
        """
        if not value:
            return value
        resolved = self.resolve(language)
        if resolved == self.DEFAULT_LANGUAGE or resolved == "zh-TW":
            return value

        if resolved == "en":
            # Service status translations.
            for zh, en in self._SERVICE_STATUS_ZH_TO_EN.items():
                value = value.replace(zh, en)
            # Weather descriptions.
            for zh, en in self._WEATHER_DESC_ZH_TO_EN.items():
                value = value.replace(zh, en)
            # District names.
            for zh, en in self._DISTRICT_ZH_TO_EN.items():
                value = value.replace(zh, en)
        elif resolved == "ja":
            mapping = self._WEATHER_DESC_ZH_TO_JA
            for zh, ja in mapping.items():
                value = value.replace(zh, ja)
            for zh, ja in self._DISTRICT_ZH_TO_JA.items():
                value = value.replace(zh, ja)
        elif resolved == "zh-CN":
            # Simplified Chinese: apply OpenCC-style character conversion
            # (basic mapping for common Traditional->Simplified chars).
            value = self._traditional_to_simplified(value)

        return value

    def translate_rag_text(self, text: str, language: str) -> str:
        """Translate RAG document field labels and values for the target language.

        RAG document chunks contain Chinese field labels (e.g. ``景點名稱：``)
        and Chinese service status values. Translates them so English/Japanese
        users can read the knowledge base results.
        """
        if not text:
            return text
        resolved = self.resolve(language)
        if resolved == self.DEFAULT_LANGUAGE or resolved == "zh-TW":
            return text

        if resolved == "en":
            # Translate field labels first (longest first to avoid partial matches).
            for label in sorted(self._RAG_FIELD_LABELS_ZH_TO_EN.keys(), key=len, reverse=True):
                text = text.replace(label, self._RAG_FIELD_LABELS_ZH_TO_EN[label])
            # Translate service status values.
            for zh, en in self._SERVICE_STATUS_ZH_TO_EN.items():
                text = text.replace(zh, en)
        elif resolved == "ja":
            # Japanese: keep CJK labels mostly as-is, only translate service status.
            for zh, ja in self._SERVICE_STATUS_ZH_TO_EN.items():
                text = text.replace(zh, ja)

        return text

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _traditional_to_simplified(text: str) -> str:
        """Basic Traditional Chinese to Simplified Chinese character mapping."""
        table = {
            "臺": "台", "裏": "里", "雖": "虽然", "體": "体", "繁": "繁",
            "簡": "简", "髮": "发", "麵": "面", "麵包": "面包",
            "溫泉": "温泉", "景點": "景点", "餐廳": "餐厅", "住宿": "住宿",
            "飯店": "饭店", "民宿": "民宿", "旅館": "旅馆",
            "美食": "美食", "小吃": "小吃", "宵夜": "宵夜",
            "活動": "活动", "節慶": "节庆", "展覽": "展览",
            "音樂會": "音乐会", "表演": "表演", "祭典": "祭典",
            "慶典": "庆典", "開車": "开车", "走路": "走路",
            "騎車": "骑车", "自行車": "自行车", "單車": "单车",
            "多久": "多久", "多遠": "多远", "距離": "距离",
            "怎麼": "怎么", "怎樣": "怎么样", "抵達": "抵达",
            "到達": "到达", "出發": "出发", "移動": "移动",
            "路程": "路程", "車程": "车程",
            "推薦": "推荐", "好吃": "好吃", "好玩": "好玩",
            "溫度": "温度", "降雨": "降雨", "機率": "概率",
            "預報": "预报", "即時": "即时", "票價": "票价",
            "房價": "房价", "預訂": "预订", "訂房": "订房",
            "訂位": "订位", "訂票": "订票", "預算": "预算",
            "總": "总", "整": "整", "花費": "花费",
            "計算": "计算", "超出": "超出", "範圍": "范围",
            "服務": "服务", "範": "范",
        }
        for trad, simp in table.items():
            text = text.replace(trad, simp)
        return text

    @staticmethod
    def detect_language(query: str) -> str:
        """Auto-detect language from a user query string.

        Heuristic:
        - Japanese hiragana/katakana present -> "ja"
        - CJK unified ideographs (Chinese) present -> "zh-TW"
        - Otherwise (Latin script, etc.) -> "en"
        """
        if not query:
            return LanguageManager.DEFAULT_LANGUAGE
        # Japanese: hiragana or katakana (check before CJK since kanji overlaps)
        if re.search(r"[\u3040-\u309f\u30a0-\u30ff]", query):
            return "ja"
        # Chinese: CJK unified ideographs
        if re.search(r"[\u4e00-\u9fff]", query):
            return LanguageManager.DEFAULT_LANGUAGE
        return "en"


# Global instance for convenience.
language_manager = LanguageManager()
