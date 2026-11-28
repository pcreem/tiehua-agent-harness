"""Tourism Attraction Search Tool using BaseTool interface.

Provides deterministic search over a structured local dataset.
Dataset is built from Taitung County Government Open Data.
"""

from pathlib import Path
from typing import Dict, Any, List, Optional
import json
from pydantic import BaseModel, Field

from src.tools.base import BaseTool, ToolResult

BASE_DIR = Path(__file__).resolve().parent.parent.parent
DATASET_PATH = BASE_DIR / "data" / "processed" / "attractions.json"
CORRECTIONS_PATH = BASE_DIR / "data" / "corrections" / "category_corrections.yaml"

# Categories from merged official data (schema v2)
SUPPORTED_CATEGORIES = [
    "sightseeing",
    "activity",
    "nature",
    "service",
    "accommodation",
    "food",
]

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


class AttractionSearchInput(BaseModel):
    """Input schema for attraction search tool."""
    city: str = Field(..., description="City name (e.g., Taitung, Taipei, 台東, 台北)")
    category: str = Field("", description="Category: accommodation, activity, sightseeing, food, nature, service")
    language: str = Field(default="zh-TW", description="Response language: zh-TW, en, ja")
    limit: int = Field(default=20, description="Maximum number of results to return", ge=1, le=200)


class AttractionResult(BaseModel):
    """Single attraction result."""
    id: Optional[str] = None
    name: str
    city: str
    district: Optional[str] = None
    category: str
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

    def keys(self):
        """Backward-compatible dict-style .keys() for tests."""
        return self.model_fields.keys()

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


