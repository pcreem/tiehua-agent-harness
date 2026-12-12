"""Restaurant / Dining Search Tool using BaseTool interface.

Supports Taiwan Tourism Bureau Restaurant Open Data format.
Expected dataset: data/processed/restaurants.json (from Restaurant-json.zip)

Sample Restaurant-json record structure:
{
  "Name": "鼎王麻辣鴛鴦火鍋",
  "Address": "台北市中山區松江路37號",
  "Tel": "02-2507-8123",
  "ZipCode": "104",
  "Town": "中山區",
  "City": "台北市",
  "Category": "火鍋",
  "Price": "500-1000",
  "Px": 25.0456,   # latitude
  "Py": 121.5243,  # longitude
  "WebsiteUrl": "...",
  "RestaurantIntro": "...",
  "Opentime": "...",
  "ParkingInfo": "..."
}
"""

from pathlib import Path
from typing import Dict, Any, List, Optional
import json
import re
from pydantic import BaseModel, Field

from src.tools.base import BaseTool, ToolResult


def _safe_str(v: Any, default: str = "") -> str:
    if v is None:
        return default
    return str(v).strip()

BASE_DIR = Path(__file__).resolve().parent.parent.parent
RESTAURANT_DATASET_PATH = BASE_DIR / "data" / "processed" / "restaurants.json"


class RestaurantSearchInput(BaseModel):
    """Input schema for restaurant search tool."""
    city: str = Field(..., description="City name (e.g., Taipei, 台北, 高雄市)")
    district: Optional[str] = Field(None, description="District name (e.g., 中正區, 士林區)")
    category: Optional[str] = Field(None, description="Restaurant category (e.g., 火鍋, 中餐, 西餐, 小吃)")
    min_price: Optional[int] = Field(None, description="Minimum price per person (NTD)")
    max_price: Optional[int] = Field(None, description="Maximum price per person (NTD)")
    language: str = Field(default="zh-TW", description="Response language: zh-TW, en, ja")
    limit: int = Field(default=20, description="Maximum number of results", ge=1, le=100)


class RestaurantResult(BaseModel):
    """Single restaurant result."""
    id: Optional[str] = None
    name: str
    city: str
    district: Optional[str] = None
    address: Optional[str] = None
    tel: Optional[str] = None
    category: Optional[str] = None
    price_range: Optional[str] = None
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    website_url: Optional[str] = None
    description: Optional[str] = None
    opentime: Optional[str] = None
    parking_info: Optional[str] = None
    source: str = "taiwan-tourism-bureau"


class RestaurantSearchOutput(BaseModel):
    """Output schema for restaurant search tool."""
    city: str
    count: int
    results: List[RestaurantResult]
    source: str = "taiwan-tourism-bureau"
    language: str = "zh-TW"
    metadata: Dict[str, Any] = Field(default_factory=dict)


