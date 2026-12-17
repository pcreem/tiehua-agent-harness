"""Weather client interface and provider implementations for fallback system."""

import json
import logging
import time
import random
from abc import ABC, abstractmethod
from typing import Optional, Dict, Any
from datetime import datetime, timezone

import httpx

logger = logging.getLogger(__name__)


def _retry_with_backoff(
    client: httpx.Client,
    method: str,
    url: str,
    *,
    max_retries: int = 3,
    **kwargs,
) -> httpx.Response:
    """Execute HTTP request with exponential backoff on 429.

    Retries up to max_retries times with delays: 2s, 5s, 15s.
    Respects Retry-After header if present.
    """
    last_exc: Optional[Exception] = None
    for attempt in range(max_retries):
        try:
            resp = client.request(method, url, **kwargs)
            if resp.status_code == 429:
                if attempt == max_retries - 1:
                    resp.raise_for_status()
                retry_after = resp.headers.get("Retry-After")
                if retry_after:
                    try:
                        delay = float(retry_after)
                    except ValueError:
                        delay = min(2 ** attempt + random.random(), 10)
                else:
                    delay = min(2 ** attempt + random.random(), 10)
                logger.warning(
                    "HTTP 429 on %s %s, retry %d/%d after %.1fs",
                    method, url, attempt + 1, max_retries, delay,
                )
                time.sleep(delay)
                continue
            resp.raise_for_status()
            return resp
        except httpx.HTTPStatusError as e:
            last_exc = e
            if e.response is not None and e.response.status_code == 429:
                if attempt == max_retries - 1:
                    raise
                retry_after = e.response.headers.get("Retry-After")
                if retry_after:
                    try:
                        delay = float(retry_after)
                    except ValueError:
                        delay = min(2 ** attempt + random.random(), 10)
                else:
                    delay = min(2 ** attempt + random.random(), 10)
                logger.warning(
                    "HTTP 429 on %s %s, retry %d/%d after %.1fs",
                    method, url, attempt + 1, max_retries, delay,
                )
                time.sleep(delay)
                continue
            raise
    if last_exc:
        raise last_exc
    raise RuntimeError("Unreachable: retry loop exhausted without raising")


class WeatherClient(ABC):
    """Abstract weather data provider."""

    @abstractmethod
    def fetch(
        self,
        city: str,
        latitude: float,
        longitude: float,
        language: str = "zh-TW",
        forecast_days: int = 1,
    ) -> Dict[str, Any]:
        """Fetch weather data. Returns unified dict or raises on failure."""
        ...


class OpenMeteoWeatherClient(WeatherClient):
    """Primary provider: Open-Meteo. No API key required."""

    def __init__(self, timeout: int = 15):
        self.timeout = timeout
        self.base_url = "https://api.open-meteo.com/v1/forecast"
        self.geocode_url = "https://geocoding-api.open-meteo.com/v1/search"
        self._client = httpx.Client(
            timeout=self.timeout,
            headers={"User-Agent": "tiehua-agent-harness/1.0"},
        )

    def fetch(
        self,
        city: str,
        latitude: float,
        longitude: float,
        language: str = "zh-TW",
        forecast_days: int = 1,
    ) -> Dict[str, Any]:
        api_lang = self._map_language(language)

        daily_params = (
            "temperature_2m_max,temperature_2m_min,"
            "precipitation_probability_max,precipitation_sum,weather_code"
        )
        params = {
            "latitude": latitude,
            "longitude": longitude,
            "current": "temperature_2m,precipitation_probability,weather_code",
            "daily": daily_params,
            "timezone": "auto",
            "forecast_days": forecast_days,
        }

        resp = _retry_with_backoff(
            self._client, "GET", self.base_url, params=params
        )
        data = resp.json()

        current = data.get("current", {}) or {}
        daily = data.get("daily", {}) or {}

        weather_code = current.get("weather_code")
        weather_desc = self._localize_weather(
            self._code_to_description(weather_code), language
        )

        daily_forecast = []
        times = daily.get("time", []) or []
        for i in range(min(len(times), forecast_days)):
            wc = daily.get("weather_code", [None] * len(times))[i]
            daily_forecast.append({
                "date": times[i],
                "temperature_max": daily.get("temperature_2m_max", [None] * len(times))[i],
                "temperature_min": daily.get("temperature_2m_min", [None] * len(times))[i],
                "precipitation_probability_max": daily.get("precipitation_probability_max", [None] * len(times))[i],
                "precipitation_sum": daily.get("precipitation_sum", [None] * len(times))[i],
                "weather_code": wc,
                "weather": self._code_to_description(wc) if wc is not None else None,
                "weather_description": self._localize_weather(
                    self._code_to_description(wc), language
                ) if wc is not None else None,
            })

        return {
            "source": "open-meteo",
            "updated_at": datetime.now(timezone.utc).isoformat(),
            "is_fallback": False,
            "is_stale": False,
            "current": {
                "temperature": current.get("temperature_2m"),
                "precipitation_probability": current.get("precipitation_probability"),
                "weather_code": weather_code,
                "weather_description": weather_desc,
            },
            "daily": daily_forecast,
            "city": city,
            "latitude": latitude,
            "longitude": longitude,
        }

    def _map_language(self, language: str) -> str:
        lang_map = {"zh-TW": "zh", "zh": "zh", "en": "en", "ja": "ja"}
        return lang_map.get(language, "zh")

    def _code_to_description(self, code: Optional[int]) -> str:
        if code is None:
            return "unknown"
        mapping = {
            0: "clear", 1: "clear", 2: "cloudy", 3: "cloudy",
            45: "cloudy", 48: "cloudy",
            51: "rain", 53: "rain", 55: "rain", 56: "rain", 57: "rain",
            61: "rain", 63: "rain", 65: "rain", 66: "rain", 67: "rain",
            71: "snow", 73: "snow", 75: "snow", 77: "snow",
            80: "rain", 81: "rain", 82: "rain",
            85: "snow", 86: "snow",
            95: "thunderstorm", 96: "thunderstorm", 99: "thunderstorm",
        }
        return mapping.get(code, "unknown")

    def _localize_weather(self, weather: str, language: str) -> str:
        descriptions = {
            "zh-TW": {"clear": "晴朗", "cloudy": "多雲", "rain": "雨", "snow": "雪", "thunderstorm": "雷暴", "unknown": "未知"},
            "en": {"clear": "Clear", "cloudy": "Cloudy", "rain": "Rain", "snow": "Snow", "thunderstorm": "Thunderstorm", "unknown": "Unknown"},
            "ja": {"clear": "快晴", "cloudy": "曇り", "rain": "雨", "snow": "雪", "thunderstorm": "雷雨", "unknown": "不明"},
        }
        return descriptions.get(language, descriptions["zh-TW"]).get(weather, weather)