class AttractionsTool(BaseTool):
    """Tourism attraction search tool using local dataset."""

    name = "search_attractions"
    description = "Search attractions in a city by category"
    input_schema = AttractionSearchInput
    output_schema = AttractionSearchOutput

    def __init__(self):
        super().__init__()
        self._dataset_cache = None
        self._corrections_cache = None

    def _load_corrections(self) -> Dict[str, Any]:
        """Load category corrections from YAML file."""
        if self._corrections_cache is not None:
            return self._corrections_cache

        try:
            import yaml
            if CORRECTIONS_PATH.exists():
                with open(CORRECTIONS_PATH, "r", encoding="utf-8") as f:
                    self._corrections_cache = yaml.safe_load(f) or {}
            else:
                self._corrections_cache = {}
        except Exception:
            self._corrections_cache = {}
        return self._corrections_cache

    def _apply_corrections(self, attraction: Dict[str, Any]) -> Dict[str, Any]:
        """Apply category/tag corrections to an attraction."""
        corrections = self._load_corrections()
        attr_id = attraction.get("id")
        if attr_id and attr_id in corrections:
            corrected = attraction.copy()
            corrected.update(corrections[attr_id])
            return corrected
        
        # Auto-correct based on name keywords (fallback)
        name = attraction.get("name", "")
        category = attraction.get("category", "")
        if category == "accommodation":
            misclassified_keywords = [
                "圖書館", "博物館", "紀念堂", "古蹟", "廟宇", "寺廟", "祠堂", 
                "牌坊", "寶塔", "石刻", "碣", "牧馬侯祠", "總兵署", "家廟", 
                "節孝坊", "恩榮坊", "將軍第", "秀才厝", "慈德宮", "虛江嘯臥", 
                "漢影雲根", "文臺寶塔", "海印寺", "豐蓮山", "邱良功母", 
                "陳禎恩榮", "邱良功墓", "文物館", "藝文中心", "文化中心"
            ]
            if any(kw in name for kw in misclassified_keywords):
                corrected = attraction.copy()
                corrected["category"] = "sightseeing"
                # Add appropriate tags
                existing_tags = set(corrected.get("tags", []))
                existing_tags.update(["文化資產", "古蹟"])
                corrected["tags"] = list(existing_tags)
                return corrected
        return attraction

    def _load_dataset(self) -> Dict[str, Any]:
        """Load the processed attractions dataset from JSON file."""
        if self._dataset_cache is not None:
            return self._dataset_cache

        if not DATASET_PATH.exists():
            raise FileNotFoundError(f"Dataset not found: {DATASET_PATH}")

        with open(DATASET_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
        
        # Apply corrections to all attractions
        if "attractions" in data:
            data["attractions"] = [self._apply_corrections(a) for a in data["attractions"]]
        
        self._dataset_cache = data
        return self._dataset_cache

    def _normalize_city(self, city: str) -> str:
        """Normalize city name to standard Chinese (e.g., 台東 -> 臺東縣)."""
        normalized = city.strip()
        # Handle English names
        if normalized in CITY_NAME_MAP:
            return CITY_NAME_MAP[normalized]
        # Handle 台/臺 variants
        normalized = normalized.replace("台", "臺")
        if normalized in CITY_NAME_MAP:
            return CITY_NAME_MAP[normalized]
        # Already standard?
        if normalized in SUPPORTED_CITIES:
            return normalized
        # Try partial match
        for standard in SUPPORTED_CITIES:
            if normalized in standard or standard in normalized:
                return standard
        return normalized

    def _matches_city(self, attraction: Dict[str, Any], city: str) -> bool:
        """Check if attraction matches the given city or district."""
        if not attraction.get("city"):
            return False

        search_city = self._normalize_city(city)
        # Also try original forms
        orig = city.strip().replace("台", "臺")
        attraction_city = attraction["city"]  # Already standard Chinese
        attraction_district = attraction.get("district", "")

        # Direct match
        if search_city == attraction_city or orig == attraction_city:
            return True
        if search_city in attraction_city or attraction_city in search_city:
            return True

        # Match against district (handles queries like "北投" which is a district of Taipei)
        if attraction_district:
            if search_city == attraction_district or orig == attraction_district:
                return True
            if search_city in attraction_district or attraction_district in search_city:
                return True
            if orig in attraction_district or attraction_district in orig:
                return True

        # Also check if search term is a district name directly
        # Common district names
        district_like = ["中正", "大安", "信義", "士林", "北投", "內湖", "南港", "文山", "萬華", "中山", "松山", "大同"]
        for dl in district_like:
            if dl in city or dl in orig:
                if attraction_district and dl in attraction_district:
                    return True

        # Also check if search term matches a known district within a supported city
        for standard in SUPPORTED_CITIES:
            if search_city in standard or standard in search_city:
                if search_city == attraction_district:
                    return True
                if attraction_district and (search_city in attraction_district or attraction_district in search_city):
                    return True

        return False

    def _matches_category(self, attraction: Dict[str, Any], category: str) -> bool:
        """Check if attraction matches the given category."""
        attr_category = attraction.get("category", "").lower()
        search_category = category.lower()

        if attr_category == search_category:
            return True

        # Also check tags
        tags = [tag.lower() for tag in attraction.get("tags", [])]
        if search_category in tags:
            return True

        return False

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
        except FileNotFoundError as e:
            return ToolResult.fail(
                error_type="data_not_found",
                message=str(e),
                retryable=False,
            )
        except json.JSONDecodeError as e:
            return ToolResult.fail(
                error_type="invalid_dataset",
                message=f"Failed to parse dataset: {str(e)}",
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
        # Handle district queries like "台北市中正區", "中正區"
        orig = city.strip().replace("台", "臺")
        district_like = ["中正", "大安", "信義", "士林", "北投", "內湖", "南港", "文山", "萬華", "中山", "松山", "大同"]
        for dl in district_like:
            if dl in orig and ("區" in orig or dl == orig):
                # It's a district query, search in Taipei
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

        # Filter by category if specified
        if input.category:
            category_filtered = [a for a in city_filtered if self._matches_category(a, input.category)]
        else:
            category_filtered = city_filtered

        # Limit results
        limited = category_filtered[:input.limit]

        # Convert to output format
        results = []
        for a in limited:
            results.append(AttractionResult(
                id=a.get("id"),
                name=a.get("name", "未知"),
                city=a.get("city", ""),
                district=a.get("district"),
                category=a.get("category", ""),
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
            ))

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
            }
        )

        return ToolResult.ok(output)


# =============================================================================
# Nearby Attraction Tool (distance-based recommendation)
# =============================================================================

