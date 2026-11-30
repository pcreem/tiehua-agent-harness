"""Event / Activity Search Tool using BaseTool interface.

Supports Taiwan Tourism Bureau Event Open Data format.
Expected dataset: data/processed/events.json (from Event-json.zip)

Sample Event-json record structure:
{
  "Title": "2026 花蓮國際石雕節",
  "StartDate": "2026-07-01",
  "EndDate": "2026-08-31",
  "Location": "花蓮縣石雕園區",
  "City": "花蓮縣",
  "Category": "藝術文化",
  "Description": "...",
  "WebsiteUrl": "...",
  "Organizer": "...",
  "ContactTel": "..."
}
"""

from pathlib import Path
from typing import Dict, Any, List, Optional
import json
from datetime import datetime, date
from pydantic import BaseModel, Field

from src.tools.base import BaseTool, ToolResult

BASE_DIR = Path(__file__).resolve().parent.parent.parent
EVENT_DATASET_PATH = BASE_DIR / "data" / "processed" / "events.json"


class EventSearchInput(BaseModel):
    """Input schema for event search tool."""
    city: Optional[str] = Field(None, description="City name (e.g., Taipei, 台北, 高雄市)")
    category: Optional[str] = Field(None, description="Event category (e.g., 藝術文化, 音樂會, 節慶)")
    start_date: Optional[str] = Field(None, description="Start date filter (YYYY-MM-DD)")
    end_date: Optional[str] = Field(None, description="End date filter (YYYY-MM-DD)")
    language: str = Field(default="zh-TW", description="Response language: zh-TW, en, ja")
    limit: int = Field(default=20, description="Maximum number of results", ge=1, le=100)


class EventResult(BaseModel):
    """Single event result."""
    id: Optional[str] = None
    title: str
    city: str
    district: Optional[str] = None
    location: Optional[str] = None
    category: Optional[str] = None
    start_date: Optional[str] = None
    end_date: Optional[str] = None
    description: Optional[str] = None
    website_url: Optional[str] = None
    organizer: Optional[str] = None
    contact_tel: Optional[str] = None
    source: str = "taiwan-tourism-bureau"


class EventSearchOutput(BaseModel):
    """Output schema for event search tool."""
    city: Optional[str]
    count: int
    results: List[EventResult]
    source: str = "taiwan-tourism-bureau"
    language: str = "zh-TW"
    metadata: Dict[str, Any] = Field(default_factory=dict)


