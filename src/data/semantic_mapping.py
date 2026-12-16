"""Semantic mapping table: user natural-language terms -> official categories/keywords.

This is a *rules table*, maintained by humans, NOT decided by the LLM at query
time. It powers Stage 2 (Semantic Mapping) of multi-stage retrieval so that
queries like "戶外踏青" map to official categories even when the database has
no literal "戶外踏青" class.

Structure:
    USER_TERM -> {
        "categories": [...official categories...],
        "keywords": [...free-text keywords matched against name/description/tags...],
        "indoor_outdoor": optional filter hint,
    }

Each entry is deterministic and auditable. New mappings are added here as user
vocabulary is observed.
"""

from typing import Any, Dict, List, Optional

# Official categories (from 交通部觀光署 AttractionClassEnum).
CULTURE = "文化類"
ECOLOGY = "生態類"
CULTURAL_ASSET = "文化資產類"
RELIGIOUS_TEMPLE = "宗教廟宇類"
ART = "藝術類"
MALL_SHOP = "商圈商店類"
NATIONAL_PARK = "國家公園類"
NATIONAL_SCENIC = "國家風景區類"
LEISURE_FARM = "休閒農業類"
HOT_SPRING = "溫泉類"
NATURAL_SCENERY = "自然風景類"
RECREATION = "遊憩類"
SPORTS_FITNESS = "體育健身類"
TOUR_FACTORY = "觀光工廠類"
URBAN_PARK = "都會公園類"
FOREST_RECREATION = "森林遊樂區類"
FLAT_FOREST = "平地森林園區類"
NATURAL_PARK = "國家自然公園類"
PARK_GREEN = "公園綠地類"
AMUSEMENT = "觀光遊樂業類"
INDIGENOUS = "原住民文化類"
HAKKA = "客家文化類"
TRANSPORT = "交通場站類"
WATER_ENV = "水域環境類"
ART_VENUE = "藝文場館類"
ECO_VENUE = "生態場館類"
ENTERTAINMENT = "娛樂場館類"
OTHER = "其他"

