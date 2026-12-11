"""Transportation / routing tool using OSRM (no API key) + Nominatim geocoding.

Provides travel distance and duration between two places in Taiwan.
Defaults to OSRM (router.project-osrm.org) which requires no registration key.
Nominatim (OpenStreetMap) is used only to geocode place names into coordinates.
"""

import re
import time
import json
import os
from typing import Dict, Any, Optional, Tuple, List

import requests
from pydantic import BaseModel, Field

from src.tools.base import BaseTool, ToolResult

# OSRM public routing server - no registration key required.
# The public demo server primarily supports the `driving` profile.
OSRM_BASE_URL = "http://router.project-osrm.org/route/v1"
OSRM_MODES = {"driving", "walking", "cycling"}
DEFAULT_MODE = "driving"

# Nominatim geocoding (OpenStreetMap) - a descriptive User-Agent with contact
# info is required by their usage policy. One request per second is the limit.
NOMINATIM_SEARCH_URL = "https://nominatim.openstreetmap.org/search"
NOMINATIM_USER_AGENT = "tiehua-agent-harness/1.0 (contact: admin@example.com)"
NOMINATIM_MIN_INTERVAL = 1.1  # seconds between requests (respect 1 req/s limit)

DEFAULT_TIMEOUT = 15
GEOCODE_TIMEOUT = 10
GEOCODE_RETRIES = 2

# Approximate Taiwan bounding box to bias geocoding results toward Taiwan.
# Format: minlon,minlat,maxlon,maxlat
TAIWAN_VIEWBOX = "120.0,21.9,122.1,25.3"

# Mode display names per language
MODE_LABELS = {
    "zh-TW": {"driving": "開車", "walking": "步行", "cycling": "騎車"},
    "en": {"driving": "driving", "walking": "walking", "cycling": "cycling"},
    "ja": {"driving": "車で", "walking": "徒歩", "cycling": "自転車"},
}

_COORD_RE = re.compile(r"^([-+]?\d+(?:\.\d+)?)\s*,\s*([-+]?\d+(?:\.\d+)?)$")

