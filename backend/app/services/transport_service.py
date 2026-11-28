"""Transport service (spec Section 6 / 7)."""

from app.integrations.osrm import OsrmClient
from app.schemas.transport import RouteResult, TransportRequest, TransportResponse

# Full 22 Taiwan counties/cities coordinate map
COUNTY_COORDS = {
    "台北": (25.0330, 121.5654), "台北市": (25.0330, 121.5654), "臺北市": (25.0330, 121.5654),
    "新北": (25.0129, 121.4653), "新北市": (25.0129, 121.4653),
    "桃園": (24.9936, 121.3011), "桃園市": (24.9936, 121.3011),
    "台中": (24.1469, 120.6839), "台中市": (24.1469, 120.6839), "臺中市": (24.1469, 120.6839),
    "台南": (22.9998, 120.2271), "台南市": (22.9998, 120.2271), "臺南市": (22.9998, 120.2271),
    "高雄": (22.6273, 120.3014), "高雄市": (22.6273, 120.3014),
    "基隆": (25.1285, 121.7419), "基隆市": (25.1285, 121.7419),
    "新竹": (24.8035, 120.9699), "新竹市": (24.8035, 120.9699),
    "新竹縣": (24.7964, 121.0315),
    "苗栗": (24.5670, 120.8214), "苗栗縣": (24.5670, 120.8214),
    "彰化": (24.0751, 120.5483), "彰化縣": (24.0751, 120.5483),
    "南投": (23.9651, 120.6832), "南投縣": (23.9651, 120.6832),
    "雲林": (23.7102, 120.4324), "雲林縣": (23.7102, 120.4324),
    "嘉義": (23.4801, 120.4490), "嘉義市": (23.4801, 120.4490),
    "嘉義縣": (23.4666, 120.4516),
    "屏東": (22.6725, 120.4935), "屏東縣": (22.6725, 120.4935),
    "宜蘭": (24.4571, 121.7443), "宜蘭縣": (24.4571, 121.7443),
    "花蓮": (23.9884, 121.6061), "花蓮縣": (23.9884, 121.6061),
    "台東": (22.7556, 121.1395), "臺東": (22.7556, 121.1395), "台東縣": (22.7556, 121.1395), "臺東縣": (22.7556, 121.1395),
    "澎湖": (23.5713, 119.5788), "澎湖縣": (23.5713, 119.5788),
    "金門": (24.4396, 118.3464), "金門縣": (24.4396, 118.3464),
    "連江": (26.1600, 119.9275), "連江縣": (26.1600, 119.9275),
}

NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"


class TransportService:
    def __init__(self, client: OsrmClient | None = None):
        self.client = client or OsrmClient()

    async def get_route(self, req: TransportRequest) -> TransportResponse:
        """Resolve place names to coordinates, then query OSRM."""
        origin = await self._resolve(req.origin)
        destination = await self._resolve(req.destination)
        if not origin or not destination:
            raise ValueError("無法辨識起點或終點")

        route: RouteResult = await self.client.get_route(
            origin[0], origin[1], destination[0], destination[1], profile=req.mode
        )

        distance_km = round(route.distance_meters / 1000.0, 2)
        duration_min = round(route.duration_seconds / 60.0, 1)
        mode_label = {"driving": "開車", "walking": "步行", "cycling": "騎車"}.get(req.mode, req.mode)

        return TransportResponse(
            origin=req.origin,
            destination=req.destination,
            mode=req.mode,
            distance_meters=int(route.distance_meters),
            distance_km=distance_km,
            duration_seconds=int(route.duration_seconds),
            duration_min=duration_min,
            route_summary=f"{req.origin} 至 {req.destination}，{mode_label} 約 {distance_km} 公里、{duration_min} 分鐘",
            source="osrm",
            language=req.language,
            geometry=route.geometry,
        )

    async def _resolve(self, place: str):
        """Resolve place name to (lat, lon) via built-in map or Nominatim geocoding."""
        import re
        import httpx

        place = place.strip()
        m = re.match(r"^([-+]?\d+(?:\.\d+)?)\s*,\s*([-+]?\d+(?:\.\d+)?)$", place)
        if m:
            lat, lon = float(m.group(1)), float(m.group(2))
            if -90 <= lat <= 90 and -180 <= lon <= 180:
                return (lat, lon)

        # Try built-in county/city coordinates
        key = place.replace("台", "臺")
        coords = COUNTY_COORDS.get(key) or COUNTY_COORDS.get(place)
        if coords:
            return coords

        # Fallback: Nominatim geocoding for landmarks
        try:
            async with httpx.AsyncClient(timeout=10) as client:
                resp = await client.get(
                    NOMINATIM_URL,
                    params={"q": f"{place}, Taiwan", "format": "json", "limit": 1},
                    headers={"User-Agent": "taiwan-tourism-ai-agent"},
                )
            if resp.status_code == 200:
                results = resp.json()
                if results:
                    return (float(results[0]["lat"]), float(results[0]["lon"]))
        except Exception:
            pass

        return None
