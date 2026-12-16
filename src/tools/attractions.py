"""Tourism Attraction Search Tool using BaseTool interface.

Provides deterministic search over a structured local dataset.
Dataset is built from Taitung County Government Open Data.

Architecture (per review):
    Data Layer: AttractionDatasetManager  (shared dataset / corrections / cache)
    Tools Layer: AttractionsTool, NearbyAttractionTool,
                 RandomAttractionTool, AttractionComparisonTool
"""

import json
import logging
import math
import os
import random
from pathlib import Path
from typing import Any, Dict, List, Optional, Literal

from pydantic import BaseModel, Field, field_validator

from src.tools.base import BaseTool, ToolResult

logger = logging.getLogger(__name__)

BASE_DIR = Path(__file__).resolve().parent.parent.parent
DATASET_PATH = BASE_DIR / "data" / "processed" / "attractions.json"
CORRECTIONS_PATH = BASE_DIR / "data" / "corrections" / "category_corrections.yaml"

# 27 official categories from 交通部觀光署 AttractionClassEnum
SUPPORTED_CATEGORIES = [
    "文化類", "生態類", "文化資產類", "宗教廟宇類", "藝術類",
    "商圈商店類", "國家公園類", "國家風景區類", "休閒農業類", "溫泉類",
    "自然風景類", "遊憩類", "體育健身類", "觀光工廠類", "都會公園類",
    "森林遊樂區類", "平地森林園區類", "國家自然公園類", "公園綠地類",
    "觀光遊樂業類", "原住民文化類", "客家文化類", "交通場站類", "水域環境類",
    "藝文場館類", "生態場館類", "娛樂場館類", "其他",
]

# Category name -> numeric code mapping
ATTRACTION_CLASS_CODE_MAP = {
    "文化類": 1, "生態類": 2, "文化資產類": 3, "宗教廟宇類": 4, "藝術類": 5,
    "商圈商店類": 6, "國家公園類": 7, "國家風景區類": 8, "休閒農業類": 9, "溫泉類": 10,
    "自然風景類": 11, "遊憩類": 12, "體育健身類": 13, "觀光工廠類": 14, "都會公園類": 15,
    "森林遊樂區類": 16, "平地森林園區類": 17, "國家自然公園類": 18, "公園綠地類": 19,
    "觀光遊樂業類": 20, "原住民文化類": 21, "客家文化類": 22, "交通場站類": 23, "水域環境類": 24,
    "藝文場館類": 25, "生態場館類": 26, "娛樂場館類": 27, "其他": 254,
}

# All 22 cities/counties from official data
SUPPORTED_CITIES = [
    "新北市", "臺北市", "桃園市", "臺中市", "臺南市", "高雄市",
    "基隆市", "新竹市", "新竹縣", "苗栗縣", "彰化縣", "南投縣",
    "雲林縣", "嘉義市", "嘉義縣", "屏東縣", "宜蘭縣", "花蓮縣",
    "臺東縣", "澎湖縣", "金門縣", "連江縣",
]

# English city names for API compatibility
SUPPORTED_CITIES_EN = [
    "NewTaipei", "Taipei", "Taoyuan", "Taichung", "Tainan", "Kaohsiung",
    "Keelung", "Hsinchu", "HsinchuCounty", "Miaoli", "Changhua", "Nantou",
    "Yunlin", "Chiayi", "ChiayiCounty", "Pingtung", "Yilan", "Hualien",
    "Taitung", "Penghu", "Kinmen", "Lienchiang",
]

CITY_NAME_MAP = {
    # Chinese variants -> Standard Chinese
    "台東": "臺東縣", "臺東": "臺東縣",
    "台北": "臺北市", "臺北": "臺北市",
    "台中": "臺中市", "臺中": "臺中市",
    "台南": "臺南市", "臺南": "臺南市",
    "高雄": "高雄市",
    "基隆": "基隆市",
    "新竹": "新竹市",
    "桃園": "桃園市",
    "苗栗": "苗栗縣",
    "彰化": "彰化縣",
    "南投": "南投縣",
    "雲林": "雲林縣",
    "嘉義": "嘉義市",
    "屏東": "屏東縣",
    "宜蘭": "宜蘭縣",
    "花蓮": "花蓮縣",
    "澎湖": "澎湖縣",
    "金門": "金門縣",
    "連江": "連江縣",
    # English -> Standard Chinese
    "NewTaipei": "新北市", "Taipei": "臺北市", "Taoyuan": "桃園市",
    "Taichung": "臺中市", "Tainan": "臺南市", "Kaohsiung": "高雄市",
    "Keelung": "基隆市", "Hsinchu": "新竹市", "HsinchuCounty": "新竹縣",
    "Miaoli": "苗栗縣", "Changhua": "彰化縣", "Nantou": "南投縣",
    "Yunlin": "雲林縣", "Chiayi": "嘉義市", "ChiayiCounty": "嘉義縣",
    "Pingtung": "屏東縣", "Yilan": "宜蘭縣", "Hualien": "花蓮縣",
    "Taitung": "臺東縣", "Penghu": "澎湖縣", "Kinmen": "金門縣", "Lienchiang": "連江縣",
}

