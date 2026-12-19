"""Tourism Attraction Search Tool using BaseTool interface.

Provides deterministic search over a structured local dataset.
Dataset is built from Taiwan Tourism Bureau Open Data (377 Taipei attractions).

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
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional, Literal, Set

from pydantic import BaseModel, Field, field_validator

from src.tools.base import BaseTool, ToolResult

from src.data.retrieval import multi_stage_search, parse_query

logger = logging.getLogger(__name__)

BASE_DIR = Path(__file__).resolve().parent.parent.parent
DATASET_PATH = BASE_DIR / "data" / "processed" / "attractions.json"
CORRECTIONS_PATH = BASE_DIR / "data" / "corrections" / "category_corrections.yaml"

# 28 official categories from 交通部觀光署 AttractionClassEnum (including "其他")
# Single source of truth; AttractionCategory is derived from this list.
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

# English city names -> Standard Chinese (integrated into normalization)
SUPPORTED_CITIES_EN = {
    "NewTaipei": "新北市", "Taipei": "臺北市", "Taoyuan": "桃園市",
    "Taichung": "臺中市", "Tainan": "臺南市", "Kaohsiung": "高雄市",
    "Keelung": "基隆市", "Hsinchu": "新竹市", "HsinchuCounty": "新竹縣",
    "Miaoli": "苗栗縣", "Changhua": "彰化縣", "Nantou": "南投縣",
    "Yunlin": "雲林縣", "Chiayi": "嘉義市", "ChiayiCounty": "嘉義縣",
    "Pingtung": "屏東縣", "Yilan": "宜蘭縣", "Hualien": "花蓮縣",
    "Taitung": "臺東縣", "Penghu": "澎湖縣", "Kinmen": "金門縣", "Lienchiang": "連江縣",
}

# Chinese variants -> Standard Chinese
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
}

# Typed literal for input validation — derived from SUPPORTED_CATEGORIES
AttractionCategory = Literal[tuple(SUPPORTED_CATEGORIES)]  # type: ignore[valid-type]

# Taipei district shorthand (without "區" suffix)
_DISTRICT_LIKE = [
    "中正", "大安", "信義", "士林", "北投", "內湖", "南港", "文山", "萬華", "中山", "松山", "大同",
]

_DISTRICT_SUFFIX = "區"

# Taiwan approximate bounding box for data quality validation
_TAIWAN_LAT_MIN = 21.9
_TAIWAN_LAT_MAX = 25.3
_TAIWAN_LON_MIN = 120.0
_TAIWAN_LON_MAX = 122.1

_MISCLASSIFIED_ACCOMMODATION_KEYWORDS = [
    "圖書館", "博物館", "紀念堂", "古蹟", "廟宇", "寺廟", "祠堂",
    "牌坊", "寶塔", "石刻", "碣", "牧馬侯祠", "總兵署", "家廟",
    "節孝坊", "恩榮坊", "將軍第", "秀才厝", "慈德宮", "虛江嘯臥",
    "漢影雲根", "文臺寶塔", "海印寺", "豐蓮山", "邱良功母",
    "陳禎恩榮", "邱良功墓", "文物館", "藝文中心", "文化中心",
]

# Category -> name keywords for negative exclusion (e.g. exclude "溫泉類" also
# filters names containing "溫泉"). Centralized to avoid scattered rules.
_CATEGORY_EXCLUDE_KEYWORDS: Dict[str, List[str]] = {
    "溫泉類": ["溫泉"],
}


class AttractionDatasetManager:
    """Shared data layer: dataset loading, corrections, cache, and geo helpers.

    A single module-level instance is shared across all tools so the dataset is
    loaded once and caches are consistent. Cache invalidation uses file
    modification time so JSON/YAML updates are picked up automatically.

    The raw dataset and the corrected dataset are cached separately so that
    corrections are always applied to the original (raw) data, never to already
    corrected data.
    """

    _instance: Optional["AttractionDatasetManager"] = None
    _lock: threading.Lock = threading.Lock()

    _raw_dataset_cache: Optional[Dict[str, Any]] = None
    _dataset_cache: Optional[Dict[str, Any]] = None  # corrected, derived from raw
    _dataset_mtime: Optional[float] = None
    _corrections_cache: Optional[Dict[str, Any]] = None
    _corrections_mtime: Optional[float] = None
    _id_index: Optional[Dict[str, Dict[str, Any]]] = None

    # City abbreviations that are ambiguous between 市 and 縣.
    # For these, auto-resolution is disabled; the user must type the full name.
    _AMBIGUOUS_CITY_ABBREV = frozenset({"新竹", "嘉義"})

    def __new__(cls) -> "AttractionDatasetManager":
        if cls._instance is None:
            with cls._lock:
                if cls._instance is None:
                    cls._instance = super().__new__(cls)
        return cls._instance

    # ------------------------------------------------------------------ #
    # Dataset loading
    # ------------------------------------------------------------------ #
    def _read_raw_dataset(self) -> Dict[str, Any]:
        """Read the raw JSON dataset from disk. Raises on missing / invalid file."""
        if not DATASET_PATH.exists():
            raise FileNotFoundError(f"Dataset not found: {DATASET_PATH}")
        try:
            with open(DATASET_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
        except json.JSONDecodeError as exc:
            logger.exception("Failed to parse attraction dataset JSON")
            raise
        except OSError as exc:
            logger.exception("Failed to read attraction dataset")
            raise
        return data

    def load_dataset(self) -> Dict[str, Any]:
        """Load the processed attractions dataset (cached, mtime-checked).

        Returns the corrected dataset. Corrections are always applied to the
        raw data read from disk, never to already-corrected data.

        Both the JSON dataset mtime and the YAML corrections mtime are checked;
        if either changes, the corrected cache is rebuilt.
        """
        try:
            current_mtime = os.path.getmtime(DATASET_PATH)
        except OSError:
            current_mtime = None

        # Cache hit: same dataset mtime, same corrections mtime, and we already
        # have a corrected cache.
        if (
            current_mtime is not None
            and self._dataset_cache is not None
            and self._dataset_mtime == current_mtime
            and self._corrections_mtime is not None
        ):
            return self._dataset_cache

        # File missing or unreadable.
        if current_mtime is None:
            if self._dataset_cache is not None:
                # Stale cache is better than nothing; return it rather than fail.
                logger.warning(
                    "Dataset file unreadable (%s); returning stale cache", DATASET_PATH
                )
                return self._dataset_cache
            raise FileNotFoundError(f"Dataset not found: {DATASET_PATH}")

        # Read raw data from disk under lock so concurrent threads don't rebuild
        # the cache simultaneously.
        with self._lock:
            # Re-check inside the lock (another thread may have populated it).
            if (
                self._dataset_cache is not None
                and self._dataset_mtime == current_mtime
                and self._corrections_mtime is not None
            ):
                return self._dataset_cache

            raw_data = self._read_raw_dataset()

            # Re-check mtime after reading; if the file was modified during the
            # read, reload to avoid caching stale data.
            try:
                post_mtime = os.path.getmtime(DATASET_PATH)
            except OSError:
                post_mtime = None
            if post_mtime is not None and post_mtime != current_mtime:
                current_mtime = post_mtime

            # Ensure corrections are loaded (and current) before applying.
            self.load_corrections()

            # Apply corrections to the raw data only.
            attractions = raw_data.get("attractions", [])
            corrected_attractions = [self.apply_corrections(a) for a in attractions]
            corrected_data = dict(raw_data)
            corrected_data["attractions"] = corrected_attractions

            self._raw_dataset_cache = raw_data
            self._dataset_cache = corrected_data
            self._dataset_mtime = current_mtime
            self._id_index = {
                str(a.get("id")): a for a in corrected_attractions if a.get("id")
            }
            logger.debug(
                "Loaded attraction dataset with %d attractions", len(corrected_attractions)
            )
        return self._dataset_cache

    def get_attractions(self) -> List[Dict[str, Any]]:
        return self.load_dataset().get("attractions", [])

    def get_by_id(self, attraction_id: str) -> Optional[Dict[str, Any]]:
        """O(1) lookup by attraction id using the id index."""
        self.load_dataset()  # ensure index is built
        if self._id_index is None:
            return None
        return self._id_index.get(attraction_id)

    # ------------------------------------------------------------------ #
    # Corrections
    # ------------------------------------------------------------------ #
    def load_corrections(self) -> Dict[str, Any]:
        """Load category corrections from YAML file (cached, mtime-checked).

        Distinguishes "file not present" (returns {}, no error) from
        "file present but unparseable" (returns stale cache or {}, with warning).
        """
        try:
            current_mtime = os.path.getmtime(CORRECTIONS_PATH)
        except OSError:
            current_mtime = None

        # Cache hit: same mtime and we already have a corrections cache.
        if (
            current_mtime is not None
            and self._corrections_cache is not None
            and self._corrections_mtime == current_mtime
        ):
            return self._corrections_cache

        # File missing: not an error, just no corrections.
        if current_mtime is None or not CORRECTIONS_PATH.exists():
            if self._corrections_cache is not None:
                # Keep last known good corrections if file was deleted.
                logger.warning(
                    "Corrections file missing (%s); keeping last known corrections",
                    CORRECTIONS_PATH,
                )
                return self._corrections_cache
            self._corrections_cache = {}
            self._corrections_mtime = current_mtime
            return self._corrections_cache

        # File present: attempt to parse. On failure, keep stale cache rather
        # than silently returning empty corrections (which would corrupt data).
        try:
            import yaml

            with open(CORRECTIONS_PATH, "r", encoding="utf-8") as f:
                loaded = yaml.safe_load(f) or {}
        except Exception:
            logger.exception(
                "Failed to parse category corrections YAML; keeping last known corrections"
            )
            if self._corrections_cache is not None:
                return self._corrections_cache
            self._corrections_cache = {}
            self._corrections_mtime = current_mtime
            return self._corrections_cache

        self._corrections_cache = loaded
        self._corrections_mtime = current_mtime
        return self._corrections_cache

    def apply_corrections(self, attraction: Dict[str, Any]) -> Dict[str, Any]:
        """Apply category/tag corrections to an attraction (operates on raw data).

        The input is copied before mutation; the original dict is never modified.
        Corrections are idempotent: explicit ID-based corrections replace fields,
        and keyword-based auto-correction only fires when category is still
        "accommodation" (which changes after the first correction).
        """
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
                # Ordered dedup: preserve existing tag order, append new tags.
                existing_tags: List[str] = []
                seen_tags: Set[str] = set()
                for tag in corrected.get("tags", []):
                    if tag not in seen_tags:
                        seen_tags.add(tag)
                        existing_tags.append(tag)
                for new_tag in ("文化資產", "古蹟"):
                    if new_tag not in seen_tags:
                        seen_tags.add(new_tag)
                        existing_tags.append(new_tag)
                corrected["tags"] = existing_tags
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

    @staticmethod
    def _validate_coordinate(
        value: Any, min_val: float, max_val: float
    ) -> Optional[float]:
        """Validate a coordinate value is a real number within valid range.

        Returns the float value, or None if invalid/missing.
        """
        if value is None:
            return None
        try:
            f = float(value)
        except (TypeError, ValueError):
            return None
        if math.isnan(f) or math.isinf(f):
            return None
        if f < min_val or f > max_val:
            return None
        return f

    # ------------------------------------------------------------------ #
    # City / category matching
    # ------------------------------------------------------------------ #
    def normalize_city(self, city: str) -> str:
        """Normalize city name to standard Chinese (e.g., 台東 -> 臺東縣).

        No substring/fuzzy matching is performed — only exact map lookups and
        exact membership in SUPPORTED_CITIES. This avoids false positives such
        as "新竹" matching both 新竹市 and 新竹縣.
        """
        normalized = city.strip()
        if not normalized:
            return normalized

        # Ambiguous abbreviations (e.g. 新竹 could be 新竹市 or 新竹縣):
        # require explicit input, do not auto-resolve. Check before any map
        # lookup so CITY_NAME_MAP cannot override this.
        normalized_tw = normalized.replace("台", "臺")
        if normalized_tw in self._AMBIGUOUS_CITY_ABBREV:
            return normalized_tw

        # Direct map lookup (includes English names via SUPPORTED_CITIES_EN)
        if normalized in CITY_NAME_MAP:
            return CITY_NAME_MAP[normalized]
        if normalized in SUPPORTED_CITIES_EN:
            return SUPPORTED_CITIES_EN[normalized]

        # 台/臺 normalization
        if normalized_tw in CITY_NAME_MAP:
            return CITY_NAME_MAP[normalized_tw]
        if normalized_tw in SUPPORTED_CITIES_EN:
            return SUPPORTED_CITIES_EN[normalized_tw]
        if normalized_tw in SUPPORTED_CITIES:
            return normalized_tw

        # Strip trailing 市/縣 for short-name match
        short = normalized_tw.replace("市", "").replace("縣", "")
        if short in SUPPORTED_CITIES:
            return short
        short_full = short + "市"
        if short_full in SUPPORTED_CITIES:
            return short_full
        short_full = short + "縣"
        if short_full in SUPPORTED_CITIES:
            return short_full

        # Fallback: return as-is (caller handles unknown)
        return normalized_tw

    def matches_city(self, attraction: Dict[str, Any], city: str) -> bool:
        """Check if attraction matches the given city or district.

        Comparison is exact (no substring). City input matches attraction.city;
        district input (e.g. "中正" or "中正區") matches attraction.district.
        Cities and districts are never confused with each other.
        """
        if not attraction.get("city"):
            return False

        search_city = self.normalize_city(city)
        attraction_city = attraction.get("city") or ""
        attraction_district = attraction.get("district") or ""

        # Direct city match (exact)
        if search_city == attraction_city:
            return True

        # District match (exact, with or without "區" suffix).
        # Only apply when the attraction is in the same city as the search,
        # to avoid cross-city false positives (e.g. "中正" matching a non-Taipei
        # city's 中正區).
        if attraction_district and search_city == attraction_city:
            district_candidates = {
                attraction_district,
                attraction_district.replace(_DISTRICT_SUFFIX, ""),
            }
            if search_city in district_candidates:
                return True
            # Also handle input that already includes "區"
            if search_city + _DISTRICT_SUFFIX == attraction_district:
                return True

        # District-like shorthand: input is a known Taipei district (e.g. "中正"),
        # match Taipei attractions whose district is that district (with "區" appended).
        # Restricted to Taipei to avoid cross-city false positives.
        if search_city in _DISTRICT_LIKE:
            if attraction_city == "臺北市" and attraction_district == search_city + _DISTRICT_SUFFIX:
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
        if isinstance(categories, list) and search_category in categories:
            return True

        # 3. Numeric code match (map category name to code)
        code = ATTRACTION_CLASS_CODE_MAP.get(search_category)
        attraction_classes = attraction.get("attraction_classes", [])
        if code and isinstance(attraction_classes, list) and code in attraction_classes:
            return True

        # 4. Tags match (category names are included in tags)
        tags = attraction.get("tags", [])
        if isinstance(tags, list):
            tags_stripped = [tag.strip() for tag in tags if isinstance(tag, str)]
            if search_category in tags_stripped:
                return True

        return False


# Module-level shared data manager used by all tools.
dataset_manager = AttractionDatasetManager()


# ---------------------------------------------------------------------- #
# Input / output schemas
# ---------------------------------------------------------------------- #


class AttractionSearchInput(BaseModel):
    """Input schema for attraction search tool.

    Simplified to the fields the dataset actually supports:
    - city / districts: location filter (hard constraint)
    - category: exact primary category filter
    - exclude_category: exclude one or more categories (e.g. exclude "溫泉類")
    - query: free-text full-text search over name/description/tags/tags (FTS5)
    - limit: max results
    """

    city: str = Field(default="臺北市", description="City name (e.g., 臺北市, 台北)")
    district: Optional[str] = Field(None, description="Single district name (e.g., 北投區) — kept for backward compat")
    districts: Optional[List[str]] = Field(None, description="Multiple district names (e.g., [大安區, 信義區])")
    category: str = Field(default="", description="Primary category filter: 文化類, 文化資產類, 溫泉類, 遊憩類, 藝文場館類, etc.")
    exclude_category: Optional[List[str]] = Field(None, description="Exclude attractions whose primary category is in this list")
    query: Optional[str] = Field(None, description="Free-text full-text search over name/description/tags/categories")
    attraction_classes: Optional[List[int]] = Field(None, description="Attraction class codes (kept for backward compat)")
    language: str = Field(default="zh-TW", description="Response language: zh-TW, en, ja (pass-through; no auto-translation)")
    limit: int = Field(default=3, description="Maximum number of results to return", ge=1, le=200)

    @field_validator("category")
    @classmethod
    def _validate_category(cls, v: str) -> str:
        if not v or not v.strip():
            return ""
        v = v.strip()
        if v not in SUPPORTED_CATEGORIES:
            raise ValueError(
                f"Invalid category '{v}'. Must be one of: {', '.join(SUPPORTED_CATEGORIES)}"
            )
        return v

    @field_validator("exclude_category")
    @classmethod
    def _validate_exclude_category(cls, v: Optional[List[str]]) -> Optional[List[str]]:
        if not v:
            return None
        cleaned: List[str] = []
        for cat in v:
            if not cat or not cat.strip():
                continue
            cat = cat.strip()
            if cat not in SUPPORTED_CATEGORIES:
                raise ValueError(
                    f"Invalid exclude_category '{cat}'. Must be one of: {', '.join(SUPPORTED_CATEGORIES)}"
                )
            cleaned.append(cat)
        return cleaned or None

    @field_validator("city")
    @classmethod
    def _validate_city(cls, v: str) -> str:
        if not v or not v.strip():
            raise ValueError("city must not be empty")
        return v.strip()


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

    def model_dump_compat(self) -> Dict[str, Any]:
        """Return a plain dict via Pydantic model_dump().

        Prefer this over the legacy dict-style methods (keys/get/__getitem__)
        which mix Dict and Model access patterns.
        """
        return self.model_dump()

    # Legacy dict-style compatibility (kept for existing tests).
    def keys(self):
        return type(self).model_fields.keys()

    def __getitem__(self, key):
        if hasattr(self, key):
            return getattr(self, key)
        raise KeyError(key)

    def __contains__(self, key):
        return hasattr(self, key)

    def get(self, key, default=None):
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
    source: str = "交通部觀光署開放資料"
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

    # --- Thin wrappers delegating to the shared DatasetManager --- #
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

    def _district_matches(self, attraction: Dict[str, Any], districts: Optional[List[str]]) -> bool:
        """Return True if attraction's district is in the allowed districts list.

        Exact match (supports with/without "區" suffix).
        """
        if not districts:
            return True
        ad = attraction.get("district") or ""
        if not ad:
            return False
        ad_base = ad.replace(_DISTRICT_SUFFIX, "")
        for d in districts:
            if not d:
                continue
            db = d.replace(_DISTRICT_SUFFIX, "")
            if ad == d or ad_base == db:
                return True
        return False

    def _category_excluded(self, attraction: Dict[str, Any], exclude_category: Optional[List[str]]) -> bool:
        """Return True if attraction's primary category, categories, or tags match any exclude category."""
        if not exclude_category:
            return False
        # Check primary category
        cat = attraction.get("category") or ""
        if any(c and cat == c for c in exclude_category):
            return True
        # Check categories list
        categories = attraction.get("categories", [])
        if isinstance(categories, list):
            if any(exc and exc in categories for exc in exclude_category):
                return True
        # Check tags
        tags = attraction.get("tags", [])
        if isinstance(tags, list):
            tags_stripped = [str(t).strip() for t in tags if isinstance(t, str)]
            if any(exc and exc in tags_stripped for exc in exclude_category):
                return True
        return False

    def _apply_hard_filters(
        self,
        attractions: List[Dict[str, Any]],
        city: str,
        districts: Optional[List[str]],
        category: Optional[str],
        exclude_category: Optional[List[str]],
        attraction_classes: Optional[List[int]],
    ) -> List[Dict[str, Any]]:
        """Apply all hard filters uniformly to a list of attractions.

        Used by both the FTS and exact-filter paths so results are consistent.
        """
        result: List[Dict[str, Any]] = []
        for a in attractions:
            if not self._matches_city(a, city):
                continue
            if districts and not self._district_matches(a, districts):
                continue
            if exclude_category and self._category_excluded(a, exclude_category):
                continue
            if category and not self._matches_category(a, category):
                continue
            if attraction_classes:
                classes = a.get("attraction_classes", []) or []
                if not any(c in classes for c in attraction_classes):
                    continue
            result.append(a)
        return result

    def _exclude_name_keywords(self, exclude_category: Optional[List[str]]) -> List[str]:
        """根據 exclude_category 推導名稱關鍵字，用於負向排除."""
        if not exclude_category:
            return []
        keywords: List[str] = []
        for cat in exclude_category:
            for k in _CATEGORY_EXCLUDE_KEYWORDS.get(cat, []):
                if k not in keywords:
                    keywords.append(k)
        return keywords

    @staticmethod
    def _clean_name(name: Optional[str]) -> str:
        if not name:
            return "未知"
        return str(name).replace("_", " - ")

    @staticmethod
    def _attraction_to_result(a: Dict[str, Any]) -> AttractionResult:
        return AttractionResult(
            id=a.get("id"),
            name=AttractionsTool._clean_name(a.get("name")),
            city=a.get("city", ""),
            district=a.get("district"),
            category=a.get("category", ""),
            categories=a.get("categories", []),
            tags=a.get("tags", []),
            description=a.get("description"),
            address=a.get("address"),
            latitude=a.get("latitude"),
            longitude=a.get("longitude"),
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

        # Build the list of districts to constrain by (single district + districts list).
        districts: Optional[List[str]] = None
        if input.districts:
            districts = [str(d) for d in input.districts]
        elif input.district:
            districts = [input.district]

        # Filter by city (hard constraint).
        city_filtered = [a for a in attractions if self._matches_city(a, search_city)]

        # Free-text query path: FTS5 multi-stage retrieval over name/description/tags/categories.
        # Hard constraints (city, district, category, attraction_classes, exclude) are
        # applied uniformly as post-filters so FTS and exact paths are consistent.
        # Pass a generous limit to multi_stage_search so that post-FTS hard filters
        # don't reduce the result count below input.limit.
        relaxed_query = False
        if input.query:
            category_filter = input.category if input.category else None
            ms_limit = max(input.limit * 4, 50)
            ms_results = multi_stage_search(
                city_filtered,
                query=input.query,
                district=districts[0] if districts else None,
                category=category_filter,
                limit=ms_limit,
                language=input.language,
            )
            # Apply ALL hard filters uniformly (post-FTS). This ensures districts
            # (all, not just [0]), attraction_classes, exclude_category etc. are honored.
            ms_results = self._apply_hard_filters(
                ms_results,
                city=search_city,
                districts=districts,
                category=category_filter,
                exclude_category=input.exclude_category,
                attraction_classes=input.attraction_classes,
            )
            # If the query returned nothing but a district was specified, fall back to
            # all attractions in that district (minus excluded categories) so the LLM
            # can pick the most relevant ones from the description field.
            if not ms_results and districts:
                relaxed_query = True
                ms_results = self._apply_hard_filters(
                    city_filtered,
                    city=search_city,
                    districts=districts,
                    category=category_filter,
                    exclude_category=input.exclude_category,
                    attraction_classes=input.attraction_classes,
                )
            searched_district = districts[0] if districts else None
            # 負向排除關鍵字：排除類別時，同時過濾名稱包含對應關鍵字的景點。
            exclude_name_keywords = self._exclude_name_keywords(input.exclude_category)
            if exclude_name_keywords:
                ms_results = [
                    a for a in ms_results
                    if not any(k in (a.get("name") or "") for k in exclude_name_keywords)
                ]
            limited = ms_results[:input.limit]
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
                    "districts": districts,
                    "exclude_category": input.exclude_category,
                    "retrieval": "multi_stage",
                    "relaxed_query": relaxed_query,
                }
            )
            return ToolResult.ok(output)

        # --- Exact-filter path (no free-text query) ---
        searched_district = districts[0] if districts else None
        category_filtered = self._apply_hard_filters(
            city_filtered,
            city=search_city,
            districts=districts,
            category=input.category if input.category else None,
            exclude_category=input.exclude_category,
            attraction_classes=input.attraction_classes,
        )

        # 負向排除關鍵字 (exact path).
        exclude_name_keywords = self._exclude_name_keywords(input.exclude_category)
        if exclude_name_keywords:
            category_filtered = [
                a for a in category_filtered
                if not any(k in (a.get("name") or "") for k in exclude_name_keywords)
            ]

        # Limit results.
        limited = category_filtered[:input.limit]

        # Convert to output format.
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
                "districts": districts,
                "exclude_category": input.exclude_category,
                "retrieval": "exact",
            }
        )

        return ToolResult.ok(output)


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

    @field_validator("category")
    @classmethod
    def _validate_category(cls, v: str) -> str:
        if not v or not v.strip():
            return ""
        v = v.strip()
        if v not in SUPPORTED_CATEGORIES:
            raise ValueError(
                f"Invalid category '{v}'. Must be one of: {', '.join(SUPPORTED_CATEGORIES)}"
            )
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
            lat = self._dm._validate_coordinate(a.get("latitude"), -90.0, 90.0)
            lon = self._dm._validate_coordinate(a.get("longitude"), -180.0, 180.0)
            if lat is None or lon is None:
                continue
            # Data quality: skip attractions with coordinates outside Taiwan bounds
            if not (_TAIWAN_LAT_MIN <= lat <= _TAIWAN_LAT_MAX and _TAIWAN_LON_MIN <= lon <= _TAIWAN_LON_MAX):
                continue
            dist = self._haversine_km(input.latitude, input.longitude, lat, lon)
            if dist <= input.radius_km:
                a_copy = a.copy()
                a_copy["_distance_km"] = round(dist, 2)
                nearby.append(a_copy)

        # Sort by distance
        nearby.sort(key=lambda x: x.get("_distance_km", float("inf")))

        # Category filter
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

    @field_validator("category")
    @classmethod
    def _validate_category(cls, v: str) -> str:
        if not v or not v.strip():
            return ""
        v = v.strip()
        if v not in SUPPORTED_CATEGORIES:
            raise ValueError(
                f"Invalid category '{v}'. Must be one of: {', '.join(SUPPORTED_CATEGORIES)}"
            )
        return v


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
        self._rng = random.Random()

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
        """Weight for random selection.

        Strategy:
        - Base weight: 1.0 for every candidate (ensures every attraction has a
          non-zero chance of being selected).
        - Family suitability bonus: high=+1.0, medium=+0.5.
        - Free admission bonus: +0.5.
        - Capped at 3.0 so no single attraction dominates long-term.
        """
        w = 1.0
        fs = (a.get("family_suitability") or "").lower()
        if fs in ("high", "family_friendly"):
            w += 1.0
        elif fs == "medium":
            w += 0.5
        if a.get("is_free") is True:
            w += 0.5
        return min(w, 3.0)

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
        chosen = self._rng.choices(attractions, weights=weights, k=1)[0]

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
    missing_ids: List[str] = Field(default_factory=list, description="Requested IDs that were not found in the dataset")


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
        if not attractions:
            return ToolResult.fail(
                error_type="invalid_dataset", message="No attractions", retryable=False
            )

        results = []
        missing_ids = []
        seen_ids: Set[str] = set()
        for aid in input.attraction_ids:
            if aid in seen_ids:
                continue
            seen_ids.add(aid)
            a = self._dm.get_by_id(aid)
            if not a:
                missing_ids.append(aid)
                continue
            results.append(AttractionsTool._attraction_to_result(a))

        output = AttractionComparisonOutput(
            comparisons=results,
            language=input.language,
            missing_ids=missing_ids,
        )
        return ToolResult.ok(output)


# ---------------------------------------------------------------------- #
# Convenience functions
# ---------------------------------------------------------------------- #
def search_attractions(city: str = "臺北市", category: str = "", language: str = "zh-TW",
                       limit: int = 8, district: Optional[str] = None,
                       districts: Optional[List[str]] = None,
                       exclude_category: Optional[List[str]] = None,
                       attraction_classes: Optional[List[int]] = None,
                       query: Optional[str] = None):
    """Convenience function for direct attraction search."""
    tool = AttractionsTool()
    return tool(AttractionSearchInput(
        city=city, district=district, districts=districts, category=category,
        exclude_category=exclude_category, language=language, limit=limit,
        attraction_classes=attraction_classes, query=query,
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