class RestaurantSearchTool(BaseTool):
    """Restaurant / Dining search tool using local dataset."""

    name = "search_restaurants"
    description = "Search restaurants in a city with optional category and price filters"
    input_schema = RestaurantSearchInput
    output_schema = RestaurantSearchOutput

    def __init__(self):
        super().__init__()
        self._dataset_cache = None

    def _load_dataset(self) -> Dict[str, Any]:
        """Load the processed restaurants dataset from JSON file."""
        if self._dataset_cache is not None:
            return self._dataset_cache

        if not RESTAURANT_DATASET_PATH.exists():
            raise FileNotFoundError(f"Restaurant dataset not found: {RESTAURANT_DATASET_PATH}")

        with open(RESTAURANT_DATASET_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)

        self._dataset_cache = data
        return self._dataset_cache

    def _normalize_city(self, city: str) -> str:
        """Normalize city name to standard Chinese."""
        normalized = city.strip()
        city_map = {}
        for standard in [
            "台北市", "新北市", "桃園市", "台中市", "台南市", "高雄市",
            "基隆市", "新竹市", "新竹縣", "苗栗縣", "彰化縣", "南投縣",
            "雲林縣", "嘉義市", "嘉義縣", "屏東縣", "宜蘭縣", "花蓮縣",
            "台東縣", "澎湖縣", "金門縣", "連江縣",
        ]:
            city_map[standard] = standard
            city_map[standard.replace("台", "臺")] = standard
            short = standard.replace("市", "").replace("縣", "")
            city_map[short] = standard
            city_map[short.replace("台", "臺")] = standard

        if normalized in city_map:
            return city_map[normalized]
        for standard in city_map.values():
            if normalized in standard or standard in normalized:
                return standard
        return normalized

    def _matches_city(self, restaurant: Dict[str, Any], city: str) -> bool:
        """Check if restaurant matches the given city."""
        rest_city = _safe_str(restaurant.get("City") or restaurant.get("city"))
        rest_town = _safe_str(restaurant.get("Town") or restaurant.get("town"))
        search_city = self._normalize_city(city)

        if not rest_city:
            return False

        # Normalize both sides for 台/臺 variant comparison
        rc = rest_city.replace("臺", "台")
        sc = search_city.replace("臺", "台")

        if sc == rc:
            return True
        if sc in rc or rc in sc:
            return True
        # District-level match (e.g. "松山區" within Taipei)
        rt = rest_town.replace("臺", "台")
        if rt and sc == rt:
            return True
        if rt and (sc in rt or rt in sc):
            return True

        return False

    def _parse_price_range(self, price_str: Optional[str]) -> Optional[tuple]:
        """Parse price range string like '500-1000' into (min, max)."""
        if not price_str:
            return None
        price_str = str(price_str).strip()
        numbers = re.findall(r'\d+', price_str.replace(',', ''))
        if len(numbers) >= 2:
            return (int(numbers[0]), int(numbers[1]))
        elif len(numbers) == 1:
            return (int(numbers[0]), int(numbers[0]))
        return None

    def execute(self, input: RestaurantSearchInput) -> ToolResult:
        """Execute the restaurant search tool."""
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

        restaurants: List[Dict[str, Any]] = dataset.get("restaurants", dataset.get("Restaurant", []))
        if not restaurants:
            return ToolResult.fail(
                error_type="invalid_dataset",
                message="Dataset contains no restaurants",
                retryable=False,
            )

        # Filter by city
        city_filtered = [r for r in restaurants if self._matches_city(r, city)]

        # Filter by district: explicit district required; no match -> empty result.
        district = input.district
        searched_district = None
        if district:
            district_filtered = [
                r for r in city_filtered
                if _safe_str(r.get("district") or r.get("Town") or r.get("town")) == district
            ]
            if district_filtered:
                city_filtered = district_filtered
                searched_district = district
            else:
                city_filtered = []

        # Filter by category
        if input.category:
            cat_filtered = []
            for r in city_filtered:
                r_cat = (r.get("Category") or r.get("category") or "").lower()
                if input.category.lower() in r_cat:
                    cat_filtered.append(r)
            city_filtered = cat_filtered

        # Filter by price range
        if input.min_price is not None or input.max_price is not None:
            price_filtered = []
            for r in city_filtered:
                price_range = self._parse_price_range(
                    r.get("Price", "") or r.get("price", "")
                )
                if price_range is None:
                    continue
                p_min, p_max = price_range
                user_min = input.min_price or 0
                user_max = input.max_price or float("inf")
                if p_max >= user_min and p_min <= user_max:
                    price_filtered.append(r)
            city_filtered = price_filtered

        # Limit results
        limited = city_filtered[:input.limit]

        # Convert to output format
        results = []
        for r in limited:
            lat = r.get("Px") or r.get("latitude") or r.get("Lat")
            lon = r.get("Py") or r.get("longitude") or r.get("Lon")
            try:
                lat = float(lat) if lat is not None else None
            except (ValueError, TypeError):
                lat = None
            try:
                lon = float(lon) if lon is not None else None
            except (ValueError, TypeError):
                lon = None

            results.append(RestaurantResult(
                id=r.get("RestaurantID") or r.get("id") or r.get("ID"),
                name=r.get("Name") or r.get("name", "未知"),
                city=r.get("City") or r.get("city", ""),
                district=r.get("Town") or r.get("District") or r.get("district"),
                address=r.get("Address") or r.get("address"),
                tel=r.get("Tel") or r.get("Phone") or r.get("tel"),
                category=r.get("Category") or r.get("category"),
                price_range=r.get("Price") or r.get("PriceRange") or r.get("price"),
                latitude=lat,
                longitude=lon,
                website_url=r.get("WebsiteUrl") or r.get("Website") or r.get("website_url"),
                description=r.get("RestaurantIntro") or r.get("Description") or r.get("description"),
                opentime=r.get("Opentime") or r.get("opentime"),
                parking_info=r.get("ParkingInfo") or r.get("parking_info"),
            ))

        output = RestaurantSearchOutput(
            city=self._normalize_city(city),
            count=len(results),
            results=results,
            language=language,
            metadata={
                "dataset_total": len(restaurants),
                "filters_applied": {
                    "category": input.category,
                    "min_price": input.min_price,
                    "max_price": input.max_price,
                    "district": input.district,
                },
                "searched_district": searched_district,
            }
        )

        return ToolResult.ok(output)


def search_restaurants(
    city: str,
    category: Optional[str] = None,
    min_price: Optional[int] = None,
    max_price: Optional[int] = None,
    language: str = "zh-TW",
    limit: int = 20,
    district: Optional[str] = None,
) -> dict:
    """Convenience function for direct restaurant search."""
    tool = RestaurantSearchTool()
    result = tool(RestaurantSearchInput(
        city=city,
        category=category,
        min_price=min_price,
        max_price=max_price,
        language=language,
        limit=limit,
        district=district,
    ))
    if result.success:
        data = result.data.model_dump()
        data["success"] = True
        return data
    else:
        return {
            "success": False,
            "error_type": result.error.type,
            "message": result.error.message,
        }