# Typed literals for input validation
AttractionCategory = Literal[
    "文化類", "生態類", "文化資產類", "宗教廟宇類", "藝術類",
    "商圈商店類", "國家公園類", "國家風景區類", "休閒農業類", "溫泉類",
    "自然風景類", "遊憩類", "體育健身類", "觀光工廠類", "都會公園類",
    "森林遊樂區類", "平地森林園區類", "國家自然公園類", "公園綠地類",
    "觀光遊樂業類", "原住民文化類", "客家文化類", "交通場站類", "水域環境類",
    "藝文場館類", "生態場館類", "娛樂場館類", "其他",
]
IndoorOutdoorValue = Literal["indoor", "outdoor"]
FamilySuitabilityValue = Literal["high", "medium", "low", "unknown", "family_friendly"]

_DISTRICT_LIKE = [
    "中正", "大安", "信義", "士林", "北投", "內湖", "南港", "文山", "萬華", "中山", "松山", "大同",
]

_MISCLASSIFIED_ACCOMMODATION_KEYWORDS = [
    "圖書館", "博物館", "紀念堂", "古蹟", "廟宇", "寺廟", "祠堂",
    "牌坊", "寶塔", "石刻", "碣", "牧馬侯祠", "總兵署", "家廟",
    "節孝坊", "恩榮坊", "將軍第", "秀才厝", "慈德宮", "虛江嘯臥",
    "漢影雲根", "文臺寶塔", "海印寺", "豐蓮山", "邱良功母",
    "陳禎恩榮", "邱良功墓", "文物館", "藝文中心", "文化中心",
]


class AttractionDatasetManager:
    """Shared data layer: dataset loading, corrections, cache, and geo helpers.

    A single module-level instance is shared across all tools so the dataset is
    loaded once and caches are consistent. Cache invalidation uses file
    modification time so JSON/YAML updates are picked up automatically.
    """

    _instance: Optional["AttractionDatasetManager"] = None

    _dataset_cache: Optional[Dict[str, Any]] = None
    _corrections_cache: Optional[Dict[str, Any]] = None
    _dataset_mtime: Optional[float] = None
    _corrections_mtime: Optional[float] = None

    def __new__(cls) -> "AttractionDatasetManager":
        if cls._instance is None:
            cls._instance = super().__new__(cls)
        return cls._instance

    # ------------------------------------------------------------------ #
    # Dataset loading
    # ------------------------------------------------------------------ #
    def load_dataset(self) -> Dict[str, Any]:
        """Load the processed attractions dataset (cached, mtime-checked)."""
        try:
            current_mtime = os.path.getmtime(DATASET_PATH)
        except OSError:
            current_mtime = None

        if (
            self._dataset_cache is not None
            and current_mtime is not None
            and self._dataset_mtime == current_mtime
        ):
            return self._dataset_cache

        if not DATASET_PATH.exists():
            raise FileNotFoundError(f"Dataset not found: {DATASET_PATH}")

        try:
            with open(DATASET_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
        except json.JSONDecodeError as exc:
            logger.exception("Failed to parse attraction dataset JSON")
            raise
        except Exception as exc:
            logger.exception("Failed to read attraction dataset")
            raise

        if "attractions" in data:
            data["attractions"] = [self.apply_corrections(a) for a in data.get("attractions", [])]

        self._dataset_cache = data
        self._dataset_mtime = current_mtime
        logger.debug("Loaded attraction dataset with %d attractions", len(data.get("attractions", [])))
        return self._dataset_cache

    def get_attractions(self) -> List[Dict[str, Any]]:
        return self.load_dataset().get("attractions", [])

    def get_by_id(self, attraction_id: str) -> Optional[Dict[str, Any]]:
        for a in self.get_attractions():
            if a.get("id") == attraction_id:
                return a
        return None

    # ------------------------------------------------------------------ #
    # Corrections
    # ------------------------------------------------------------------ #
    def load_corrections(self) -> Dict[str, Any]:
        """Load category corrections from YAML file (cached, mtime-checked)."""
        try:
            current_mtime = os.path.getmtime(CORRECTIONS_PATH)
        except OSError:
            current_mtime = None

        if (
            self._corrections_cache is not None
            and current_mtime is not None
            and self._corrections_mtime == current_mtime
        ):
            return self._corrections_cache

        try:
            import yaml

            if CORRECTIONS_PATH.exists():
                with open(CORRECTIONS_PATH, "r", encoding="utf-8") as f:
                    self._corrections_cache = yaml.safe_load(f) or {}
            else:
                self._corrections_cache = {}
        except Exception:
            logger.exception("Failed to load category corrections; using empty corrections")
            self._corrections_cache = {}

        self._corrections_mtime = current_mtime
        return self._corrections_cache

    def apply_corrections(self, attraction: Dict[str, Any]) -> Dict[str, Any]:
        """Apply category/tag corrections to an attraction."""
        corrections = self.load_corrections()
        attr_id = attraction.get("id")
        if attr_id and attr_id in corrections:
            corrected = attraction.copy()
            corrected.update(corrections[attr_id])
            return corrected

        # Auto-correct based on name keywords (fallback)
        name = attraction.get("name", "")
        category = attraction.get("category", "")
        if category == "accommodation":
            if any(kw in name for kw in _MISCLASSIFIED_ACCOMMODATION_KEYWORDS):
                corrected = attraction.copy()
                corrected["category"] = "sightseeing"
                existing_tags = set(corrected.get("tags", []))
                existing_tags.update(["文化資產", "古蹟"])
                corrected["tags"] = list(existing_tags)
                return corrected
        return attraction

    # ------------------------------------------------------------------ #
    # Geo helpers
    # ------------------------------------------------------------------ #
    @staticmethod
    def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
        """Compute great-circle distance between two points in kilometers."""
        R = 6371.0
        phi1 = math.radians(lat1)
        phi2 = math.radians(lat2)
        dphi = math.radians(lat2 - lat1)
        dlambda = math.radians(lon2 - lon1)
        a = (
            math.sin(dphi / 2) ** 2
            + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2) ** 2
        )
        c = 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))
        return R * c

    # ------------------------------------------------------------------ #
    # City / category matching
    # ------------------------------------------------------------------ #
    def normalize_city(self, city: str) -> str:
        """Normalize city name to standard Chinese (e.g., 台東 -> 臺東縣)."""
        normalized = city.strip()
        if normalized in CITY_NAME_MAP:
            return CITY_NAME_MAP[normalized]
        normalized_tw = normalized.replace("台", "臺")
        if normalized_tw in CITY_NAME_MAP:
            return CITY_NAME_MAP[normalized_tw]
        if normalized_tw in SUPPORTED_CITIES:
            return normalized_tw
        # Try partial match
        for standard in SUPPORTED_CITIES:
            if normalized_tw in standard or standard in normalized_tw:
                return standard
        return normalized_tw

    def matches_city(self, attraction: Dict[str, Any], city: str) -> bool:
        """Check if attraction matches the given city or district."""
        if not attraction.get("city"):
            return False

        search_city = self.normalize_city(city)
        orig = city.strip().replace("台", "臺")
        attraction_city = attraction["city"]  # Already standard Chinese
        attraction_district = attraction.get("district", "") or ""

        # Direct match
        if search_city == attraction_city or orig == attraction_city:
            return True
        if search_city in attraction_city or attraction_city in search_city:
            return True

        # Match against district
        if attraction_district:
            if search_city == attraction_district or orig == attraction_district:
                return True
            if search_city in attraction_district or attraction_district in search_city:
                return True
            if orig in attraction_district or attraction_district in orig:
                return True

        # District-like shorthand (e.g. "中正" matches Taipei's 中正區)
        for dl in _DISTRICT_LIKE:
            if dl in city or dl in orig:
                if attraction_district and dl in attraction_district:
                    return True

        return False

    def matches_category(self, attraction: Dict[str, Any], category: str) -> bool:
        """Check if attraction matches the given category.
        
        Matches against:
        - attraction['category'] (primary category)
        - attraction['categories'] (list of all categories)
        - attraction['attraction_classes'] (numeric codes)
        - attraction['tags'] (tags including category names)
        """
        if not category:
            return True
        
        search_category = category.strip()
        
        # 1. Primary category exact match
        if attraction.get("category") == search_category:
            return True
        
        # 2. Categories array match
        categories = attraction.get("categories", [])
        if search_category in categories:
            return True
        
        # 3. Numeric code match (map category name to code)
        code = ATTRACTION_CLASS_CODE_MAP.get(search_category)
        if code and code in attraction.get("attraction_classes", []):
            return True
        
        # 4. Tags match (category names are included in tags)
        tags = [tag.strip() for tag in attraction.get("tags", [])]
        if search_category in tags:
            return True
        
        return False


