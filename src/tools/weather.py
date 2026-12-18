"""Open-Meteo Weather Tool using BaseTool interface."""

import requests
import os
import logging
from typing import Optional, List
from pydantic import BaseModel, Field

from src.tools.base import BaseTool, ToolResult
from src.observability.weather_fallback import WeatherFallbackCoordinator
from src.observability.weather_normalizer import normalize_weather_data

logger = logging.getLogger(__name__)


# Constants
WEATHER_CODE_MAP = {
    0: "clear", 1: "clear", 2: "cloudy", 3: "cloudy", 45: "cloudy", 48: "cloudy",
    51: "rain", 53: "rain", 55: "rain", 56: "rain", 57: "rain",
    61: "rain", 63: "rain", 65: "rain", 66: "rain", 67: "rain",
    71: "snow", 73: "snow", 75: "snow", 77: "snow",
    80: "rain", 81: "rain", 82: "rain", 85: "snow", 86: "snow",
    95: "thunderstorm", 96: "thunderstorm", 99: "thunderstorm",
}

# Localized weather descriptions
WEATHER_DESCRIPTIONS = {
    "zh-TW": {
        "clear": "晴朗", "cloudy": "多雲", "rain": "雨", "snow": "雪", "thunderstorm": "雷暴", "unknown": "未知"
    },
    "en": {
        "clear": "Clear", "cloudy": "Cloudy", "rain": "Rain", "snow": "Snow", "thunderstorm": "Thunderstorm", "unknown": "Unknown"
    },
    "ja": {
        "clear": "快晴", "cloudy": "曇り", "rain": "雨", "snow": "雪", "thunderstorm": "雷雨", "unknown": "不明"
    }
}

CITY_NAME_MAP = {
    "台東": "Taitung", "臺東": "Taitung", "臺東縣": "Taitung",
    "taitung": "Taitung", "Taitung": "Taitung", "台東": "Taitung", "タイトゥン": "Taitung",
    "台北": "Taipei", "臺北": "Taipei",
    "台北市": "Taipei", "臺北市": "Taipei", "taipei": "Taipei", "Taipei": "Taipei", "タイペイ": "Taipei", "台北": "Taipei",
    "台中": "Taichung", "臺中": "Taichung",
    "台中市": "Taichung", "臺中市": "Taichung", "taichung": "Taichung", "Taichung": "Taichung", "タイチュン": "Taichung", "台中": "Taichung",
    "台南": "Tainan", "臺南": "Tainan",
    "台南市": "Tainan", "臺南市": "Tainan", "tainan": "Tainan", "Tainan": "Tainan", "タイナン": "Tainan", "台南": "Tainan",
    "高雄": "Kaohsiung", "高雄市": "Kaohsiung",
    "kaohsiung": "Kaohsiung", "Kaohsiung": "Kaohsiung", "カオシュン": "Kaohsiung", "高雄": "Kaohsiung",
    "基隆": "Keelung", "基隆市": "Keelung",
    "keelung": "Keelung", "Keelung": "Keelung", "キールン": "Keelung", "基隆": "Keelung",
    "新竹": "Hsinchu", "新竹市": "Hsinchu",
    "新竹縣": "Hsinchu County", "hsinchu": "Hsinchu", "Hsinchu": "Hsinchu", "シンチュ": "Hsinchu", "新竹": "Hsinchu",
    "桃園": "Taoyuan", "桃園市": "Taoyuan",
    "taoyuan": "Taoyuan", "Taoyuan": "Taoyuan", "トウエン": "Taoyuan", "桃園": "Taoyuan",
    "苗栗": "Miaoli", "苗栗縣": "Miaoli",
    "miaoli": "Miaoli", "Miaoli": "Miaoli", "ミャオリ": "Miaoli", "苗栗": "Miaoli",
    "彰化": "Changhua", "彰化縣": "Changhua",
    "changhua": "Changhua", "Changhua": "Changhua", "チャンホア": "Changhua", "彰化": "Changhua",
    "南投": "Nantou", "南投縣": "Nantou",
    "nantou": "Nantou", "Nantou": "Nantou", "ナントウ": "Nantou", "南投": "Nantou",
    "雲林": "Yunlin", "雲林縣": "Yunlin",
    "yunlin": "Yunlin", "Yunlin": "Yunlin", "ユンリン": "Yunlin", "雲林": "Yunlin",
    "嘉義": "Chiayi", "嘉義市": "Chiayi",
    "嘉義縣": "Chiayi", "chiayi": "Chiayi", "Chiayi": "Chiayi", "チャイイ": "Chiayi", "嘉義": "Chiayi",
    "屏東": "Pingtung", "屏東縣": "Pingtung",
    "pingtung": "Pingtung", "Pingtung": "Pingtung", "ピントン": "Pingtung", "屏東": "Pingtung",
    "宜蘭": "Yilan", "宜蘭縣": "Yilan",
    "yilan": "Yilan", "Yilan": "Yilan", "イラン": "Yilan", "宜蘭": "Yilan",
    "花蓮": "Hualien", "花蓮縣": "Hualien",
    "hualien": "Hualien", "Hualien": "Hualien", "ホアリエン": "Hualien", "花蓮": "Hualien",
    "澎湖": "Penghu", "澎湖縣": "Penghu",
    "penghu": "Penghu", "Penghu": "Penghu", "ポンフー": "Penghu", "澎湖": "Penghu",
    "金門": "Kinmen", "金門縣": "Kinmen",
    "kinmen": "Kinmen", "Kinmen": "Kinmen", "キンメン": "Kinmen", "金門": "Kinmen",
    "連江": "Lienchiang", "連江縣": "Lienchiang",
    "lienchiang": "Lienchiang", "Lienchiang": "Lienchiang", "レンキャン": "Lienchiang", "連江": "Lienchiang",
}

