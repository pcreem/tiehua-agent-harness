"""Weather service (spec Section 6 / 7).

Resolves a city to coordinates, then fetches weather with provider fallback:
Open-Meteo (primary) → MET Norway → WeatherAPI. Results are cached via the
fallback coordinator and stale cache is used when all providers fail.
"""

import asyncio
import logging
import os

from app.integrations.base import IntegrationError
from app.integrations.open_meteo import OpenMeteoClient
from app.schemas.weather import WeatherRequest, WeatherResponse
from src.observability.weather_fallback import WeatherFallbackCoordinator

logger = logging.getLogger(__name__)

# Chinese city name -> English name for Open-Meteo geocoding
CITY_NAME_MAP = {
    "台北": "Taipei", "臺北": "Taipei", "台北市": "Taipei", "臺北市": "Taipei",
    "新北": "New Taipei", "新北市": "New Taipei",
    "桃園": "Taoyuan", "桃園市": "Taoyuan",
    "台中": "Taichung", "臺中": "Taichung", "台中市": "Taichung", "臺中市": "Taichung",
    "台南": "Tainan", "臺南": "Tainan", "台南市": "Tainan", "臺南市": "Tainan",
    "高雄": "Kaohsiung", "高雄市": "Kaohsiung",
    "基隆": "Keelung", "基隆市": "Keelung",
    "新竹": "Hsinchu", "新竹市": "Hsinchu", "新竹縣": "Hsinchu County",
    "苗栗": "Miaoli", "苗栗縣": "Miaoli County",
    "彰化": "Changhua", "彰化縣": "Changhua County",
    "南投": "Nantou", "南投縣": "Nantou County",
    "雲林": "Yunlin", "雲林縣": "Yunlin County",
    "嘉義": "Chiayi", "嘉義市": "Chiayi", "嘉義縣": "Chiayi County",
    "屏東": "Pingtung", "屏東縣": "Pingtung County",
    "宜蘭": "Yilan", "宜蘭縣": "Yilan County",
    "花蓮": "Hualien", "花蓮縣": "Hualien County",
    "台東": "Taitung", "臺東": "Taitung", "台東縣": "Taitung County", "臺東縣": "Taitung County",
    "澎湖": "Penghu", "澎湖縣": "Penghu County",
    "金門": "Kinmen", "金門縣": "Kinmen County",
    "連江": "Lienchiang", "連江縣": "Lienchiang County",
}

_WEATHER_CODE_DESC_ZH = {
    0: "晴朗", 1: "晴朗", 2: "多雲", 3: "多雲", 45: "多雲", 48: "多雲",
    51: "雨", 53: "雨", 55: "雨", 56: "雨", 57: "雨",
    61: "雨", 63: "雨", 65: "雨", 66: "雨", 67: "雨",
    71: "雪", 73: "雪", 75: "雪", 77: "雪",
    80: "雨", 81: "雨", 82: "雨", 85: "雪", 86: "雪",
    95: "雷暴", 96: "雷暴", 99: "雷暴",
}


class WeatherService:
    def __init__(self, client: OpenMeteoClient | None = None):
        self.client = client or OpenMeteoClient()
        self._coordinator: WeatherFallbackCoordinator | None = None

    def _get_coordinator(self) -> WeatherFallbackCoordinator:
        if self._coordinator is None:
            self._coordinator = WeatherFallbackCoordinator(
                weatherapi_key=os.environ.get("WEATHERAPI_KEY", ""),
            )
        return self._coordinator

    def _resolve_city(self, city: str) -> str:
        city_key = city.strip().replace("台", "臺")
        geo_city = CITY_NAME_MAP.get(city_key)
        if geo_city is None:
            for known_city in sorted(CITY_NAME_MAP.keys(), key=len, reverse=True):
                if city_key.startswith(known_city):
                    geo_city = CITY_NAME_MAP[known_city]
                    break
        if geo_city is None:
            geo_city = city
        return geo_city

    def _normalize_to_response(
        self, geo_city: str, geo: dict, result: dict, language: str
    ) -> WeatherResponse:
        """Normalize fallback coordinator result into WeatherResponse."""
        current = result.get("current", {}) or {}
        daily = result.get("daily", []) or []

        temperature = current.get("temperature")
        if temperature is None:
            temperature = 0.0

        precip_prob = current.get("precipitation_probability")
        if precip_prob is None:
            precip_prob = 0.0

        daily_max = 0.0
        if daily:
            first_day = daily[0]
            if isinstance(first_day, dict):
                val = first_day.get("precipitation_probability_max")
                if val is not None:
                    daily_max = float(val)

        weather_code = current.get("weather_code")
        description = current.get("weather_description") or "未知"
        if weather_code is not None and description == "未知":
            try:
                description = _WEATHER_CODE_DESC_ZH.get(int(weather_code), "未知")
            except (TypeError, ValueError):
                pass

        return WeatherResponse(
            city=geo.get("city", geo_city),
            weather_description=description,
            temperature=float(temperature),
            precipitation_probability=float(precip_prob),
            daily_precipitation_probability_max=daily_max,
            data_time=result.get("retrieved_at") or result.get("updated_at", ""),
            language=language,
            coordinates={
                "latitude": geo["latitude"],
                "longitude": geo["longitude"],
            },
        )

    async def get_weather(self, req: WeatherRequest) -> WeatherResponse:
        """Resolve a city to coordinates, then fetch weather with fallback."""
        geo_city = self._resolve_city(req.city)
        geo = await self.client.geocode_city(geo_city, language=req.language)

        coordinator = self._get_coordinator()

        # Run the synchronous fallback coordinator in a thread pool so it does
        # not block the async event loop. Providers are tried in order:
        # Open-Meteo → MET Norway → WeatherAPI. On any failure (429, 5xx,
        # timeout) the coordinator immediately switches to the next provider.
        last_error: Exception | None = None
        try:
            result = await asyncio.to_thread(
                coordinator.fetch,
                city=geo_city,
                latitude=geo["latitude"],
                longitude=geo["longitude"],
                language=req.language,
                forecast_days=1,
            )
        except Exception as exc:  # noqa: BLE001
            last_error = exc
            result = None

        if result is None or result.get("error"):
            msg = (
                result.get("message", str(last_error))
                if result and isinstance(result, dict)
                else str(last_error or "unknown error")
            )
            logger.warning("All weather providers failed for %s: %s", geo_city, msg)
            raise IntegrationError(
                message=f"天氣查詢失敗：{msg}",
                details={"city": geo_city, "providers_tried": 3},
            ) from last_error

        return self._normalize_to_response(geo_city, geo, result, req.language)