# Module-level shared data manager used by all tools.
dataset_manager = AttractionDatasetManager()


# ---------------------------------------------------------------------- #
# Input / output schemas
# ---------------------------------------------------------------------- #
from src.data.retrieval import multi_stage_search, parse_query

class AttractionSearchInput(BaseModel):
    """Input schema for attraction search tool."""
    city: str = Field(..., description="City name (e.g., Taitung, Taipei, 台東, 台北)")
    district: Optional[str] = Field(None, description="District name (e.g., 中正區, 士林區)")
    category: str = Field("", description="Category: 文化類, 生態類, 文化資產類, 宗教廟宇類, 藝術類, 商圈商店類, 國家公園類, 國家風景區類, 休閒農業類, 溫泉類, 自然風景類, 遊憩類, 體育健身類, 觀光工廠類, 都會公園類, 森林遊樂區類, 平地森林園區類, 國家自然公園類, 公園綠地類, 觀光遊樂業類, 原住民文化類, 客家文化類, 交通場站類, 水域環境類, 藝文場館類, 生態場館類, 娛樂場館類, 其他")
    attraction_classes: Optional[List[int]] = Field(None, description="Attraction class codes (e.g., [12, 23, 24])")
    language: str = Field(default="zh-TW", description="Response language: zh-TW, en, ja")
    limit: int = Field(default=20, description="Maximum number of results to return", ge=1, le=200)
    indoor_outdoor: Optional[IndoorOutdoorValue] = Field(None, description="Filter by indoor/outdoor: indoor, outdoor")
    family_suitability: Optional[str] = Field(None, description="Filter by family suitability: high, medium, low, unknown")
    lat: Optional[float] = Field(None, description="Reference latitude for distance sorting")
    lon: Optional[float] = Field(None, description="Reference longitude for distance sorting")
    is_free: Optional[bool] = Field(None, description="Filter by free admission")
    # New: free-text query triggers multi-stage retrieval (exact -> semantic -> relaxation -> FTS5).
    query: Optional[str] = Field(None, description="Free-text natural-language query for multi-stage retrieval")
    suitable_for: Optional[List[str]] = Field(None, description="Filter by suitable audience: 親子, 長輩, 情侶, 獨行")
    activity_types: Optional[List[str]] = Field(None, description="Filter by activity types: 散步, 健行, 賞景, 野餐, 露營, 購物, 泡湯")
    features: Optional[List[str]] = Field(None, description="Filter by features (free-text match)")
    rainy_day_suitable: Optional[str] = Field(None, description="Filter by rainy-day suitability: suitable, partially, unsuitable")

    @field_validator("lat")
    @classmethod
    def _validate_lat(cls, v: Optional[float]) -> Optional[float]:
        if v is not None and not -90 <= v <= 90:
            raise ValueError("latitude must be between -90 and 90")
        return v

    @field_validator("lon")
    @classmethod
    def _validate_lon(cls, v: Optional[float]) -> Optional[float]:
        if v is not None and not -180 <= v <= 180:
            raise ValueError("longitude must be between -180 and 180")
        return v