# Local fallback coordinates for major Taiwan cities/counties (lat, lon).
# Used before Nominatim so common place names resolve without an external call.
LOCAL_CITY_COORDS: Dict[str, Tuple[float, float]] = {
    "台北": (25.0330, 121.5654), "臺北": (25.0330, 121.5654), "台北市": (25.0330, 121.5654), "臺北市": (25.0330, 121.5654),
    "taipei": (25.0330, 121.5654), "Taipei": (25.0330, 121.5654), "タイペイ": (25.0330, 121.5654),
    "新北": (25.0129, 121.4653), "新北市": (25.0129, 121.4653),
    "new taipei": (25.0129, 121.4653), "New Taipei": (25.0129, 121.4653), "ニュータイペイ": (25.0129, 121.4653),
    "桃園": (24.9936, 121.3011), "桃園市": (24.9936, 121.3011),
    "taoyuan": (24.9936, 121.3011), "Taoyuan": (24.9936, 121.3011), "トウエン": (24.9936, 121.3011),
    "台中": (24.1469, 120.6839), "臺中": (24.1469, 120.6839), "台中市": (24.1469, 120.6839), "臺中市": (24.1469, 120.6839),
    "taichung": (24.1469, 120.6839), "Taichung": (24.1469, 120.6839), "タイチュン": (24.1469, 120.6839),
    "台南": (22.9998, 120.2271), "臺南": (22.9998, 120.2271), "台南市": (22.9998, 120.2271), "臺南市": (22.9998, 120.2271),
    "tainan": (22.9998, 120.2271), "Tainan": (22.9998, 120.2271), "タイナン": (22.9998, 120.2271),
    "高雄": (22.6273, 120.3014), "高雄市": (22.6273, 120.3014),
    "kaohsiung": (22.6273, 120.3014), "Kaohsiung": (22.6273, 120.3014), "カオシュン": (22.6273, 120.3014),
    "基隆": (25.1285, 121.7419), "基隆市": (25.1285, 121.7419),
    "keelung": (25.1285, 121.7419), "Keelung": (25.1285, 121.7419), "キールン": (25.1285, 121.7419),
    "新竹": (24.8035, 120.9699), "新竹市": (24.8035, 120.9699),
    "hsinchu": (24.8035, 120.9699), "Hsinchu": (24.8035, 120.9699), "シンチュ": (24.8035, 120.9699),
    "苗栗": (24.5613, 120.8517), "苗栗縣": (24.5613, 120.8517),
    "miaoli": (24.5613, 120.8517), "Miaoli": (24.5613, 120.8517), "ミャオリ": (24.5613, 120.8517),
    "彰化": (24.0744, 120.5382), "彰化縣": (24.0744, 120.5382),
    "changhua": (24.0744, 120.5382), "Changhua": (24.0744, 120.5382), "チャンホア": (24.0744, 120.5382),
    "南投": (23.9607, 120.6740), "南投縣": (23.9607, 120.6740),
    "nantou": (23.9607, 120.6740), "Nantou": (23.9607, 120.6740), "ナントウ": (23.9607, 120.6740),
    "雲林": (23.7101, 120.5514), "雲林縣": (23.7101, 120.5514),
    "yunlin": (23.7101, 120.5514), "Yunlin": (23.7101, 120.5514), "ユンリン": (23.7101, 120.5514),
    "嘉義": (23.4756, 120.4489), "嘉義市": (23.4756, 120.4489),
    "chiayi": (23.4756, 120.4489), "Chiayi": (23.4756, 120.4489), "チャイイ": (23.4756, 120.4489),
    "屏東": (22.6691, 120.4853), "屏東縣": (22.6691, 120.4853),
    "pingtung": (22.6691, 120.4853), "Pingtung": (22.6691, 120.4853), "ピントン": (22.6691, 120.4853),
    "宜蘭": (24.7549, 121.7571), "宜蘭縣": (24.7549, 121.7571),
    "yilan": (24.7549, 121.7571), "Yilan": (24.7549, 121.7571), "イラン": (24.7549, 121.7571),
    "花蓮": (23.9977, 121.6130), "花蓮縣": (23.9977, 121.6130),
    "hualien": (23.9977, 121.6130), "Hualien": (23.9977, 121.6130), "ホアリエン": (23.9977, 121.6130),
    "台東": (22.7551, 121.1459), "臺東": (22.7551, 121.1459), "台東縣": (22.7551, 121.1459), "臺東縣": (22.7551, 121.1459),
    "taitung": (22.7551, 121.1459), "Taitung": (22.7551, 121.1459), "タイトゥン": (22.7551, 121.1459),
    "澎湖": (23.5693, 119.5796), "澎湖縣": (23.5693, 119.5796),
    "penghu": (23.5693, 119.5796), "Penghu": (23.5693, 119.5796), "ポンフー": (23.5693, 119.5796),
    "金門": (24.4459, 118.3582), "金門縣": (24.4459, 118.3582),
    "kinmen": (24.4459, 118.3582), "Kinmen": (24.4459, 118.3582), "キンメン": (24.4459, 118.3582),
    "連江": (26.1567, 119.9336), "連江縣": (26.1567, 119.9336),
    "lienchiang": (26.1567, 119.9336), "Lienchiang": (26.1567, 119.9336), "レンキャン": (26.1567, 119.9336),
    # Well-known attractions / landmarks
    "台北101": (25.0338, 121.5645), "Taipei 101": (25.0338, 121.5645),
    "九份老街": (25.1128, 121.8394), "Jiufen Old Street": (25.1128, 121.8394),
    "九份": (25.1128, 121.8394), "Jiufen": (25.1128, 121.8394),  # Alias for 九份老街
    "日月潭": (23.8681, 120.8871), "Sun Moon Lake": (23.8681, 120.8871),
    "墾丁": (21.9416, 120.8144), "Kenting": (21.9416, 120.8144),
    "太魯閣": (24.2935, 121.5739), "Taroko Gorge": (24.2935, 121.5739),
    "台北車站": (25.0478, 121.5174), "Taipei Main Station": (25.0478, 121.5174),
    "總統府": (25.0392, 121.5221), "Presidential Office": (25.0392, 121.5221),
    "平溪": (25.0004, 121.7338), "Pingxi": (25.0004, 121.7338),
    "恆春": (22.0014, 120.7433), "Hengchun": (22.0014, 120.7433),
    "中正紀念堂": (25.0353, 121.5184), "Chiang Kai-shek Memorial Hall": (25.0353, 121.5184),
    "故宮博物院": (25.1021, 121.5475), "National Palace Museum": (25.1021, 121.5475),
    "象山": (25.0300, 121.5693), "Elephant Mountain": (25.0300, 121.5693),
    "淡水老街": (25.1693, 121.4421), "Tamsui Old Street": (25.1693, 121.4421),
    "士林夜市": (25.0818, 121.5407), "Shilin Night Market": (25.0818, 121.5407),
    "寧夏夜市": (25.0413, 121.5156), "Ningxia Night Market": (25.0413, 121.5156),
    "西門町": (25.0424, 121.5093), "Ximending": (25.0424, 121.5093),
    "信義區": (25.0357, 121.5646), "Xinyi District": (25.0357, 121.5646),
    "北投": (25.1250, 121.5125), "Beitou": (25.1250, 121.5125),
    "北投區": (25.1250, 121.5125), "Beitou District": (25.1250, 121.5125),
    "北投捷運站": (25.1258, 121.5123), "Beitou MRT Station": (25.1258, 121.5123),
    # Major train stations
    "花蓮車站": (23.9776, 121.6071), "Hualien Station": (23.9776, 121.6071),
    "台東車站": (22.7583, 121.1444), "Taitung Station": (22.7583, 121.1444),
    "新竹車站": (24.8024, 120.9703), "Hsinchu Station": (24.8024, 120.9703),
    "台中車站": (24.1374, 120.6865), "Taichung Station": (24.1374, 120.6865),
    "嘉義車站": (23.4816, 120.4472), "Chiayi Station": (23.4816, 120.4472),
    "屏東車站": (22.6738, 120.4896), "Pingtung Station": (22.6738, 120.4896),
    "基隆車站": (25.1318, 121.7421), "Keelung Station": (25.1318, 121.7421),
    "樹林車站": (24.9911, 121.4183), "Shulin Station": (24.9911, 121.4183),
    "桃園車站": (24.9936, 121.3011), "Taoyuan Station": (24.9936, 121.3011),
    "中壢車站": (24.9562, 121.2335), "Zhongli Station": (24.9562, 121.2335),
    "員林車站": (23.9607, 120.5743), "Yuanlin Station": (23.9607, 120.5743),
    "彰化車站": (24.0744, 120.5382), "Changhua Station": (24.0744, 120.5382),
    "斗六車站": (23.7101, 120.5514), "Douliou Station": (23.7101, 120.5514),
    "宜蘭車站": (24.7549, 121.7571), "Yilan Station": (24.7549, 121.7571),
    "羅東車站": (24.6831, 121.7705), "Luodong Station": (24.6831, 121.7705),
    "蘇澳車站": (24.5977, 121.8493), "Su'ao Station": (24.5977, 121.8493),
    "鳳林車站": (23.7482, 121.4351), "Fenglin Station": (23.7482, 121.4351),
    "玉里車站": (23.3355, 121.3064), "Yuli Station": (23.3355, 121.3064),
    "成功車站": (23.1088, 121.3712), "Chenggong Station": (23.1088, 121.3712),
    "知本車站": (22.6968, 121.1067), "Zhiben Station": (22.6968, 121.1067),
    "枋山車站": (22.2534, 120.9012), "Fangshan Station": (22.2534, 120.9012),
}