# Mapping: user term -> matched official categories + free-text keywords.
SEMANTIC_MAPPING: Dict[str, Dict[str, Any]] = {
    # ---- 戶外 / 自然類 ----
    "戶外踏青": {
        "categories": [ECOLOGY, RECREATION, NATURAL_SCENERY, URBAN_PARK, PARK_GREEN],
        "keywords": ["踏青", "戶外", "自然", "公園", "散步", "野餐", "森林", "步道", "綠地"],
        "indoor_outdoor": "outdoor",
    },
    "踏青": {
        "categories": [RECREATION, URBAN_PARK, PARK_GREEN, FOREST_RECREATION],
        "keywords": ["踏青", "戶外", "公園", "散步", "野餐"],
        "indoor_outdoor": "outdoor",
    },
    "戶外": {
        "categories": [RECREATION, NATURAL_SCENERY, URBAN_PARK, PARK_GREEN, FOREST_RECREATION, WATER_ENV],
        "keywords": ["戶外", "公園", "森林", "步道", "野餐", "露營", "綠地"],
        "indoor_outdoor": "outdoor",
    },
    "自然景觀": {
        "categories": [NATURAL_SCENERY, ECOLOGY, NATIONAL_PARK, NATIONAL_SCENIC],
        "keywords": ["自然", "風景", "景觀", "絕景", "山", "海", "雲海"],
        "indoor_outdoor": "outdoor",
    },
    "賞景": {
        "categories": [NATURAL_SCENERY, NATIONAL_SCENIC, URBAN_PARK],
        "keywords": ["賞景", "觀景台", "絕景", "展望"],
        "indoor_outdoor": "outdoor",
    },
    # ---- 雨天 / 室內 ----
    "雨天": {
        "categories": [ART_VENUE, ECO_VENUE, CULTURE, MALL_SHOP, RELIGIOUS_TEMPLE],
        "keywords": ["室內", "有冷氣", "有遮蔽", "館", "博物館", "美術館", "商場"],
        "indoor_outdoor": "indoor",
    },
    "室內": {
        "categories": [ART_VENUE, ECO_VENUE, ART, RELIGIOUS_TEMPLE, MALL_SHOP],
        "keywords": ["室內", "館內", "冷氣", "有遮蔽", "博物館", "美術館"],
        "indoor_outdoor": "indoor",
    },
    "避雨": {
        "categories": [ART_VENUE, ECO_VENUE, MALL_SHOP, RELIGIOUS_TEMPLE, CULTURE],
        "keywords": ["室內", "有遮蔽", "有屋頂", "冷氣", "博物館", "商場"],
        "indoor_outdoor": "indoor",
    },
    "下雨天": {
        "categories": [ART_VENUE, ECO_VENUE, MALL_SHOP, RELIGIOUS_TEMPLE, CULTURE],
        "keywords": ["室內", "有冷氣", "有遮蔽", "館", "博物館", "美術館", "商場"],
        "indoor_outdoor": "indoor",
    },
    # ---- 文化 / 歷史 ----
    "古蹟": {
        "categories": [CULTURAL_ASSET, CULTURE, RELIGIOUS_TEMPLE],
        "keywords": ["古蹟", "歷史建築", "文資", "國定古蹟", "百年歷史", "古老建築"],
        "indoor_outdoor": "mixed",
    },
    "老街": {
        "categories": [CULTURAL_ASSET, CULTURE, MALL_SHOP],
        "keywords": ["老街", "店屋", "歷史建築", "街區", "舊街"],
        "indoor_outdoor": "mixed",
    },
    "文化": {
        "categories": [CULTURE, CULTURAL_ASSET, ART_VENUE, INDIGENOUS, HAKKA],
        "keywords": ["文化", "歷史", "人文", "傳統", "古蹟", "文資"],
        "indoor_outdoor": "mixed",
    },
    "歷史": {
        "categories": [CULTURAL_ASSET, CULTURE],
        "keywords": ["歷史", "古蹟", "古老", "百年", "文資"],
        "indoor_outdoor": "mixed",
    },
    "藝術展覽": {
        "categories": [ART, ART_VENUE],
        "keywords": ["藝術", "美術", "展覽", "雕塑", "當代藝術", "創作"],
        "indoor_outdoor": "indoor",
    },
    "宗教文化": {
        "categories": [RELIGIOUS_TEMPLE, CULTURAL_ASSET],
        "keywords": ["廟", "寺", "宮", "祠", "教堂", "宗教", "信仰", "參拜", "祈福"],
        "indoor_outdoor": "mixed",
    },
    # ---- 親子 / 家庭 ----
    "親子": {
        "categories": [URBAN_PARK, PARK_GREEN, ECO_VENUE, AMUSEMENT],
        "keywords": ["親子", "兒童", "親子踏青", "家庭", "小孩", "孩子"],
        "indoor_outdoor": "mixed",
    },
    "親子踏青": {
        "categories": [URBAN_PARK, PARK_GREEN, FOREST_RECREATION, RECREATION],
        "keywords": ["親子踏青", "親子", "公園", "散步", "戶外"],
        "indoor_outdoor": "outdoor",
    },
    # ---- 逛街 / 購物 ----
    "逛街": {
        "categories": [MALL_SHOP],
        "keywords": ["夜市", "商圈", "購物", "老街", "商店街", "逛街", "伴手禮"],
        "indoor_outdoor": "mixed",
    },
    "商圈": {
        "categories": [MALL_SHOP],
        "keywords": ["商圈", "購物", "百貨", "商店街"],
        "indoor_outdoor": "mixed",
    },
    # ---- 溫泉 / 放鬆 ----
    "溫泉": {
        "categories": [HOT_SPRING],
        "keywords": ["溫泉", "泡湯", "冷泉", "湯屋"],
        "indoor_outdoor": "mixed",
    },
    "放鬆": {
        "categories": [URBAN_PARK, PARK_GREEN, HOT_SPRING, MALL_SHOP],
        "keywords": ["放鬆", "悠閒", "散步", "喫茶", "書店", "圖書館"],
        "indoor_outdoor": "mixed",
    },
    # ---- 體育 / 運動 ----
    "健行": {
        "categories": [FOREST_RECREATION, SPORTS_FITNESS, NATURAL_SCENERY],
        "keywords": ["健行", "步道", "登山", "爬山", "森林"],
        "indoor_outdoor": "outdoor",
    },
    "爬山": {
        "categories": [SPORTS_FITNESS, FOREST_RECREATION, NATURAL_SCENERY],
        "keywords": ["登山", "爬山", "步道", "森林"],
        "indoor_outdoor": "outdoor",
    },
    "步道": {
        "categories": [FOREST_RECREATION, SPORTS_FITNESS, NATURAL_SCENERY],
        "keywords": ["步道", "登山", "健行", "森林"],
        "indoor_outdoor": "outdoor",
    },
    # ---- 水域 ----
    "海景": {
        "categories": [WATER_ENV, NATURAL_SCENERY],
        "keywords": ["海", "海灘", "沙灘", "海景", "看海"],
        "indoor_outdoor": "outdoor",
    },
    "濕地": {
        "categories": [WATER_ENV, ECOLOGY],
        "keywords": ["濕地", "湖泊", "水庫", "河口", "海岸"],
        "indoor_outdoor": "outdoor",
    },
    # ---- 兜底通用 ----
    "景點": {
        "categories": ["文化類", "生態類", "文化資產類", "宗教廟宇類", "藝術類",
                       "商圈商店類", "國家公園類", "國家風景區類", "休閒農業類",
                       "溫泉類", "自然風景類", "遊憩類", "體育健身類", "觀光工廠類",
                       "都會公園類", "森林遊樂區類", "平地森林園區類",
                       "國家自然公園類", "公園綠地類", "觀光遊樂業類", "原住民文化類",
                       "客家文化類", "交通場站類", "水域環境類", "藝文場館類",
                       "生態場館類", "娛樂場館類", "其他"],
        "keywords": [],
        "indoor_outdoor": None,
    },
}


def lookup_semantic(term: str) -> Optional[Dict[str, Any]]:
    """Look up a user term in the semantic mapping table.

    Returns the mapping dict or None when no mapping exists. Matching is done
    by exact term first, then by substring containment (longest match wins).
    """
    if not term:
        return None
    term = term.strip()
    if term in SEMANTIC_MAPPING:
        return SEMANTIC_MAPPING[term]

    # Substring fallback: prefer the longest matching key.
    best: Optional[Dict[str, Any]] = None
    best_len = 0
    for key, mapping in SEMANTIC_MAPPING.items():
        if key in term and len(key) > best_len:
            best = mapping
            best_len = len(key)
    return best


def extract_mapping_terms(query: str) -> List[str]:
    """Extract known semantic mapping terms present in the query (in order).

    Returns terms sorted by length descending so longer/more specific terms
    come first.
    """
    found: List[str] = []
    q = query
    for term in SEMANTIC_MAPPING:
        if term in q and term not in found:
            found.append(term)
    found.sort(key=len, reverse=True)
    return found


__all__ = [
    "SEMANTIC_MAPPING",
    "lookup_semantic",
    "extract_mapping_terms",
]