class AttractionResult(BaseModel):
    """Single attraction result."""
    id: Optional[str] = None
    name: str
    city: str
    district: Optional[str] = None
    category: str
    categories: List[str] = Field(default_factory=list)
    tags: List[str] = Field(default_factory=list)
    description: Optional[str] = None
    address: Optional[str] = None
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    family_suitability: Optional[str] = None
    indoor_outdoor: Optional[str] = None
    source: Optional[str] = None
    source_url: Optional[str] = None
    last_updated: Optional[str] = None
    images: Optional[List[Dict[str, Any]]] = None
    phones: Optional[List[str]] = None
    traffic_info: Optional[str] = None
    parking_info: Optional[str] = None
    fee_info: Optional[str] = None
    service_time_info: Optional[str] = None
    visit_duration: Optional[str] = None
    is_free: Optional[bool] = None
    website_url: Optional[str] = None
    social_media: Optional[List[Dict[str, Any]]] = None
    attraction_classes: Optional[List[int]] = None
    distance_km: Optional[float] = None
    # New attribute fields (evidence-graded: unknown when not verified).
    suitable_for: List[str] = Field(default_factory=list)
    activity_types: List[str] = Field(default_factory=list)
    features: List[str] = Field(default_factory=list)
    family_friendly: Optional[str] = None
    rainy_day_suitable: Optional[str] = None
    data_confidence: Optional[str] = None

    def keys(self):
        """Backward-compatible dict-style .keys() for tests."""
        return type(self).model_fields.keys()

    def __getitem__(self, key):
        """Backward-compatible dict-style item access for tests."""
        if hasattr(self, key):
            return getattr(self, key)
        raise KeyError(key)

    def __contains__(self, key):
        """Support 'key in item' for tests."""
        return hasattr(self, key)

    def get(self, key, default=None):
        """Backward-compatible dict-style .get() for tests."""
        try:
            return self[key]
        except KeyError:
            return default


class AttractionSearchOutput(BaseModel):
    """Output schema for attraction search tool."""
    city: str
    category: Optional[str] = None
    count: int
    results: List[AttractionResult]
    source: str = "open-data-taitung"
    language: str = "zh-TW"
    metadata: Dict[str, Any] = Field(default_factory=dict)