def _parse_coordinates(value: str) -> Optional[Tuple[float, float]]:
    """Parse a 'lat,lon' string into (lat, lon). Returns None if not coordinates."""
    value = value.strip()
    m = _COORD_RE.match(value)
    if not m:
        return None
    lat = float(m.group(1))
    lon = float(m.group(2))
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        return None
    return lat, lon


def decode_polyline(polyline_str: str) -> List[Tuple[float, float]]:
    """Decode a Google/OSRM polyline string into a list of (lat, lon) tuples."""
    points: List[Tuple[float, float]] = []
    index = 0
    lat = 0
    lon = 0
    while index < len(polyline_str):
        # Decode latitude
        shift = 0
        result = 0
        while True:
            b = ord(polyline_str[index]) - 63
            index += 1
            result |= (b & 0x1F) << shift
            shift += 5
            if b < 0x20:
                break
        dlat = ~(result >> 1) if (result & 1) else (result >> 1)
        lat += dlat

        # Decode longitude
        shift = 0
        result = 0
        while True:
            b = ord(polyline_str[index]) - 63
            index += 1
            result |= (b & 0x1F) << shift
            shift += 5
            if b < 0x20:
                break
        dlon = ~(result >> 1) if (result & 1) else (result >> 1)
        lon += dlon

        points.append((lat / 1e5, lon / 1e5))
    return points