class NearbyAttractionInput(BaseModel):
    """Input for finding attractions near a given location."""
    latitude: float = Field(..., description="Center latitude")
    longitude: float = Field(..., description="Center longitude")
    radius_km: float = Field(default=5.0, description="Search radius in kilometers", ge=0.1, le=50)
    category: str = Field("", description="Optional category filter")
    limit: int = Field(default=20, description="Maximum results", ge=1, le=100)
    language: str = Field(default="zh-TW", description="Response language")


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
        self._dataset_cache = None
        self._corrections_cache = None

    def _load_corrections(self) -> Dict[str, Any]:
        """Load category corrections from YAML file."""
        if self._corrections_cache is not None:
            return self._corrections_cache
        try:
            import yaml
            if CORRECTIONS_PATH.exists():
                with open(CORRECTIONS_PATH, "r", encoding="utf-8") as f:
                    self._corrections_cache = yaml.safe_load(f) or {}
            else:
                self._corrections_cache = {}
        except Exception:
            self._corrections_cache = {}
        return self._corrections_cache

    def _apply_corrections(self, attraction: Dict[str, Any]) -> Dict[str, Any]:
        """Apply category/tag corrections to an attraction."""
        corrections = self._load_corrections()
        attr_id = attraction.get("id")
        if attr_id and attr_id in corrections:
            corrected = attraction.copy()
            corrected.update(corrections[attr_id])
            return corrected
        name = attraction.get("name", "")
        category = attraction.get("category", "")
        if category == "accommodation":
            misclassified_keywords = [
                "圖書館", "博物館", "紀念堂", "古蹟", "廟宇", "寺廟", "祠堂",
                "牌坊", "寶塔", "石刻", "碣", "牧馬侯祠", "總兵署", "家廟",
                "節孝坊", "恩榮坊", "將軍第", "秀才厝", "慈德宮", "虛江嘯臥",
                "漢影雲根", "文臺寶塔", "海印寺", "豐蓮山", "邱良功母",
                "陳禎恩榮", "邱良功墓", "文物館", "藝文中心", "文化中心"
            ]
            if any(kw in name for kw in misclassified_keywords):
                corrected = attraction.copy()
                corrected["category"] = "sightseeing"
                existing_tags = set(corrected.get("tags", []))
                existing_tags.update(["文化資產", "古蹟"])
                corrected["tags"] = list(existing_tags)
                return corrected
        return attraction

    def _load_dataset(self) -> Dict[str, Any]:
        if self._dataset_cache is not None:
            return self._dataset_cache
        if not DATASET_PATH.exists():
            raise FileNotFoundError(f"Dataset not found: {DATASET_PATH}")
        with open(DATASET_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
        if "attractions" in data:
            data["attractions"] = [self._apply_corrections(a) for a in data["attractions"]]
        self._dataset_cache = data
        return self._dataset_cache

    @staticmethod
    def _haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
        """Calculate great-circle distance between two points in kilometers."""
        import math
        R = 6371.0
        lat1_r, lon1_r = math.radians(lat1), math.radians(lon1)
        lat2_r, lon2_r = math.radians(lat2), math.radians(lon2)
        dlat = lat2_r - lat1_r
        dlon = lon2_r - lon1_r
        a = math.sin(dlat / 2) ** 2 + math.cos(lat1_r) * math.cos(lat2_r) * math.sin(dlon / 2) ** 2
        c = 2 * math.asin(math.sqrt(a))
        return R * c

    def execute(self, input: NearbyAttractionInput) -> ToolResult:
        try:
            dataset = self._load_dataset()
        except FileNotFoundError as e:
            return ToolResult.fail(error_type="data_not_found", message=str(e), retryable=False)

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

        # Category filter
        if input.category:
            nearby = [a for a in nearby if self._matches_category(a, input.category)]

        limited = nearby[:input.limit]

        results = []
        for a in limited:
            results.append(AttractionResult(
                id=a.get("id"),
                name=a.get("name", "未知"),
                city=a.get("city", ""),
                district=a.get("district"),
                category=a.get("category", ""),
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
            ))

        output = NearbyAttractionOutput(
            center_latitude=input.latitude,
            center_longitude=input.longitude,
            radius_km=input.radius_km,
            count=len(results),
            results=results,
            language=input.language,
        )
        return ToolResult.ok(output)


# =============================================================================
# Random Attraction Tool
# =============================================================================

class RandomAttractionInput(BaseModel):
    """Input for random attraction recommendation."""
    city: str = Field("", description="Optional city filter")
    category: str = Field("", description="Optional category filter")
    language: str = Field(default="zh-TW", description="Response language")


class RandomAttractionOutput(BaseModel):
    """Output for random attraction."""
    attraction: AttractionResult
    language: str = "zh-TW"


class RandomAttractionTool(BaseTool):
    """Recommend a random attraction."""

    name = "get_random_attraction"
    description = "Get a random attraction, optionally filtered by city or category"
    input_schema = RandomAttractionInput
    output_schema = RandomAttractionOutput

    def __init__(self):
        super().__init__()
        self._dataset_cache = None
        self._corrections_cache = None

    def _load_corrections(self) -> Dict[str, Any]:
        """Load category corrections from YAML file."""
        if self._corrections_cache is not None:
            return self._corrections_cache
        try:
            import yaml
            if CORRECTIONS_PATH.exists():
                with open(CORRECTIONS_PATH, "r", encoding="utf-8") as f:
                    self._corrections_cache = yaml.safe_load(f) or {}
            else:
                self._corrections_cache = {}
        except Exception:
            self._corrections_cache = {}
        return self._corrections_cache

    def _apply_corrections(self, attraction: Dict[str, Any]) -> Dict[str, Any]:
        """Apply category/tag corrections to an attraction."""
        corrections = self._load_corrections()
        attr_id = attraction.get("id")
        if attr_id and attr_id in corrections:
            corrected = attraction.copy()
            corrected.update(corrections[attr_id])
            return corrected
        name = attraction.get("name", "")
        category = attraction.get("category", "")
        if category == "accommodation":
            misclassified_keywords = [
                "圖書館", "博物館", "紀念堂", "古蹟", "廟宇", "寺廟", "祠堂",
                "牌坊", "寶塔", "石刻", "碣", "牧馬侯祠", "總兵署", "家廟",
                "節孝坊", "恩榮坊", "將軍第", "秀才厝", "慈德宮", "虛江嘯臥",
                "漢影雲根", "文臺寶塔", "海印寺", "豐蓮山", "邱良功母",
                "陳禎恩榮", "邱良功墓", "文物館", "藝文中心", "文化中心"
            ]
            if any(kw in name for kw in misclassified_keywords):
                corrected = attraction.copy()
                corrected["category"] = "sightseeing"
                existing_tags = set(corrected.get("tags", []))
                existing_tags.update(["文化資產", "古蹟"])
                corrected["tags"] = list(existing_tags)
                return corrected
        return attraction

    def _load_dataset(self) -> Dict[str, Any]:
        if self._dataset_cache is not None:
            return self._dataset_cache
        if not DATASET_PATH.exists():
            raise FileNotFoundError(f"Dataset not found: {DATASET_PATH}")
        with open(DATASET_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
        if "attractions" in data:
            data["attractions"] = [self._apply_corrections(a) for a in data["attractions"]]
        self._dataset_cache = data
        return self._dataset_cache

    def execute(self, input: RandomAttractionInput) -> ToolResult:
        import random
        try:
            dataset = self._load_dataset()
        except FileNotFoundError as e:
            return ToolResult.fail(error_type="data_not_found", message=str(e), retryable=False)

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

        if not attractions:
            return ToolResult.fail(error_type="not_found", message="No matching attractions", retryable=False)

        chosen = random.choice(attractions)

        result = AttractionResult(
            id=chosen.get("id"),
            name=chosen.get("name", "未知"),
            city=chosen.get("city", ""),
            district=chosen.get("district"),
            category=chosen.get("category", ""),
            tags=chosen.get("tags", []),
            description=chosen.get("description"),
            address=chosen.get("address"),
            latitude=chosen.get("latitude"),
            longitude=chosen.get("longitude"),
            family_suitability=chosen.get("family_suitability"),
            indoor_outdoor=chosen.get("indoor_outdoor"),
            source=chosen.get("source"),
            source_url=chosen.get("source_url"),
            last_updated=chosen.get("last_updated"),
            images=chosen.get("images"),
            phones=chosen.get("phones"),
            traffic_info=chosen.get("traffic_info"),
            parking_info=chosen.get("parking_info"),
            fee_info=chosen.get("fee_info"),
            service_time_info=chosen.get("service_time_info"),
            visit_duration=chosen.get("visit_duration"),
            is_free=chosen.get("is_free"),
            website_url=chosen.get("website_url"),
            social_media=chosen.get("social_media"),
            attraction_classes=chosen.get("attraction_classes"),
        )

        output = RandomAttractionOutput(attraction=result, language=input.language)
        return ToolResult.ok(output)


# =============================================================================
# Attraction Comparison Tool
# =============================================================================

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
        self._dataset_cache = None
        self._corrections_cache = None

    def _load_corrections(self) -> Dict[str, Any]:
        """Load category corrections from YAML file."""
        if self._corrections_cache is not None:
            return self._corrections_cache
        try:
            import yaml
            if CORRECTIONS_PATH.exists():
                with open(CORRECTIONS_PATH, "r", encoding="utf-8") as f:
                    self._corrections_cache = yaml.safe_load(f) or {}
            else:
                self._corrections_cache = {}
        except Exception:
            self._corrections_cache = {}
        return self._corrections_cache

    def _apply_corrections(self, attraction: Dict[str, Any]) -> Dict[str, Any]:
        """Apply category/tag corrections to an attraction."""
        corrections = self._load_corrections()
        attr_id = attraction.get("id")
        if attr_id and attr_id in corrections:
            corrected = attraction.copy()
            corrected.update(corrections[attr_id])
            return corrected
        name = attraction.get("name", "")
        category = attraction.get("category", "")
        if category == "accommodation":
            misclassified_keywords = [
                "圖書館", "博物館", "紀念堂", "古蹟", "廟宇", "寺廟", "祠堂",
                "牌坊", "寶塔", "石刻", "碣", "牧馬侯祠", "總兵署", "家廟",
                "節孝坊", "恩榮坊", "將軍第", "秀才厝", "慈德宮", "虛江嘯臥",
                "漢影雲根", "文臺寶塔", "海印寺", "豐蓮山", "邱良功母",
                "陳禎恩榮", "邱良功墓", "文物館", "藝文中心", "文化中心"
            ]
            if any(kw in name for kw in misclassified_keywords):
                corrected = attraction.copy()
                corrected["category"] = "sightseeing"
                existing_tags = set(corrected.get("tags", []))
                existing_tags.update(["文化資產", "古蹟"])
                corrected["tags"] = list(existing_tags)
                return corrected
        return attraction

    def _load_dataset(self) -> Dict[str, Any]:
        if self._dataset_cache is not None:
            return self._dataset_cache
        if not DATASET_PATH.exists():
            raise FileNotFoundError(f"Dataset not found: {DATASET_PATH}")
        with open(DATASET_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
        if "attractions" in data:
            data["attractions"] = [self._apply_corrections(a) for a in data["attractions"]]
        self._dataset_cache = data
        return self._dataset_cache

    def execute(self, input: AttractionComparisonInput) -> ToolResult:
        try:
            dataset = self._load_dataset()
        except FileNotFoundError as e:
            return ToolResult.fail(error_type="data_not_found", message=str(e), retryable=False)

        attractions = dataset.get("attractions", [])
        by_id = {a.get("id"): a for a in attractions if a.get("id")}

        results = []
        for aid in input.attraction_ids:
            a = by_id.get(aid)
            if not a:
                continue
            results.append(AttractionResult(
                id=a.get("id"),
                name=a.get("name", "未知"),
                city=a.get("city", ""),
                district=a.get("district"),
                category=a.get("category", ""),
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
            ))

        output = AttractionComparisonOutput(comparisons=results, language=input.language)
        return ToolResult.ok(output)


# =============================================================================
# Convenience functions
# =============================================================================

def search_attractions(city: str, category: str = "", language: str = "zh-TW", limit: int = 20):
    """Convenience function for direct attraction search."""
    tool = AttractionsTool()
    return tool(AttractionSearchInput(city=city, category=category, language=language, limit=limit))


def search_nearby_attractions(latitude: float, longitude: float, radius_km: float = 5.0,
                               category: str = "", limit: int = 20, language: str = "zh-TW"):
    """Convenience function for nearby attraction search."""
    tool = NearbyAttractionTool()
    return tool(NearbyAttractionInput(latitude=latitude, longitude=longitude,
                                       radius_km=radius_km, category=category,
                                       limit=limit, language=language))


def get_random_attraction(city: str = "", category: str = "", language: str = "zh-TW"):
    """Convenience function for random attraction."""
    tool = RandomAttractionTool()
    return tool(RandomAttractionInput(city=city, category=category, language=language))


def compare_attractions(attraction_ids: List[str], language: str = "zh-TW"):
    """Convenience function for attraction comparison."""
    tool = AttractionComparisonTool()
    return tool(AttractionComparisonInput(attraction_ids=attraction_ids, language=language))