# ---------------------------------------------------------------------- #
# AttractionsTool
# ---------------------------------------------------------------------- #
class AttractionsTool(BaseTool):
    """Tourism attraction search tool using local dataset."""

    name = "search_attractions"
    description = "Search attractions in a city by category"
    input_schema = AttractionSearchInput
    output_schema = AttractionSearchOutput

    def __init__(self):
        super().__init__()
        self._dm = dataset_manager

    # --- backward-compatible wrappers (tests call these directly) --- #
    def _load_dataset(self) -> Dict[str, Any]:
        return self._dm.load_dataset()

    def _load_corrections(self) -> Dict[str, Any]:
        return self._dm.load_corrections()

    def _apply_corrections(self, attraction: Dict[str, Any]) -> Dict[str, Any]:
        return self._dm.apply_corrections(attraction)

    @staticmethod
    def _haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
        return AttractionDatasetManager.haversine_km(lat1, lon1, lat2, lon2)

    def _normalize_city(self, city: str) -> str:
        return self._dm.normalize_city(city)

    def _matches_city(self, attraction: Dict[str, Any], city: str) -> bool:
        return self._dm.matches_city(attraction, city)

    def _matches_category(self, attraction: Dict[str, Any], category: str) -> bool:
        return self._dm.matches_category(attraction, category)

    def execute(self, input: AttractionSearchInput) -> ToolResult:
        """Execute the attraction search tool."""
        city = input.city.strip()
        language = input.language or "zh-TW"
        if not city:
            return ToolResult.fail(
                error_type="invalid_input",
                message="City must not be empty",
                retryable=False,
            )

        try:
            dataset = self._load_dataset()
        except FileNotFoundError as exc:
            logger.error("Attraction dataset not found: %s", exc)
            return ToolResult.fail(
                error_type="data_not_found",
                message="Attraction dataset not found",
                retryable=False,
            )
        except json.JSONDecodeError as exc:
            logger.error("Failed to parse attraction dataset: %s", exc)
            return ToolResult.fail(
                error_type="invalid_dataset",
                message="Failed to parse attraction dataset",
                retryable=False,
            )
        except Exception as exc:
            logger.exception("Unexpected error loading attraction dataset")
            return ToolResult.fail(
                error_type="dataset_error",
                message="Unable to load attraction dataset",
                retryable=False,
            )

        attractions: List[Dict[str, Any]] = dataset.get("attractions", [])

        if not attractions:
            return ToolResult.fail(
                error_type="invalid_dataset",
                message="Dataset contains no attractions",
                retryable=False,
            )

        search_city = self._normalize_city(city)
        orig = city.strip().replace("台", "臺")
        for dl in _DISTRICT_LIKE:
            if dl in orig and ("區" in orig or dl == orig):
                search_city = "臺北市"
                break
        if search_city not in SUPPORTED_CITIES:
            for standard in SUPPORTED_CITIES:
                short = standard.replace("市", "").replace("縣", "")
                if short in city or standard in city or short in city.replace("台", "臺"):
                    search_city = standard
                    break

        # Filter by city
        city_filtered = [a for a in attractions if self._matches_city(a, search_city)]

        # Multi-stage retrieval path: triggered when a free-text query is provided.
        # Stages: exact search -> semantic mapping -> controlled relaxation -> FTS5.
        # Hard constraints (district) are never relaxed; results are deduped & ranked.
        if input.query:
            category_filter = input.category if input.category else None
            ms_results = multi_stage_search(
                city_filtered,
                query=input.query,
                district=input.district,
                category=category_filter,
                indoor_outdoor=input.indoor_outdoor,
                limit=input.limit,
                language=input.language,
            )

            # Post-filters not covered by multi-stage parsing.
            if input.suitable_for:
                aud = set(input.suitable_for)
                ms_results = [
                    a for a in ms_results
                    if aud.intersection(set(a.get("suitable_for", []) or []))
                ]
            if input.activity_types:
                acts = set(input.activity_types)
                ms_results = [
                    a for a in ms_results
                    if acts.intersection(set(a.get("activity_types", []) or []))
                ]
            if input.features:
                feats = set(input.features)
                ms_results = [
                    a for a in ms_results
                    if feats.intersection(set(a.get("features", []) or []))
                ]
            if input.rainy_day_suitable:
                ms_results = [
                    a for a in ms_results
                    if (a.get("rainy_day_suitable") or "").lower() == input.rainy_day_suitable.lower()
                ]
            if input.is_free is not None:
                ms_results = [
                    a for a in ms_results if a.get("is_free") is input.is_free
                ]

            # Distance sort if reference lat/lon provided
            if input.lat is not None and input.lon is not None and ms_results:
                def _dist_ms(a: Dict[str, Any]) -> float:
                    lat = a.get("latitude")
                    lon = a.get("longitude")
                    if lat is None or lon is None:
                        return float("inf")
                    return self._haversine_km(input.lat, input.lon, float(lat), float(lon))

                ms_results.sort(key=_dist_ms)

            limited = ms_results[:input.limit]
            searched_district = input.district

            # Convert to output format
            results = [self._attraction_to_result(a) for a in limited]

            output = AttractionSearchOutput(
                city=search_city,
                category=category_filter,
                count=len(results),
                results=results,
                language=language,
                metadata={
                    "dataset_total": len(attractions),
                    "dataset_source": dataset.get("source", "交通部觀光署開放資料"),
                    "dataset_url": dataset.get("url", "https://admin.taiwan.net.tw/"),
                    "dataset_last_updated": dataset.get("last_updated"),
                    "provider_id": dataset.get("provider_id"),
                    "searched_district": searched_district,
                    "retrieval": "multi_stage",
                }
            )
            return ToolResult.ok(output)

        # --- Legacy exact-filter path (no free-text query) ---
        # District filter: explicit district required; no match -> empty result.
        district = input.district
        searched_district = None
        if district:
            district_filtered = [
                a for a in city_filtered
                if a.get("district") == district
            ]
            if district_filtered:
                city_filtered = district_filtered
                searched_district = district
            else:
                city_filtered = []

        # Filter by category if specified
        if input.category:
            category_filtered = [a for a in city_filtered if self._matches_category(a, input.category)]
        else:
            category_filtered = city_filtered

        # Filter by attraction_classes if specified (any class code matches)
        attraction_classes = input.attraction_classes
        if attraction_classes:
            classes_filtered = [
                a for a in category_filtered
                if any(c in (a.get("attraction_classes") or []) for c in attraction_classes)
            ]
            category_filtered = classes_filtered

        # Distance sort if reference lat/lon provided
        if input.lat is not None and input.lon is not None and category_filtered:
            def _dist(a: Dict[str, Any]) -> float:
                lat = a.get("latitude")
                lon = a.get("longitude")
                if lat is None or lon is None:
                    return float("inf")
                return self._haversine_km(input.lat, input.lon, float(lat), float(lon))

            category_filtered.sort(key=_dist)

        # Filter by indoor_outdoor if specified
        if input.indoor_outdoor:
            io_filtered = [
                a for a in category_filtered
                if (a.get("indoor_outdoor") or "").lower() == input.indoor_outdoor.lower()
            ]
            category_filtered = io_filtered

        # Filter by family_suitability if specified
        if input.family_suitability:
            fs_values = [v.strip().lower() for v in input.family_suitability.split(",")]
            expanded_fs = set(fs_values)
            if "high" in fs_values:
                expanded_fs.update(["medium", "family_friendly"])
            fs_filtered = [
                a for a in category_filtered
                if (a.get("family_suitability") or "").lower() in expanded_fs
            ]
            category_filtered = fs_filtered

        # Filter by is_free if specified
        if input.is_free is not None:
            category_filtered = [
                a for a in category_filtered if a.get("is_free") is input.is_free
            ]

        # Limit results
        limited = category_filtered[:input.limit]

        # Convert to output format
        results = [self._attraction_to_result(a) for a in limited]

        output = AttractionSearchOutput(
            city=search_city,
            category=input.category if input.category else None,
            count=len(results),
            results=results,
            language=language,
            metadata={
                "dataset_total": len(attractions),
                "dataset_source": dataset.get("source", "交通部觀光署開放資料"),
                "dataset_url": dataset.get("url", "https://admin.taiwan.net.tw/"),
                "dataset_last_updated": dataset.get("last_updated"),
                "provider_id": dataset.get("provider_id"),
                "searched_district": searched_district,
            }
        )

        return ToolResult.ok(output)

    @staticmethod
    def _attraction_to_result(a: Dict[str, Any]) -> AttractionResult:
        return AttractionResult(
            id=a.get("id"),
            name=a.get("name", "未知"),
            city=a.get("city", ""),
            district=a.get("district"),
            category=a.get("category", ""),
            categories=a.get("categories", []),
            tags=a.get("tags", []),
            description=a.get("description"),
            address=a.get("address"),
            latitude=a.get("latitude"),
            longitude=a.get("longitude"),
            family_suitability=a.get("family_suitability"),
            indoor_outdoor=a.get("indoor_outdoor"),
            source=a.get("source"),
            source_url=a.get("source_url"),
            last_updated=a.get("last_updated"),
            images=a.get("images"),
            phones=a.get("phones"),
            traffic_info=a.get("traffic_info"),
            parking_info=a.get("parking_info"),
            fee_info=a.get("fee_info"),
            service_time_info=a.get("service_time_info"),
            visit_duration=a.get("visit_duration"),
            is_free=a.get("is_free"),
            website_url=a.get("website_url"),
            social_media=a.get("social_media"),
            attraction_classes=a.get("attraction_classes"),
            distance_km=a.get("_distance_km"),
            suitable_for=a.get("suitable_for", []),
            activity_types=a.get("activity_types", []),
            features=a.get("features", []),
            family_friendly=a.get("family_friendly"),
            rainy_day_suitable=a.get("rainy_day_suitable"),
            data_confidence=a.get("data_confidence"),
        )


