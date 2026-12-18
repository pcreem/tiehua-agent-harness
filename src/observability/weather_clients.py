"""Weather client interface and provider implementations for fallback system."""

import json
import logging
import time
import random
from abc import ABC, abstractmethod
from typing import Optional, Dict, Any
from datetime import datetime, timezone

import httpx

from src.observability.weather_normalizer import normalize_probability

logger = logging.getLogger(__name__)


def _retry_with_backoff(
    client: httpx.Client,
    method: str,
    url: str,
    *,
    max_retries: int = 3,
    **kwargs,
) -> httpx.Response:
    """Execute HTTP request with exponential backoff on transient errors.

    On HTTP 429 (rate limit), immediately raise without retrying so the
    fallback coordinator can switch to the next provider.
    On other 5xx/timeout, retry up to max_retries times with delays: 2s, 5s, 15s.
    """
    last_exc: Optional[Exception] = None
    for attempt in range(max_retries):
        try:
            resp = client.request(method, url, **kwargs)
            if resp.status_code == 429:
                # Do not retry on rate limit; let fallback coordinator switch provider.
                resp.raise_for_status()
            resp.raise_for_status()
            return resp
        except httpx.HTTPStatusError as e:
            last_exc = e
            if e.response is not None and e.response.status_code == 429:
                # Rate limited: fail fast, fallback coordinator will try next provider.
                raise
            if attempt == max_retries - 1:
                raise
            delay = min(2 ** attempt + random.random(), 10)
            logger.warning(
                "HTTP %s on %s %s, retry %d/%d after %.1fs",
                e.response.status_code if e.response else "?",
                method, url, attempt + 1, max_retries, delay,
            )
            time.sleep(delay)
        except (httpx.ConnectError, httpx.ReadTimeout, httpx.ConnectTimeout) as e:
            last_exc = e
            if attempt == max_retries - 1:
                raise
            delay = min(2 ** attempt + random.random(), 10)
            logger.warning(
                "Connection error on %s %s, retry %d/%d after %.1fs",
                method, url, attempt + 1, max_retries, delay,
            )
            time.sleep(delay)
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

    is_primary = True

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
            "current": "temperature_2m,precipitation,weather_code",
            "hourly": "precipitation_probability",
            "daily": daily_params,
            "timezone": "Asia/Taipei",
            "forecast_days": forecast_days,
        }

        resp = _retry_with_backoff(
            self._client, "GET", self.base_url, params=params
        )
        data = resp.json()

        current = data.get("current", {}) or {}
        daily = data.get("daily", {}) or {}
        hourly = data.get("hourly", {}) or {}

        weather_code = current.get("weather_code")
        weather_desc = self._localize_weather(
            self._code_to_description(weather_code), language
        )

        # Get current precipitation probability from hourly (first available hour)
        hourly_times = hourly.get("time", []) or []
        hourly_precip_probs = hourly.get("precipitation_probability", []) or []
        current_precip_prob = None
        if hourly_times and hourly_precip_probs:
            # Use the first hourly entry (current hour)
            current_precip_prob = hourly_precip_probs[0]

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
            "retrieved_at": datetime.now(timezone.utc).isoformat(),
            "is_fallback": False,
            "is_stale": False,
            "current": {
                "temperature": current.get("temperature_2m"),
                "precipitation": current.get("precipitation"),
                "precipitation_probability": current_precip_prob,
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

    is_primary = False

    def __init__(self, api_key: str, timeout: int = 15):
        self.api_key = api_key
        self.timeout = timeout
        self.base_url = "https://api.weatherapi.com/v1/forecast.json"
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
            "retrieved_at": datetime.now(timezone.utc).isoformat(),
            "is_fallback": True,
            "is_stale": False,
            "current": {
                "temperature": current.get("temp_c"),
                # precip_mm is precipitation AMOUNT (mm), not probability.
                # Current precipitation probability is not directly available
                # in WeatherAPI current response; use daily_chance_of_rain instead.
                "precipitation_probability": None,
                "weather_code": condition.get("code"),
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

    is_primary = False

    def __init__(self, timeout: int = 15):
        self.timeout = timeout
        self.base_url = "https://api.met.no/weatherapi/locationforecast/2.0/compact"
        self._client = httpx.Client(
            timeout=self.timeout,
            headers={
                "User-Agent": "tiehua-agent-harness/1.0 (contact: hihij31894@blogwoman.com)",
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

        instant_details = instant.get("details", {}) or {}
        temperature = instant_details.get("air_temperature")

        # Symbol code and precipitation probability: try each period block
        # until we find a value. Different periods may have different fields.
        symbol_code = "unknown"
        precipitation_probability = None

        for period_name in (
            "next_1_hours",
            "next_6_hours",
            "next_12_hours",
        ):
            period = current_data.get(period_name) or {}
            details = period.get("details") or {}
            summary = period.get("summary") or {}

            if precipitation_probability is None:
                precipitation_probability = details.get(
                    "probability_of_precipitation"
                )

            if symbol_code == "unknown":
                symbol_code = summary.get("symbol_code", "unknown")

        # Normalize symbol_code: strip _day/_night suffix
        if symbol_code and "_" in symbol_code:
            symbol_code = symbol_code.split("_")[0]


        # Build daily forecast from timeseries (group by date)
        daily_map: Dict[str, Dict[str, Any]] = {}
        for entry in timeseries:
            # MET Norway uses "time" not "validTime"
            valid_time = entry.get("time", "")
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
            entry_data = entry.get("data", {}) or {}
            entry_instant = entry_data.get("instant", {}) or {}
            entry_next_1h = entry_data.get("next_1_hours", {}) or {}
            entry_next_6h = entry_data.get("next_6_hours", {}) or {}
            entry_instant_details = entry_instant.get("details", {}) or {}
            entry_next_6h_details = entry_next_6h.get("details", {}) or {}

            temp = entry_instant_details.get("air_temperature")
            if temp is not None:
                cur = daily_map[date]
                if cur["temperature_max"] is None or temp > cur["temperature_max"]:
                    cur["temperature_max"] = temp
                if cur["temperature_min"] is None or temp < cur["temperature_min"]:
                    cur["temperature_min"] = temp

            # Precipitation probability from next_6_hours
            entry_pop = entry_next_6h_details.get(
                "probability_of_precipitation"
            )
            if entry_pop is not None:
                cur = daily_map[date]
                cur_pop = cur["precipitation_probability_max"]
                if cur_pop is None or entry_pop > cur_pop:
                    cur["precipitation_probability_max"] = entry_pop

            # Precipitation amount from next_1_hours
            entry_precip = entry_next_1h.get("details", {}) or {}
            entry_precip_amount = entry_precip.get("precipitation_amount")
            if entry_precip_amount is not None:
                cur = daily_map[date]
                cur_sum = cur["precipitation_sum"]
                cur["precipitation_sum"] = (
                    entry_precip_amount if cur_sum is None
                    else cur_sum + entry_precip_amount
                )

            # Weather symbol from next_1_hours summary
            entry_symbol = entry_next_1h.get("summary", {}) or {}
            entry_sym_code = entry_symbol.get("symbol_code")
            if entry_sym_code and not daily_map[date]["weather"]:
                cur = daily_map[date]
                cur["weather_code"] = None
                cur["weather"] = entry_sym_code
                cur["weather_description"] = self._localize_symbol(
                    entry_sym_code, language
                )

        daily_forecast = list(daily_map.values())[:forecast_days]

        return {
            "source": "met-norway",
            "retrieved_at": datetime.now(timezone.utc).isoformat(),
            "is_fallback": True,
            "is_stale": False,
            "current": {
                "temperature": temperature,
                "precipitation_probability": normalize_probability(
                    precipitation_probability, scale="percent"
                ),
                "weather_code": None,
                "weather_description": self._localize_symbol(symbol_code, language),
            },
            "daily": daily_forecast,
            "city": city,
            "latitude": latitude,
            "longitude": longitude,
        }

    def _localize_symbol(self, symbol_code: str, language: str) -> str:
        # MET Norway symbol_code may include _day/_night suffixes, e.g. clearsky_day.
        # Strip the suffix before lookup so clearsky_day -> clearsky.
        base_code = symbol_code.split("_")[0] if symbol_code else "unknown"
        # Group related codes: rain_showers -> rain, heavyrain -> rain, etc.
        code_groups = {
            "clearsky": {"clearsky", "fair"},
            "partlycloudy": {"partlycloudy"},
            "cloudy": {"cloudy", "overcast"},
            "rain": {"rain", "heavyrain", "lightrain", "rain_showers", "rain_showers_and_thunder", "sleet_showers"},
            "snow": {"snow", "heavysnow", "lightsnow", "snow_showers", "sleet"},
            "thunder": {"thunder", "thunderstorm"},
        }
        descriptions = {
            "zh-TW": {"clearsky": "晴朗", "partlycloudy": "部分多雲", "cloudy": "多雲",
                      "rain": "雨", "snow": "雪", "thunder": "雷暴", "unknown": "未知"},
            "en": {"clearsky": "Clear", "partlycloudy": "Partly cloudy", "cloudy": "Cloudy",
                   "rain": "Rain", "snow": "Snow", "thunder": "Thunderstorm", "unknown": "Unknown"},
            "ja": {"clearsky": "快晴", "partlycloudy": "一部曇り", "cloudy": "曇り",
                   "rain": "雨", "snow": "雪", "thunder": "雷雨", "unknown": "不明"},
        }
        lang_map = descriptions.get(language, descriptions["zh-TW"])
        # Find which group the base_code belongs to
        for group_name, codes in code_groups.items():
            if base_code in codes:
                return lang_map.get(group_name, lang_map["unknown"])
        return lang_map.get(base_code, lang_map["unknown"])
