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


if __name__ == "__main__":
    # Quick test
    tool = AttractionsTool()
    from src.tools.attractions import AttractionSearchInput
    result = tool.execute(AttractionSearchInput(city="台北市中正區", category="sightseeing"))
    print(result.success)
    if result.success:
        print(f"Found {result.data.count} results")
        for r in result.data.results[:5]:
            print(f"  {r.name} ({r.district}) [{r.category}]")

def search_attractions(city: str, category: str = "", language: str = "zh-TW", limit: int = 20):
    """Convenience function for direct attraction search."""
    tool = AttractionsTool()
    return tool(AttractionSearchInput(city=city, category=category, language=language, limit=limit))