# ---------------------------------------------------------------------- #
# Nearby Attraction Tool
# ---------------------------------------------------------------------- #
class NearbyAttractionInput(BaseModel):
    """Input for finding attractions near a given location."""
    latitude: float = Field(..., description="Center latitude")
    longitude: float = Field(..., description="Center longitude")
    radius_km: float = Field(default=5.0, description="Search radius in kilometers", ge=0.1, le=50)
    category: str = Field("", description="Optional category filter: 文化類, 生態類, 文化資產類, 宗教廟宇類, 藝術類, 商圈商店類, 國家公園類, 國家風景區類, 休閒農業類, 溫泉類, 自然風景類, 遊憩類, 體育健身類, 觀光工廠類, 都會公園類, 森林遊樂區類, 平地森林園區類, 國家自然公園類, 公園綠地類, 觀光遊樂業類, 原住民文化類, 客家文化類, 交通場站類, 水域環境類, 藝文場館類, 生態場館類, 娛樂場館類, 其他")
    limit: int = Field(default=20, description="Maximum results", ge=1, le=100)
    language: str = Field(default="zh-TW", description="Response language")

    @field_validator("latitude")
    @classmethod
    def _validate_lat(cls, v: float) -> float:
        if not -90 <= v <= 90:
            raise ValueError("latitude must be between -90 and 90")
        return v

    @field_validator("longitude")
    @classmethod
    def _validate_lon(cls, v: float) -> float:
        if not -180 <= v <= 180:
            raise ValueError("longitude must be between -180 and 180")
        return v


class NearbyAttractionOutput(BaseModel):
    """Output for nearby attraction search."""
    center_latitude: float
    center_longitude: float
    radius_km: float
    count: int
    results: List[AttractionResult]
    language: str = "zh-TW"


class NearbyAttractionTool(BaseTool):
    """Find attractions near a geographic point using Haversine distance."""

    name = "search_nearby_attractions"
    description = "Find attractions near a given latitude/longitude within a radius (km)"
    input_schema = NearbyAttractionInput
    output_schema = NearbyAttractionOutput

    def __init__(self):
        super().__init__()
        self._dm = dataset_manager

    def _load_dataset(self) -> Dict[str, Any]:
        return self._dm.load_dataset()

    def _load_corrections(self) -> Dict[str, Any]:
        return self._dm.load_corrections()

    def _apply_corrections(self, attraction: Dict[str, Any]) -> Dict[str, Any]:
        return self._dm.apply_corrections(attraction)

    @staticmethod
    def _haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
        return AttractionDatasetManager.haversine_km(lat1, lon1, lat2, lon2)

    def _normalize_city(self, city: str) -> str:
        return self._dm.normalize_city(city)

    def _matches_city(self, attraction: Dict[str, Any], city: str) -> bool:
        return self._dm.matches_city(attraction, city)

    def _matches_category(self, attraction: Dict[str, Any], category: str) -> bool:
        return self._dm.matches_category(attraction, category)

    def execute(self, input: NearbyAttractionInput) -> ToolResult:
        try:
            dataset = self._load_dataset()
        except FileNotFoundError as exc:
            logger.error("Attraction dataset not found: %s", exc)
            return ToolResult.fail(error_type="data_not_found", message="Attraction dataset not found", retryable=False)
        except json.JSONDecodeError as exc:
            logger.error("Failed to parse attraction dataset: %s", exc)
            return ToolResult.fail(error_type="invalid_dataset", message="Failed to parse attraction dataset", retryable=False)
        except Exception as exc:
            logger.exception("Unexpected error loading attraction dataset")
            return ToolResult.fail(error_type="dataset_error", message="Unable to load attraction dataset", retryable=False)

        attractions = dataset.get("attractions", [])
        if not attractions:
            return ToolResult.fail(error_type="invalid_dataset", message="No attractions", retryable=False)

        nearby = []
        for a in attractions:
            lat = a.get("latitude")
            lon = a.get("longitude")
            if lat is None or lon is None:
                continue
            dist = self._haversine_km(input.latitude, input.longitude, lat, lon)
            if dist <= input.radius_km:
                a_copy = a.copy()
                a_copy["_distance_km"] = round(dist, 2)
                nearby.append(a_copy)

        # Sort by distance
        nearby.sort(key=lambda x: x.get("_distance_km", float("inf")))

        # Category filter (now backed by shared _matches_category)
        if input.category:
            nearby = [a for a in nearby if self._matches_category(a, input.category)]

        limited = nearby[:input.limit]

        results = [AttractionsTool._attraction_to_result(a) for a in limited]

        output = NearbyAttractionOutput(
            center_latitude=input.latitude,
            center_longitude=input.longitude,
            radius_km=input.radius_km,
            count=len(results),
            results=results,
            language=input.language,
        )
        return ToolResult.ok(output)