class WeatherAPIClient(WeatherClient):
    """Fallback provider: WeatherAPI.com. Requires API key."""

    def __init__(self, api_key: str, timeout: int = 15):
        self.api_key = api_key
        self.timeout = timeout
        self.base_url = "http://api.weatherapi.com/v1/forecast.json"
        self._client = httpx.Client(
            timeout=self.timeout,
            headers={"User-Agent": "tiehua-agent-harness/1.0"},
        )

    def fetch(
        self,
        city: str,
        latitude: float,
        longitude: float,
        language: str = "zh-TW",
        forecast_days: int = 1,
    ) -> Dict[str, Any]:
        if not self.api_key:
            raise RuntimeError("WeatherAPI key not configured")

        params = {
            "key": self.api_key,
            "q": city,
            "days": max(1, min(forecast_days, 3)),
            "aqi": "no",
            "alerts": "no",
        }

        resp = _retry_with_backoff(
            self._client, "GET", self.base_url, params=params
        )
        data = resp.json()

        location = data.get("location", {}) or {}
        current = data.get("current", {}) or {}
        forecast = data.get("forecast", {}) or {}
        forecast_day = (forecast.get("forecastday") or [])[:forecast_days]

        condition = current.get("condition", {}) or {}
        condition_text = condition.get("text", "unknown")

        daily_forecast = []
        for day in forecast_day:
            day_data = day.get("day", {}) or {}
            daily_forecast.append({
                "date": day.get("date"),
                "temperature_max": day_data.get("maxtemp_c"),
                "temperature_min": day_data.get("mintemp_c"),
                "precipitation_probability_max": day_data.get("daily_chance_of_rain"),
                "precipitation_sum": day_data.get("totalprecip_mm"),
                "weather_code": day_data.get("condition", {}).get("code"),
                "weather": day_data.get("condition", {}).get("text", "unknown"),
                "weather_description": self._localize_condition(
                    day_data.get("condition", {}).get("text", "unknown"), language
                ),
            })

        return {
            "source": "weatherapi",
            "updated_at": datetime.now(timezone.utc).isoformat(),
            "is_fallback": True,
            "is_stale": False,
            "current": {
                "temperature": current.get("temp_c"),
                "precipitation_probability": current.get("precip_mm"),
                "weather_code": condition.get("code", 1183),
                "weather_description": self._localize_condition(condition_text, language),
            },
            "daily": daily_forecast,
            "city": location.get("name", city),
            "latitude": location.get("lat", latitude),
            "longitude": location.get("lon", longitude),
        }

    def _localize_condition(self, text: str, language: str) -> str:
        mapping = {
            "zh-TW": {
                "Light rain": "小雨", "Rain": "雨", "Clear": "晴朗",
                "Cloudy": "多雲", "Partly cloudy": "部分多雲", "Overcast": "陰天",
                "Thunderstorm": "雷暴", "Snow": "雪", "unknown": "未知",
            },
            "en": {
                "Light rain": "Light rain", "Rain": "Rain", "Clear": "Clear",
                "Cloudy": "Cloudy", "Partly cloudy": "Partly cloudy",
                "Overcast": "Overcast", "Thunderstorm": "Thunderstorm",
                "Snow": "Snow", "unknown": "Unknown",
            },
            "ja": {
                "Light rain": "小雨", "Rain": "雨", "Clear": "快晴",
                "Cloudy": "曇り", "Partly cloudy": "一部曇り", "Overcast": "曇天",
                "Thunderstorm": "雷雨", "Snow": "雪", "unknown": "不明",
            },
        }
        return mapping.get(language, mapping["zh-TW"]).get(text, text)


