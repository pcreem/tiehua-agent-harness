"""Hotel / Accommodation Search Tool using BaseTool interface.

Supports Taiwan Tourism Bureau Hotel Open Data format.
Expected dataset: data/processed/hotels.json (from Hotel-json.zip)

Sample Hotel-json record structure:
{
  "HotelName": "香格里拉遠東國際大飯店",
  "Address": "台北市松山區民生東路三段56號",
  "Tel": "02-8771-3131",
  "ZipCode": "105",
  "Town": "松山區",
  "City": "台北市",
  "RatingStar": 5,
  "Price": "3000-8000",
  "Px": 25.0416,   # latitude
  "Py": 121.5663,  # longitude
  "WebsiteUrl": "...",
  "HotelIntro": "...",
  "Facility": "...",
  "RoomType": "..."
}
"""

from pathlib import Path
from typing import Dict, Any, List, Optional
import json
from pydantic import BaseModel, Field

from src.tools.base import BaseTool, ToolResult


def _safe_str(v: Any, default: str = "") -> str:
    if v is None:
        return default
    return str(v).strip()

BASE_DIR = Path(__file__).resolve().parent.parent.parent
HOTEL_DATASET_PATH = BASE_DIR / "data" / "processed" / "hotels.json"


class HotelSearchInput(BaseModel):
    """Input schema for hotel search tool."""
    city: str = Field(..., description="City name (e.g., Taipei, 台北, 高雄市)")
    min_price: Optional[int] = Field(None, description="Minimum price per night (NTD)")
    max_price: Optional[int] = Field(None, description="Maximum price per night (NTD)")
    min_star: Optional[int] = Field(None, description="Minimum star rating (1-5)")
    language: str = Field(default="zh-TW", description="Response language: zh-TW, en, ja")
    limit: int = Field(default=20, description="Maximum number of results", ge=1, le=100)


class HotelResult(BaseModel):
    """Single hotel result."""
    id: Optional[str] = None
    name: str
    city: str
    district: Optional[str] = None
    address: Optional[str] = None
    tel: Optional[str] = None
    rating_star: Optional[int] = None
    price_range: Optional[str] = None
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    website_url: Optional[str] = None
    description: Optional[str] = None
    facility: Optional[str] = None
    room_type: Optional[str] = None
    source: str = "taiwan-tourism-bureau"


class HotelSearchOutput(BaseModel):
    """Output schema for hotel search tool."""
    city: str
    count: int
    results: List[HotelResult]
    source: str = "taiwan-tourism-bureau"
    language: str = "zh-TW"
    metadata: Dict[str, Any] = Field(default_factory=dict)