GEOCODING_API_URL = "https://geocoding-api.open-meteo.com/v1/search"
FORECAST_API_URL = "https://api.open-meteo.com/v1/forecast"
DEFAULT_TIMEOUT = 10


class WeatherInput(BaseModel):
    """Input schema for weather tool."""
    city: str = Field(..., description="City name (e.g., Taitung, Taipei, 台東, 台北)")
    language: str = Field(default="zh-TW", description="Response language: zh-TW, en, ja")
    forecast_days: int = Field(default=3, ge=1, le=7, description="Number of daily forecast days (1-7)")


class DailyForecast(BaseModel):
    """Single day forecast entry."""
    date: str
    temperature_max: Optional[float] = None
    temperature_min: Optional[float] = None
    precipitation_probability_max: Optional[int] = Field(default=None, ge=0, le=100)
    precipitation_sum: Optional[float] = Field(default=None, ge=0)
    weather_code: Optional[int] = None
    weather: Optional[str] = None
    weather_description: Optional[str] = None


class WeatherOutput(BaseModel):
    """Output schema for weather tool."""
    city: str
    latitude: float
    longitude: float
    temperature: Optional[float] = None
    precipitation_probability: Optional[int] = Field(default=None, ge=0, le=100)
    daily_precipitation_probability_max: Optional[int] = Field(default=None, ge=0, le=100)
    weather_code: Optional[int] = None
    weather: Optional[str] = None          # English weather code (for internal use)
    weather_description: Optional[str] = None  # Localized description
    source: str = "open-meteo"
    language: str = "zh-TW"
    # 7-day daily forecast (optional, only present when forecast requested)
    daily_forecast: Optional[List[DailyForecast]] = None
    is_fallback: bool = False
    is_stale: bool = False
    updated_at: Optional[str] = None
    data_time: Optional[str] = None


# Module-level fallback coordinator so circuit breaker state persists across calls
_weather_coordinator: Optional[WeatherFallbackCoordinator] = None


def _get_weather_coordinator() -> WeatherFallbackCoordinator:
    global _weather_coordinator
    if _weather_coordinator is None:
        _weather_coordinator = WeatherFallbackCoordinator(
            weatherapi_key=os.getenv("WEATHERAPI_KEY"),
        )
    return _weather_coordinator