class MetNorwayWeatherClient(WeatherClient):
    """Fallback provider: MET Norway. No API key, requires User-Agent."""

    def __init__(self, timeout: int = 15):
        self.timeout = timeout
        self.base_url = "https://api.met.no/weatherapi/locationforecast/2.0/compact"
        self._client = httpx.Client(
            timeout=self.timeout,
            headers={
                "User-Agent": "tiehua-agent-harness/1.0 (contact: admin@example.com)",
                "Accept": "application/json",
            },
        )

    def fetch(
        self,
        city: str,
        latitude: float,
        longitude: float,
        language: str = "zh-TW",
        forecast_days: int = 1,
    ) -> Dict[str, Any]:
        params = {
            "lat": round(latitude, 4),
            "lon": round(longitude, 4),
        }

        resp = _retry_with_backoff(
            self._client, "GET", self.base_url, params=params
        )
        data = resp.json()

        properties = data.get("properties", {}) or {}
        timeseries = properties.get("timeseries", []) or []

        # Current: first timeseries entry
        current_entry = timeseries[0] if timeseries else {}
        current_data = current_entry.get("data", {}) or {}
        instant = current_data.get("instant", {}) or {}

        temperature = instant.get("details", {}).get("air_temperature")
        weather_symbol_code = instant.get("details", {}).get("cloud_area_fraction")
        # MET Norway uses symbol_code for weather condition
        symbol_code = instant.get("details", {}).get("symbol_code", "unknown")

        # Build daily forecast from timeseries (group by date)
        daily_map: Dict[str, Dict[str, Any]] = {}
        for entry in timeseries:
            valid_time = entry.get("validTime", "")
            if not valid_time:
                continue
            date = valid_time[:10]
            if date not in daily_map:
                daily_map[date] = {
                    "date": date,
                    "temperature_max": None,
                    "temperature_min": None,
                    "precipitation_probability_max": None,
                    "precipitation_sum": None,
                    "weather_code": None,
                    "weather": None,
                    "weather_description": None,
                }
            details = entry.get("data", {}).get("instant", {}) or {}
            temp = details.get("air_temperature")
            if temp is not None:
                cur = daily_map[date]
                if cur["temperature_max"] is None or temp > cur["temperature_max"]:
                    cur["temperature_max"] = temp
                if cur["temperature_min"] is None or temp < cur["temperature_min"]:
                    cur["temperature_min"] = temp

        daily_forecast = list(daily_map.values())[:forecast_days]

        return {
            "source": "met-norway",
            "updated_at": datetime.now(timezone.utc).isoformat(),
            "is_fallback": True,
            "is_stale": False,
            "current": {
                "temperature": temperature,
                "precipitation_probability": None,
                "weather_code": None,
                "weather_description": self._localize_symbol(symbol_code, language),
            },
            "daily": daily_forecast,
            "city": city,
            "latitude": latitude,
            "longitude": longitude,
        }

    def _localize_symbol(self, symbol_code: str, language: str) -> str:
        descriptions = {
            "zh-TW": {"clearsky": "晴朗", "partlycloudy": "部分多雲", "cloudy": "多雲",
                      "rain": "雨", "snow": "雪", "thunder": "雷暴", "unknown": "未知"},
            "en": {"clearsky": "Clear", "partlycloudy": "Partly cloudy", "cloudy": "Cloudy",
                   "rain": "Rain", "snow": "Snow", "thunder": "Thunderstorm", "unknown": "Unknown"},
            "ja": {"clearsky": "快晴", "partlycloudy": "一部曇り", "cloudy": "曇り",
                   "rain": "雨", "snow": "雪", "thunder": "雷雨", "unknown": "不明"},
        }
        lang_map = descriptions.get(language, descriptions["zh-TW"])
        return lang_map.get(symbol_code, lang_map["unknown"])