class EventSearchTool(BaseTool):
    """Event / Activity search tool using local dataset."""

    name = "search_events"
    description = "Search events/activities in a city with optional category and date filters"
    input_schema = EventSearchInput
    output_schema = EventSearchOutput

    def __init__(self):
        super().__init__()
        self._dataset_cache = None

    def _load_dataset(self) -> Dict[str, Any]:
        """Load the processed events dataset from JSON file."""
        if self._dataset_cache is not None:
            return self._dataset_cache

        if not EVENT_DATASET_PATH.exists():
            raise FileNotFoundError(f"Event dataset not found: {EVENT_DATASET_PATH}")

        with open(EVENT_DATASET_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)

        self._dataset_cache = data
        return self._dataset_cache

    def _normalize_city(self, city: str) -> str:
        """Normalize city name to standard Chinese."""
        normalized = city.strip().replace("台", "臺")
        city_map = {
            "台北市": "台北市", "臺北市": "台北市",
            "新北市": "新北市",
            "桃園市": "桃園市",
            "台中市": "台中市", "臺中市": "台中市",
            "台南市": "台南市", "臺南市": "台南市",
            "高雄市": "高雄市",
            "基隆市": "基隆市",
            "新竹市": "新竹市",
            "新竹縣": "新竹縣",
            "苗栗縣": "苗栗縣",
            "彰化縣": "彰化縣",
            "南投縣": "南投縣",
            "雲林縣": "雲林縣",
            "嘉義市": "嘉義市", "嘉義縣": "嘉義縣",
            "屏東縣": "屏東縣",
            "宜蘭縣": "宜蘭縣",
            "花蓮縣": "花蓮縣",
            "台東縣": "台東縣",
            "澎湖縣": "澎湖縣",
            "金門縣": "金門縣",
            "連江縣": "連江縣",
        }
        return city_map.get(normalized, normalized)

    def _matches_city(self, event: Dict[str, Any], city: Optional[str]) -> bool:
        """Check if event matches the given city."""
        if not city:
            return True
        event_city = event.get("City", "") or event.get("city", "")
        search_city = self._normalize_city(city)

        if not event_city:
            return False

        if search_city == event_city:
            return True
        if search_city in event_city or event_city in search_city:
            return True

        return False

    def _matches_category(self, event: Dict[str, Any], category: Optional[str]) -> bool:
        """Check if event matches the given category."""
        if not category:
            return True
        event_cat = (event.get("Category") or event.get("category") or "").lower()
        return category.lower() in event_cat

    def _matches_date_range(
        self,
        event: Dict[str, Any],
        start_date: Optional[str],
        end_date: Optional[str],
    ) -> bool:
        """Check if event overlaps with the given date range."""
        if not start_date and not end_date:
            return True

        event_start = event.get("StartDate") or event.get("start_date")
        event_end = event.get("EndDate") or event.get("end_date")

        if not event_start or not event_end:
            return True  # Include events without date info

        try:
            es = datetime.strptime(event_start[:10], "%Y-%m-%d").date()
            ee = datetime.strptime(event_end[:10], "%Y-%m-%d").date()
        except (ValueError, TypeError):
            return True

        if start_date:
            try:
                sd = datetime.strptime(start_date[:10], "%Y-%m-%d").date()
                if ee < sd:
                    return False
            except (ValueError, TypeError):
                pass

        if end_date:
            try:
                ed = datetime.strptime(end_date[:10], "%Y-%m-%d").date()
                if es > ed:
                    return False
            except (ValueError, TypeError):
                pass

        return True

    def execute(self, input: EventSearchInput) -> ToolResult:
        """Execute the event search tool."""
        language = input.language or "zh-TW"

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

        events: List[Dict[str, Any]] = dataset.get("events", dataset.get("Event", []))
        if not events:
            return ToolResult.fail(
                error_type="invalid_dataset",
                message="Dataset contains no events",
                retryable=False,
            )

        # Filter by city
        city_filtered = [e for e in events if self._matches_city(e, input.city)]

        # Filter by category
        if input.category:
            city_filtered = [e for e in city_filtered if self._matches_category(e, input.category)]

        # Filter by date range
        if input.start_date or input.end_date:
            city_filtered = [
                e for e in city_filtered
                if self._matches_date_range(e, input.start_date, input.end_date)
            ]

        # Limit results
        limited = city_filtered[:input.limit]

        # Convert to output format
        results = []
        for e in limited:
            results.append(EventResult(
                id=e.get("EventID") or e.get("id") or e.get("ID"),
                title=e.get("Title") or e.get("title", "未知"),
                city=e.get("City") or e.get("city", ""),
                district=e.get("Town") or e.get("District") or e.get("district"),
                location=e.get("Location") or e.get("location"),
                category=e.get("Category") or e.get("category"),
                start_date=e.get("StartDate") or e.get("start_date"),
                end_date=e.get("EndDate") or e.get("end_date"),
                description=e.get("Description") or e.get("description"),
                website_url=e.get("WebsiteUrl") or e.get("Website") or e.get("website_url"),
                organizer=e.get("Organizer") or e.get("organizer"),
                contact_tel=e.get("ContactTel") or e.get("ContactPhone") or e.get("contact_tel"),
            ))

        output = EventSearchOutput(
            city=self._normalize_city(input.city) if input.city else None,
            count=len(results),
            results=results,
            language=language,
            metadata={
                "dataset_total": len(events),
                "filters_applied": {
                    "city": input.city,
                    "category": input.category,
                    "start_date": input.start_date,
                    "end_date": input.end_date,
                }
            }
        )

        return ToolResult.ok(output)


def search_events(
    city: Optional[str] = None,
    category: Optional[str] = None,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    language: str = "zh-TW",
    limit: int = 20,
) -> dict:
    """Convenience function for direct event search."""
    tool = EventSearchTool()
    result = tool(EventSearchInput(
        city=city,
        category=category,
        start_date=start_date,
        end_date=end_date,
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