# ---------------------------------------------------------------------- #
# Random Attraction Tool
# ---------------------------------------------------------------------- #
class RandomAttractionInput(BaseModel):
    """Input for random attraction recommendation."""
    city: str = Field("", description="Optional city filter")
    category: str = Field("", description="Optional category filter: 文化類, 生態類, 文化資產類, 宗教廟宇類, 藝術類, 商圈商店類, 國家公園類, 國家風景區類, 休閒農業類, 溫泉類, 自然風景類, 遊憩類, 體育健身類, 觀光工廠類, 都會公園類, 森林遊樂區類, 平地森林園區類, 國家自然公園類, 公園綠地類, 觀光遊樂業類, 原住民文化類, 客家文化類, 交通場站類, 水域環境類, 藝文場館類, 生態場館類, 娛樂場館類, 其他")
    language: str = Field(default="zh-TW", description="Response language")
    is_free: Optional[bool] = Field(None, description="Filter by free admission")


class RandomAttractionOutput(BaseModel):
    """Output for random attraction."""
    attraction: AttractionResult
    language: str = "zh-TW"


class RandomAttractionTool(BaseTool):
    """Recommend a random attraction (optionally weighted by suitability)."""

    name = "get_random_attraction"
    description = "Get a random attraction, optionally filtered by city or category"
    input_schema = RandomAttractionInput
    output_schema = RandomAttractionOutput

    def __init__(self):
        super().__init__()
        self._dm = dataset_manager

    def _load_dataset(self) -> Dict[str, Any]:
        return self._dm.load_dataset()

    def _load_corrections(self) -> Dict[str, Any]:
        return self._dm.load_corrections()

    def _apply_corrections(self, attraction: Dict[str, Any]) -> Dict[str, Any]:
        return self._dm.apply_corrections(attraction)

    @staticmethod
    def _haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
        return AttractionDatasetManager.haversine_km(lat1, lon1, lat2, lon2)

    def _normalize_city(self, city: str) -> str:
        return self._dm.normalize_city(city)

    def _matches_city(self, attraction: Dict[str, Any], city: str) -> bool:
        return self._dm.matches_city(attraction, city)

    def _matches_category(self, attraction: Dict[str, Any], category: str) -> bool:
        return self._dm.matches_category(attraction, category)

    def _weight(self, a: Dict[str, Any]) -> float:
        """Simple weight for random selection: family_suitability + is_free bonus."""
        w = 1.0
        fs = (a.get("family_suitability") or "").lower()
        if fs in ("high", "family_friendly"):
            w += 1.0
        elif fs == "medium":
            w += 0.5
        if a.get("is_free") is True:
            w += 0.5
        return w

    def execute(self, input: RandomAttractionInput) -> ToolResult:
        try:
            dataset = self._load_dataset()
        except FileNotFoundError as exc:
            logger.error("Attraction dataset not found: %s", exc)
            return ToolResult.fail(error_type="data_not_found", message="Attraction dataset not found", retryable=False)
        except json.JSONDecodeError as exc:
            logger.error("Failed to parse attraction dataset: %s", exc)
            return ToolResult.fail(error_type="invalid_dataset", message="Failed to parse attraction dataset", retryable=False)
        except Exception as exc:
            logger.exception("Unexpected error loading attraction dataset")
            return ToolResult.fail(error_type="dataset_error", message="Unable to load attraction dataset", retryable=False)

        attractions = dataset.get("attractions", [])
        if not attractions:
            return ToolResult.fail(error_type="invalid_dataset", message="No attractions", retryable=False)

        # Filter by city if specified
        if input.city:
            search_city = self._normalize_city(input.city)
            attractions = [a for a in attractions if self._matches_city(a, search_city)]

        # Filter by category if specified
        if input.category:
            attractions = [a for a in attractions if self._matches_category(a, input.category)]

        # Filter by is_free if specified
        if input.is_free is not None:
            attractions = [a for a in attractions if a.get("is_free") is input.is_free]

        if not attractions:
            return ToolResult.fail(error_type="not_found", message="No matching attractions", retryable=False)

        # Weighted random choice for fairer/personalized-feeling recommendation
        weights = [self._weight(a) for a in attractions]
        chosen = random.choices(attractions, weights=weights, k=1)[0]

        result = AttractionsTool._attraction_to_result(chosen)
        output = RandomAttractionOutput(attraction=result, language=input.language)
        return ToolResult.ok(output)