class WeatherTool(BaseTool[WeatherInput, WeatherOutput]):
    """Weather tool using Open-Meteo API with multi-provider fallback."""

    name = "get_weather"
    description = """Get current weather and daily weather forecasts for a city.

Parameters:
- city: City name
- language: Response language (zh-TW, en, ja)
- forecast_days: Number of forecast days (1-7)

For requests asking about the next three days,
set forecast_days=3 explicitly.

Return temperature, precipitation probability,
weather conditions, and daily forecast information."""
    input_schema = WeatherInput
    output_schema = WeatherOutput

    def __init__(self, timeout: int = 10):
        super().__init__()
        self.timeout = timeout

    def _normalize_city_name(self, city: str) -> str:
        stripped = city.strip()
        # Direct lookup first
        if stripped in CITY_NAME_MAP:
            return CITY_NAME_MAP[stripped]
        # Handle "City + District" inputs (e.g. "臺北市士林區") by matching the
        # longest known city prefix before delegating to Open-Meteo geocoding.
        for known_city in sorted(CITY_NAME_MAP.keys(), key=len, reverse=True):
            if stripped.startswith(known_city):
                return CITY_NAME_MAP[known_city]
        # Fallback: strip 縣/市 suffix for English API
        for suffix in ("縣", "市"):
            if stripped.endswith(suffix):
                base = stripped[: -len(suffix)]
                if base in CITY_NAME_MAP:
                    return CITY_NAME_MAP[base]
        return stripped

    def _get_api_language(self, language: str) -> str:
        """Map internal language code to Open-Meteo API language code."""
        lang_map = {
            "zh-TW": "zh",
            "zh": "zh",
            "en": "en",
            "ja": "ja"
        }
        return lang_map.get(language, "zh")

    def _get_localized_weather(self, weather_code: str, language: str) -> str:
        """Get localized weather description."""
        descriptions = WEATHER_DESCRIPTIONS.get(language, WEATHER_DESCRIPTIONS["zh-TW"])
        return descriptions.get(weather_code, weather_code)

    def _geocode_city(self, city: str, language: str = "zh-TW") -> dict:
        """Geocode a city name to latitude/longitude."""
        search_name = self._normalize_city_name(city)
        api_lang = self._get_api_language(language)

        params = {
            "name": search_name,
            "count": 1,
            "language": api_lang,
            "format": "json"
        }

        try:
            response = requests.get(
                "https://geocoding-api.open-meteo.com/v1/search",
                params=params,
                timeout=self.timeout
            )
            response.raise_for_status()
            data = response.json()

            if not data.get("results"):
                return {"success": False, "error_type": "city_not_found", "message": "City not found"}

            result = data["results"][0]
            return {
                "success": True,
                "city": result.get("name", city),
                "latitude": result["latitude"],
                "longitude": result["longitude"],
            }

        except requests.exceptions.Timeout:
            return {"success": False, "error_type": "timeout", "message": "Geocoding API request timed out"}
        except requests.exceptions.RequestException as e:
            return {"success": False, "error_type": "api_error", "message": f"Geocoding API request failed: {str(e)}"}

    def _fetch_weather(self, latitude: float, longitude: float, language: str = "zh-TW", forecast_days: int = 1) -> dict:
        """Fetch weather data from Open-Meteo Forecast API."""
        daily_params = (
            "temperature_2m_max,"
            "temperature_2m_min,"
            "precipitation_probability_max,"
            "precipitation_sum,"
            "weather_code"
        )
        params = {
            "latitude": latitude,
            "longitude": longitude,
            "current": "temperature_2m,precipitation_probability,weather_code",
            "daily": daily_params,
            "timezone": "auto",
            "forecast_days": forecast_days,
        }

        try:
            response = requests.get(
                "https://api.open-meteo.com/v1/forecast",
                params=params,
                timeout=self.timeout
            )
            response.raise_for_status()
            data = response.json()

            current = data.get("current", {})
            daily = data.get("daily", {})

            weather_code = current.get("weather_code")
            weather = WEATHER_CODE_MAP.get(weather_code, "unknown")
            weather_description = self._get_localized_weather(weather, language)

            # Build daily forecast list
            daily_forecast = []
            times = daily.get("time", [])
            for i in range(min(len(times), forecast_days)):
                wc = daily.get("weather_code", [None])[i]
                daily_forecast.append({
                    "date": times[i],
                    "temperature_max": daily.get("temperature_2m_max", [None])[i],
                    "temperature_min": daily.get("temperature_2m_min", [None])[i],
                    "precipitation_probability_max": daily.get("precipitation_probability_max", [None])[i],
                    "precipitation_sum": daily.get("precipitation_sum", [None])[i],
                    "weather_code": wc,
                    "weather": WEATHER_CODE_MAP.get(wc, "unknown") if wc is not None else None,
                    "weather_description": self._get_localized_weather(WEATHER_CODE_MAP.get(wc, "unknown"), language) if wc is not None else None,
                })

            return {
                "success": True,
                "temperature": current.get("temperature_2m"),
                "precipitation_probability": current.get("precipitation_probability"),
                "weather_code": weather_code,
                "weather": weather,
                "weather_description": weather_description,
                "daily_precipitation_probability_max": daily.get("precipitation_probability_max", [None])[0],
                "daily_forecast": daily_forecast,
            }

        except requests.exceptions.Timeout:
            return {"success": False, "error_type": "timeout", "message": "Weather API request timed out"}
        except requests.exceptions.RequestException as e:
            return {"success": False, "error_type": "api_error", "message": f"Weather API request failed: {str(e)}"}

    def execute(self, input: WeatherInput) -> ToolResult[WeatherOutput]:
        """Execute the weather tool with multi-provider fallback."""
        city = input.city.strip()
        language = input.language or "zh-TW"
        if not city:
            return ToolResult.fail(
                error_type="invalid_input",
                message="City must not be empty",
                retryable=False,
            )

        # Normalize city name for geocoding
        search_name = self._normalize_city_name(city)

        # Geocode: try Open-Meteo first
        geocode_result = self._geocode_city(search_name, language)
        latitude: Optional[float] = None
        longitude: Optional[float] = None
        resolved_city = city

        if geocode_result.get("success"):
            latitude = geocode_result["latitude"]
            longitude = geocode_result["longitude"]
            resolved_city = geocode_result.get("city", city)
        else:
            # Geocoding failed: do not silently use wrong coordinates.
            logger.error("Geocoding failed for city=%s", city)
            return ToolResult.fail(
                error_type="geocoding_failed",
                message=f"Unable to resolve city: {city}",
                retryable=True,
            )

        assert latitude is not None and longitude is not None

        # Use fallback coordinator for weather data
        coordinator = _get_weather_coordinator()
        result = coordinator.fetch(
            city=resolved_city,
            latitude=latitude,
            longitude=longitude,
            language=language,
            forecast_days=input.forecast_days,
        )

        if result.get("error"):
            return ToolResult.fail(
                error_type=result.get("error_type", "all_providers_failed"),
                message=result.get("message", "All weather providers failed"),
                retryable=False,
            )

        # Normalize provider data to unified schema before Pydantic validation
        normalized = normalize_weather_data(result, result.get("source", "unknown"))

        output = WeatherOutput(
            city=normalized.get("city", resolved_city),
            latitude=normalized.get("latitude", latitude),
            longitude=normalized.get("longitude", longitude),
            temperature=normalized.get("temperature"),
            precipitation_probability=normalized.get("precipitation_probability"),
            daily_precipitation_probability_max=normalized.get(
                "daily_precipitation_probability_max"
            ),
            weather_code=normalized.get("weather_code"),
            weather=normalized.get("weather"),
            weather_description=normalized.get("weather_description"),
            source=normalized.get("source", "unknown"),
            language=normalized.get("language", language),
            daily_forecast=normalized.get("daily_forecast"),
            is_fallback=normalized.get("is_fallback", False),
            is_stale=normalized.get("is_stale", False),
            updated_at=normalized.get("updated_at"),
            data_time=normalized.get("data_time"),
        )

        return ToolResult.ok(output)


# Backward compatibility function
def get_weather(city: str, language: str = "zh-TW", forecast_days: int = 1) -> dict:
    """Backward compatible function."""
    tool = WeatherTool()
    result = tool(WeatherInput(city=city, language=language, forecast_days=forecast_days))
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


# Helper functions for backward compatibility
def _normalize_city_name(city: str) -> str:
    """Normalize city name to English for Open-Meteo API."""
    stripped = city.strip()
    return CITY_NAME_MAP.get(stripped, stripped)


def geocode_city(city: str, language: str = "zh-TW") -> dict:
    """Geocode a city name to latitude/longitude using Open-Meteo Geocoding API."""
    tool = WeatherTool()
    if not city or not city.strip():
        return {
            "success": False,
            "error_type": "invalid_input",
            "message": "City must not be empty"
        }
    return tool._geocode_city(city, language)


def fetch_weather(latitude: float, longitude: float, language: str = "zh-TW") -> dict:
    """Fetch weather data from Open-Meteo Forecast API."""
    tool = WeatherTool()
    return tool._fetch_weather(latitude, longitude, language)