class HotelSearchTool(BaseTool):
    """Hotel / Accommodation search tool using local dataset."""

    name = "search_hotels"
    description = "Search hotels/accommodations in a city with optional price and star filters"
    input_schema = HotelSearchInput
    output_schema = HotelSearchOutput

    def __init__(self):
        super().__init__()
        self._dataset_cache = None

    def _load_dataset(self) -> Dict[str, Any]:
        """Load the processed hotels dataset from JSON file."""
        if self._dataset_cache is not None:
            return self._dataset_cache

        if not HOTEL_DATASET_PATH.exists():
            raise FileNotFoundError(f"Hotel dataset not found: {HOTEL_DATASET_PATH}")

        with open(HOTEL_DATASET_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)

        self._dataset_cache = data
        return self._dataset_cache

    def _normalize_city(self, city: str) -> str:
        """Normalize city name to standard Chinese."""
        normalized = city.strip()
        # Build lookup: both 台 and 臺 variants map to standard "台X市" form
        city_map = {}
        for standard in [
            "台北市", "新北市", "桃園市", "台中市", "台南市", "高雄市",
            "基隆市", "新竹市", "新竹縣", "苗栗縣", "彰化縣", "南投縣",
            "雲林縣", "嘉義市", "嘉義縣", "屏東縣", "宜蘭縣", "花蓮縣",
            "台東縣", "澎湖縣", "金門縣", "連江縣",
        ]:
            city_map[standard] = standard
            # 臺 variant
            city_map[standard.replace("台", "臺")] = standard
            # Short form (no 市/縣)
            short = standard.replace("市", "").replace("縣", "")
            city_map[short] = standard
            city_map[short.replace("台", "臺")] = standard

        if normalized in city_map:
            return city_map[normalized]
        # Partial match fallback
        for standard, _ in city_map.items():
            if normalized in standard or standard in normalized:
                return standard
        return normalized

    def _matches_city(self, hotel: Dict[str, Any], city: str) -> bool:
        """Check if hotel matches the given city."""
        hotel_city = _safe_str(hotel.get("City") or hotel.get("city"))
        hotel_town = _safe_str(hotel.get("Town") or hotel.get("town"))
        search_city = self._normalize_city(city)

        if not hotel_city:
            return False

        # Normalize both sides for 台/臺 variant comparison
        hc = hotel_city.replace("臺", "台")
        sc = search_city.replace("臺", "台")

        if sc == hc:
            return True
        if sc in hc or hc in sc:
            return True
        # District-level match (e.g. "松山區" within Taipei)
        ht = hotel_town.replace("臺", "台")
        if ht and sc == ht:
            return True
        if ht and (sc in ht or ht in sc):
            return True

        return False

    def _parse_price_range(self, price_str: Optional[str]) -> Optional[tuple]:
        """Parse price range string like '3000-8000' into (min, max)."""
        if not price_str:
            return None
        price_str = str(price_str).strip()
        # Try to extract numbers
        import re
        numbers = re.findall(r'\d+', price_str.replace(',', ''))
        if len(numbers) >= 2:
            return (int(numbers[0]), int(numbers[1]))
        elif len(numbers) == 1:
            return (int(numbers[0]), int(numbers[0]))
        return None

    def execute(self, input: HotelSearchInput) -> ToolResult:
        """Execute the hotel search tool."""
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

        hotels: List[Dict[str, Any]] = dataset.get("hotels", dataset.get("Hotel", []))
        if not hotels:
            return ToolResult.fail(
                error_type="invalid_dataset",
                message="Dataset contains no hotels",
                retryable=False,
            )

        # Filter by city
        city_filtered = [h for h in hotels if self._matches_city(h, city)]

        # Filter by district (landmark-based proximity, e.g. 左營高鐵站 -> 左營區/鼓山區/三民區)
        if input.district:
            district_filtered = []
            for h in city_filtered:
                h_district = h.get("Town") or h.get("District") or h.get("district") or ""
                if h_district and input.district in h_district:
                    district_filtered.append(h)
            if district_filtered:
                city_filtered = district_filtered

        # Filter by price range
        if input.min_price is not None or input.max_price is not None:
            price_filtered = []
            for h in city_filtered:
                price_range = self._parse_price_range(
                    h.get("price_range") or h.get("Price") or h.get("price", "")
                )
                if price_range is None:
                    continue
                p_min, p_max = price_range
                # Strict budget check: hotel's max price must be within user's max,
                # and hotel's min price must be at or above user's min (if specified).
                user_min = input.min_price or 0
                user_max = input.max_price if input.max_price is not None else float("inf")
                if p_min >= user_min and p_max <= user_max:
                    price_filtered.append(h)
            city_filtered = price_filtered

        # Filter by star rating
        if input.min_star is not None:
            star_filtered = []
            for h in city_filtered:
                stars = h.get("RatingStar") or h.get("rating") or h.get("rating_star")
                if stars is not None:
                    try:
                        if int(stars) >= input.min_star:
                            star_filtered.append(h)
                    except (ValueError, TypeError):
                        pass
            city_filtered = star_filtered

        # Limit results
        limited = city_filtered[:input.limit]

        # Convert to output format
        results = []
        for h in limited:
            lat = h.get("Px") or h.get("latitude") or h.get("Lat")
            lon = h.get("Py") or h.get("longitude") or h.get("Lon")
            try:
                lat = float(lat) if lat is not None else None
            except (ValueError, TypeError):
                lat = None
            try:
                lon = float(lon) if lon is not None else None
            except (ValueError, TypeError):
                lon = None

            results.append(HotelResult(
                id=h.get("HotelID") or h.get("id") or h.get("ID"),
                name=h.get("HotelName") or h.get("Name") or h.get("name", "未知"),
                city=h.get("City") or h.get("city", ""),
                district=h.get("Town") or h.get("District") or h.get("district"),
                address=h.get("Address") or h.get("address"),
                tel=h.get("Tel") or h.get("Phone") or h.get("tel"),
                rating_star=int(h.get("RatingStar") or h.get("rating") or h.get("rating_star") or 0) if (h.get("RatingStar") is not None or h.get("rating") is not None or h.get("rating_star") is not None) else None,
                price_range=h.get("Price") or h.get("PriceRange") or h.get("price") or h.get("price_range"),
                latitude=lat,
                longitude=lon,
                website_url=h.get("WebsiteUrl") or h.get("Website") or h.get("website_url"),
                description=h.get("HotelIntro") or h.get("Description") or h.get("description"),
                facility=h.get("Facility") or h.get("facility"),
                room_type=h.get("RoomType") or h.get("room_type"),
            ))

        output = HotelSearchOutput(
            city=self._normalize_city(city),
            count=len(results),
            results=results,
            language=language,
            metadata={
                "dataset_total": len(hotels),
                "filters_applied": {
                    "min_price": input.min_price,
                    "max_price": input.max_price,
                    "min_star": input.min_star,
                }
            }
        )

        return ToolResult.ok(output)


def search_hotels(
    city: str,
    min_price: Optional[int] = None,
    max_price: Optional[int] = None,
    min_star: Optional[int] = None,
    language: str = "zh-TW",
    limit: int = 20,
) -> dict:
    """Convenience function for direct hotel search."""
    tool = HotelSearchTool()
    result = tool(HotelSearchInput(
        city=city,
        min_price=min_price,
        max_price=max_price,
        min_star=min_star,
        language=language,
        limit=limit,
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