# ---------------------------------------------------------------------- #
# Attraction Comparison Tool
# ---------------------------------------------------------------------- #
class AttractionComparisonInput(BaseModel):
    """Input for comparing multiple attractions."""
    attraction_ids: List[str] = Field(..., description="List of attraction IDs to compare", min_length=2, max_length=5)
    language: str = Field(default="zh-TW", description="Response language")


class AttractionComparisonOutput(BaseModel):
    """Output for attraction comparison."""
    comparisons: List[AttractionResult]
    language: str = "zh-TW"


class AttractionComparisonTool(BaseTool):
    """Compare multiple attractions side by side."""

    name = "compare_attractions"
    description = "Compare multiple attractions by their IDs"
    input_schema = AttractionComparisonInput
    output_schema = AttractionComparisonOutput

    def __init__(self):
        super().__init__()
        self._dm = dataset_manager

    def _load_dataset(self) -> Dict[str, Any]:
        return self._dm.load_dataset()

    def _load_corrections(self) -> Dict[str, Any]:
        return self._dm.load_corrections()

    def _apply_corrections(self, attraction: Dict[str, Any]) -> Dict[str, Any]:
        return self._dm.apply_corrections(attraction)

    @staticmethod
    def _haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
        return AttractionDatasetManager.haversine_km(lat1, lon1, lat2, lon2)

    def _normalize_city(self, city: str) -> str:
        return self._dm.normalize_city(city)

    def _matches_city(self, attraction: Dict[str, Any], city: str) -> bool:
        return self._dm.matches_city(attraction, city)

    def _matches_category(self, attraction: Dict[str, Any], category: str) -> bool:
        return self._dm.matches_category(attraction, category)

    def execute(self, input: AttractionComparisonInput) -> ToolResult:
        try:
            dataset = self._load_dataset()
        except FileNotFoundError as exc:
            logger.error("Attraction dataset not found: %s", exc)
            return ToolResult.fail(error_type="data_not_found", message="Attraction dataset not found", retryable=False)
        except json.JSONDecodeError as exc:
            logger.error("Failed to parse attraction dataset: %s", exc)
            return ToolResult.fail(error_type="invalid_dataset", message="Failed to parse attraction dataset", retryable=False)
        except Exception as exc:
            logger.exception("Unexpected error loading attraction dataset")
            return ToolResult.fail(error_type="dataset_error", message="Unable to load attraction dataset", retryable=False)

        attractions = dataset.get("attractions", [])
        by_id = {a.get("id"): a for a in attractions if a.get("id")}

        results = []
        for aid in input.attraction_ids:
            a = by_id.get(aid)
            if not a:
                continue
            results.append(AttractionsTool._attraction_to_result(a))

        output = AttractionComparisonOutput(comparisons=results, language=input.language)
        return ToolResult.ok(output)


# ---------------------------------------------------------------------- #
# Convenience functions
# ---------------------------------------------------------------------- #
def search_attractions(city: str, category: str = "", language: str = "zh-TW", limit: int = 20,
                       district: Optional[str] = None,
                       indoor_outdoor: Optional[str] = None, family_suitability: Optional[str] = None,
                       lat: Optional[float] = None, lon: Optional[float] = None,
                       is_free: Optional[bool] = None, attraction_classes: Optional[List[int]] = None,
                       query: Optional[str] = None, suitable_for: Optional[List[str]] = None,
                       activity_types: Optional[List[str]] = None, features: Optional[List[str]] = None,
                       rainy_day_suitable: Optional[str] = None):
    """Convenience function for direct attraction search."""
    tool = AttractionsTool()
    return tool(AttractionSearchInput(
        city=city, district=district, category=category, language=language, limit=limit,
        indoor_outdoor=indoor_outdoor, family_suitability=family_suitability,
        lat=lat, lon=lon, is_free=is_free, attraction_classes=attraction_classes,
        query=query, suitable_for=suitable_for, activity_types=activity_types,
        features=features, rainy_day_suitable=rainy_day_suitable,
    ))


def search_nearby_attractions(latitude: float, longitude: float, radius_km: float = 5.0,
                               category: str = "", limit: int = 20, language: str = "zh-TW"):
    """Convenience function for nearby attraction search."""
    tool = NearbyAttractionTool()
    return tool(NearbyAttractionInput(
        latitude=latitude, longitude=longitude, radius_km=radius_km,
        category=category, limit=limit, language=language,
    ))


def get_random_attraction(city: str = "", category: str = "", language: str = "zh-TW",
                          is_free: Optional[bool] = None):
    """Convenience function for random attraction."""
    tool = RandomAttractionTool()
    return tool(RandomAttractionInput(city=city, category=category, language=language, is_free=is_free))


def compare_attractions(attraction_ids: List[str], language: str = "zh-TW"):
    """Convenience function for attraction comparison."""
    tool = AttractionComparisonTool()
    return tool(AttractionComparisonInput(attraction_ids=attraction_ids, language=language))