class TransportInput(BaseModel):
    """Input schema for the transport tool."""
    origin: str = Field(..., description="Starting place name or 'lat,lon'")
    destination: str = Field(..., description="Destination place name or 'lat,lon'")
    mode: str = Field(default="driving", description="Travel mode: driving, walking, cycling")
    language: str = Field(default="zh-TW", description="Response language: zh-TW, en, ja")


class TransportOutput(BaseModel):
    """Output schema for the transport tool."""
    origin: str
    destination: str
    mode: str
    distance_meters: int
    distance_km: float
    duration_seconds: int
    duration_min: float
    route_summary: Optional[str] = None
    source: str = "osrm"
    language: str = "zh-TW"
    geometry: Optional[str] = None


class TransportTool(BaseTool[TransportInput, TransportOutput]):
    """Transportation tool using OSRM for routing and Nominatim for geocoding."""

    name = "get_transport_info"
    description = "Get travel distance and duration between two places (driving/walking/cycling)"
    input_schema = TransportInput
    output_schema = TransportOutput

    def __init__(self, timeout: int = 15):
        super().__init__()
        self.timeout = timeout
        self._geocode_cache: Dict[str, Optional[Tuple[float, float]]] = {}
        self._last_nominatim_request: Optional[float] = None
        self._session = requests.Session()
        self._session.headers.update({"User-Agent": NOMINATIM_USER_AGENT})

    def _rate_limit_nominatim(self) -> None:
        """Enforce ~1 request per second to Nominatim."""
        if self._last_nominatim_request is None:
            return
        elapsed = time.monotonic() - self._last_nominatim_request
        if elapsed < NOMINATIM_MIN_INTERVAL:
            time.sleep(NOMINATIM_MIN_INTERVAL - elapsed)

    def _geocode(self, place: str) -> Optional[Tuple[float, float]]:
        """Geocode a place name to (lat, lon). Results are cached."""
        if place in self._geocode_cache:
            return self._geocode_cache[place]

        coords = _parse_coordinates(place)
        if coords is not None:
            self._geocode_cache[place] = coords
            return coords

        # Local fallback: known Taiwan cities and landmarks (no external call).
        key = place.strip()
        if key in LOCAL_CITY_COORDS:
            self._geocode_cache[place] = LOCAL_CITY_COORDS[key]
            return LOCAL_CITY_COORDS[key]

        # Try Nominatim external geocoding.
        try:
            coords = self._geocode_via_nominatim(place)
            if coords is not None:
                self._geocode_cache[place] = coords
                return coords
        except Exception:
            pass

        # Fallback: search attractions database for matching place name.
        coords = self._geocode_from_attractions_db(place)
        if coords is not None:
            self._geocode_cache[place] = coords
            return coords

        # Last resort: strip common geographic suffixes and retry.
        for suffix in ["市區", "地區", "市", "縣", "鄉", "鎮", "區", " city", " county", " district", " township", " ward", " City", " County", " District", " Township", " Ward"]:
            if key.lower().endswith(suffix.lower()) and len(key) > len(suffix):
                stripped = key[: -len(suffix)].strip()
                if stripped in LOCAL_CITY_COORDS:
                    self._geocode_cache[place] = LOCAL_CITY_COORDS[stripped]
                    return LOCAL_CITY_COORDS[stripped]
                coords2 = self._geocode_from_attractions_db(stripped)
                if coords2 is not None:
                    self._geocode_cache[place] = coords2
                    return coords2

        self._geocode_cache[place] = None
        return None

    def _geocode_via_nominatim(self, place: str) -> Optional[Tuple[float, float]]:
        """Call Nominatim API to geocode a place name."""
        params = {
            "q": place,
            "format": "json",
            "limit": 1,
            "countrycodes": "tw",
            "viewbox": TAIWAN_VIEWBOX,
            "bounded": 1,
            "accept-language": "zh-TW,en",
        }
        for attempt in range(GEOCODE_RETRIES + 1):
            try:
                self._rate_limit_nominatim()
                self._last_nominatim_request = time.monotonic()
                resp = self._session.get(
                    NOMINATIM_SEARCH_URL, params=params, timeout=GEOCODE_TIMEOUT
                )
                resp.raise_for_status()
                data = resp.json()
                if data:
                    lat = float(data[0]["lat"])
                    lon = float(data[0]["lon"])
                    return (lat, lon)
                # Empty results: not found, don't retry.
                return None
            except requests.exceptions.HTTPError as e:
                # 429/403: back off and retry; other 4xx: not retriable.
                status = e.response.status_code if e.response is not None else 0
                if status in (403, 429) and attempt < GEOCODE_RETRIES:
                    time.sleep(2.0 * (attempt + 1))
                    continue
                break
            except Exception:
                if attempt < GEOCODE_RETRIES:
                    time.sleep(1.5 * (attempt + 1))
                    continue
                break
        return None

    _ATTRACTIONS_COORDS: Optional[Dict[str, Tuple[float, float]]] = None

    def _geocode_from_attractions_db(self, place: str) -> Optional[Tuple[float, float]]:
        """Fallback geocoding: search the attractions JSON database for a matching
        place name and return its coordinates."""
        if self._ATTRACTIONS_COORDS is None:
            self._ATTRACTIONS_COORDS = self._load_attractions_coords()
        place_lower = place.lower().strip()
        # Direct match
        if place_lower in self._ATTRACTIONS_COORDS:
            return self._ATTRACTIONS_COORDS[place_lower]
        # Substring match: attraction name contains place or vice versa
        for name, coords in self._ATTRACTIONS_COORDS.items():
            if place_lower in name or name in place_lower:
                return coords
        return None

    def _load_attractions_coords(self) -> Dict[str, Tuple[float, float]]:
        """Load name->(lat,lon) mapping from the attractions JSON database."""
        coords: Dict[str, Tuple[float, float]] = {}
        data_path = os.path.join(
            os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
            "data",
            "processed",
            "attractions.json",
        )
        try:
            with open(data_path, encoding="utf-8") as f:
                data = json.load(f)
            attractions = data.get("attractions", [])
            for a in attractions:
                name = a.get("name", "").strip()
                lat = a.get("latitude")
                lon = a.get("longitude")
                if name and lat is not None and lon is not None:
                    coords[name.lower()] = (float(lat), float(lon))
                    # Also index by city+name for disambiguation
                    city = a.get("city", "").strip()
                    if city:
                        coords[f"{city} {name}".lower()] = (float(lat), float(lon))
        except Exception:
            pass
        return coords

    def _route(
        self, lat1: float, lon1: float, lat2: float, lon2: float, mode: str
    ) -> Dict[str, Any]:
        """Query OSRM for a route between two points (lon,lat ordering in URL)."""
        if mode not in OSRM_MODES:
            mode = DEFAULT_MODE
        # Request polyline geometry so we can draw the actual route on a map.
        url = (
            f"{OSRM_BASE_URL}/{mode}/{lon1},{lat1};{lon2},{lat2}"
            "?overview=false&geometries=polyline"
        )
        try:
            resp = self._session.get(url, timeout=self.timeout)
            resp.raise_for_status()
            data = resp.json()
            routes = data.get("routes", [])
            if not routes:
                return {"success": False, "error_type": "no_route", "message": "未找到可行路線"}
            route = routes[0]
            result: Dict[str, Any] = {
                "success": True,
                "distance_meters": int(route.get("distance", 0)),
                "duration_seconds": int(route.get("duration", 0)),
            }
            geometry = route.get("geometry")
            if geometry:
                result["geometry"] = geometry
            return result
        except requests.exceptions.Timeout:
            return {"success": False, "error_type": "timeout", "message": "路由請求超時"}
        except requests.exceptions.RequestException as e:
            return {"success": False, "error_type": "api_error", "message": f"路由請求失敗: {str(e)}"}

    def _mode_label(self, mode: str, language: str) -> str:
        labels = MODE_LABELS.get(language, MODE_LABELS["zh-TW"])
        return labels.get(mode, mode)

    def execute(self, input: TransportInput) -> ToolResult[TransportOutput]:
        """Execute the transport tool."""
        origin = input.origin.strip()
        destination = input.destination.strip()
        mode = (input.mode or DEFAULT_MODE).strip().lower()
        language = input.language or "zh-TW"

        if not origin or not destination:
            return ToolResult.fail(
                error_type="invalid_input",
                message="起點與終點皆不可為空",
                retryable=False,
            )

        if mode not in OSRM_MODES:
            return ToolResult.fail(
                error_type="invalid_input",
                message=f"不支援的交通方式 '{input.mode}'，請使用：driving、walking、cycling",
                retryable=False,
            )

        origin_coords = self._geocode(origin)
        if origin_coords is None:
            return ToolResult.fail(
                error_type="origin_not_found",
                message=f"無法辨識起點：{origin}",
                retryable=False,
            )

        dest_coords = self._geocode(destination)
        if dest_coords is None:
            return ToolResult.fail(
                error_type="destination_not_found",
                message=f"無法辨識終點：{destination}",
                retryable=False,
            )

        route_result = self._route(
            origin_coords[0], origin_coords[1],
            dest_coords[0], dest_coords[1],
            mode,
        )
        if not route_result["success"]:
            return ToolResult.fail(
                error_type=route_result["error_type"],
                message=route_result["message"],
                retryable=route_result["error_type"] in ("timeout", "api_error"),
            )

        distance_m = route_result["distance_meters"]
        duration_s = route_result["duration_seconds"]
        distance_km = round(distance_m / 1000.0, 2)
        duration_min = round(duration_s / 60.0, 1)

        mode_label = self._mode_label(mode, language)

        output = TransportOutput(
            origin=origin,
            destination=destination,
            mode=mode,
            distance_meters=distance_m,
            distance_km=distance_km,
            duration_seconds=duration_s,
            duration_min=duration_min,
            route_summary=f"{origin} 至 {destination}，{mode_label} 約 {distance_km} 公里、{duration_min} 分鐘",
            source="osrm",
            language=language,
            geometry=route_result.get("geometry"),
        )
        return ToolResult.ok(output)


def get_transport_info(
    origin: str,
    destination: str,
    mode: str = "driving",
    language: str = "zh-TW",
) -> dict:
    """Backward compatible convenience function."""
    tool = TransportTool()
    result = tool(
        TransportInput(origin=origin, destination=destination, mode=mode, language=language)
    )
    if result.success:
        data = result.data.model_dump()
        data["success"] = True
        return data
    return {
        "success": False,
        "error_type": result.error.type,
        "message": result.error.message,
    }
