"""Weather client interface and provider implementations for fallback system."""

import logging
from abc import ABC, abstractmethod
from datetime import datetime, timezone
from typing import Any

import httpx

from src.observability.weather_normalizer import normalize_probability

logger = logging.getLogger(__name__)

# Providers are called once each; failures are not retried on the same provider.
# The fallback coordinator switches to the next provider on any failure.
SYNC_OK_MINUTES = 60


def _fetch_once(
    client: httpx.Client,
    method: str,
    url: str,
    **kwargs,
) -> httpx.Response:
    """Execute a single HTTP request without retrying on the same provider.

    Any failure (429, 5xx, timeout, connection error) is raised immediately so
    the fallback coordinator can switch to the next provider.
    """
    resp = client.request(method, url, **kwargs)
    resp.raise_for_status()
    return resp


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
    ) -> dict[str, Any]:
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
    ) -> dict[str, Any]:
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

        resp = _fetch_once(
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

        # Get current precipitation probability from hourly, matched by current.time
        # Open-Meteo hourly array starts at 00:00 local time; current.time tells us
        # which hour is "now", so we must match indices rather than taking [0].
        hourly_times = hourly.get("time", []) or []
        hourly_precip_probs = hourly.get("precipitation_probability", []) or []
        current_precip_prob = None
        current_time = current.get("time")
        if current_time and hourly_times and hourly_precip_probs:
            try:
                idx = hourly_times.index(current_time)
                current_precip_prob = hourly_precip_probs[idx]
            except (ValueError, IndexError):
                # current.time not found in hourly array; leave as None rather than
                # guessing the wrong hour.
                current_precip_prob = None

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
            "forecast_time": current.get("time"),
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

    def _code_to_description(self, code: int | None) -> str:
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
    ) -> dict[str, Any]:
        if not self.api_key:
            raise RuntimeError("WeatherAPI key not configured")

        params = {
            "key": self.api_key,
            "q": city,
            "days": max(1, min(forecast_days, 3)),
            "aqi": "no",
            "alerts": "no",
        }

        resp = _fetch_once(
            self._client, "GET", self.base_url, params=params
        )
        data = resp.json()

        location = data.get("location", {}) or {}
        current = data.get("current", {}) or {}
        forecast = data.get("forecast", {}) or {}
        forecast_day = (forecast.get("forecastday") or [])[:forecast_days]

        condition = current.get("condition", {}) or {}
        condition_text = condition.get("text", "unknown")

        # Current precipitation probability: WeatherAPI current does not provide
        # chance_of_rain directly. Fall back to the first forecast day's
        # daily_chance_of_rain so the fallback source still reports a value.
        current_precip_probability = current.get("precipitation_probability")
        if current_precip_probability is None and forecast_day:
            current_precip_probability = (
                forecast_day[0].get("day", {}).get("daily_chance_of_rain")
            )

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
            "forecast_time": current.get("last_updated"),
            "is_fallback": True,
            "is_stale": False,
            "current": {
                "temperature": current.get("temp_c"),
                "precipitation_probability": normalize_probability(
                    current_precip_probability, scale="percent"
                ),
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
    ) -> dict[str, Any]:
        params = {
            "lat": round(latitude, 4),
            "lon": round(longitude, 4),
        }

        resp = _fetch_once(
            self._client, "GET", self.base_url, params=params
        )
        data = resp.json()

        properties = data.get("properties", {}) or {}
        timeseries = properties.get("timeseries", []) or []

        # Current: first timeseries entry, only if it is close enough to now.
        # MET Norway provides forecasts, not observations; using a distant future
        # first entry as "current" would misrepresent the present weather.
        current_entry = timeseries[0] if timeseries else {}
        current_data = current_entry.get("data", {}) or {}
        instant = current_data.get("instant", {}) or {}

        instant_details = instant.get("details", {}) or {}
        current_time_str = current_entry.get("time", "")
        current_dt = None
        if current_time_str:
            try:
                current_dt = datetime.fromisoformat(
                    current_time_str.replace("Z", "+00:00")
                )
            except ValueError:
                current_dt = None

        now_utc = datetime.now(timezone.utc)
        forecast_time_gap_minutes = None
        if current_dt is not None:
            if current_dt.tzinfo is None:
                current_dt = current_dt.replace(tzinfo=timezone.utc)
            forecast_time_gap_minutes = abs(
                (current_dt - now_utc).total_seconds()
            ) / 60

        temperature = instant_details.get("air_temperature")
        if (
            forecast_time_gap_minutes is not None
            and forecast_time_gap_minutes > SYNC_OK_MINUTES
        ):
            # First forecast is too far from now; do not present it as current.
            temperature = None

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

        # Keep original symbol_code (e.g. partlycloudy_day) — do not strip suffix.

        # Build daily forecast from timeseries (group by date)
        daily_map: dict[str, dict[str, Any]] = {}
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
            entry_next_12h = entry_data.get("next_12_hours", {}) or {}
            entry_instant_details = entry_instant.get("details", {}) or {}

            # Temperature: prefer next_6_hours max/min when available,
            # otherwise fall back to instant temperature tracking.
            entry_next_6h_details = entry_next_6h.get("details", {}) or {}
            temp_max = entry_next_6h_details.get("air_temperature_max")
            temp_min = entry_next_6h_details.get("air_temperature_min")
            cur = daily_map[date]
            if temp_max is not None:
                cur["temperature_max"] = temp_max
            if temp_min is not None:
                cur["temperature_min"] = temp_min
            temp = entry_instant_details.get("air_temperature")
            if temp is not None:
                if cur["temperature_max"] is None or temp > cur["temperature_max"]:
                    cur["temperature_max"] = temp
                if cur["temperature_min"] is None or temp < cur["temperature_min"]:
                    cur["temperature_min"] = temp

            # Determine forecast interval to pick matching precipitation period.
            period_name = None
            try:
                entry_idx = timeseries.index(entry)
            except ValueError:
                entry_idx = -1
            if entry_idx >= 0 and entry_idx + 1 < len(timeseries):
                try:
                    from datetime import datetime as _dt
                    start = _dt.fromisoformat(valid_time.replace("Z", "+00:00"))
                    nxt = _dt.fromisoformat(timeseries[entry_idx + 1]["time"].replace("Z", "+00:00"))
                    interval_hours = (nxt - start).total_seconds() / 3600
                except (ValueError, KeyError):
                    interval_hours = None
            else:
                interval_hours = None

            if interval_hours is not None:
                if interval_hours <= 1.01:
                    period_name = "next_1_hours"
                elif interval_hours <= 6.01:
                    period_name = "next_6_hours"
                elif interval_hours <= 12.01:
                    period_name = "next_12_hours"

            period = entry_data.get(period_name) or {}
            period_details = period.get("details") or {}

            # Precipitation probability from matching period.
            entry_pop = period_details.get("probability_of_precipitation")
            if entry_pop is not None:
                cur_pop = cur["precipitation_probability_max"]
                if cur_pop is None or entry_pop > cur_pop:
                    cur["precipitation_probability_max"] = entry_pop

            # Precipitation amount from matching period (do not double-count
            # overlapping periods).
            entry_precip_amount = period_details.get("precipitation_amount")
            if entry_precip_amount is not None:
                cur_sum = cur["precipitation_sum"]
                cur["precipitation_sum"] = (
                    entry_precip_amount if cur_sum is None
                    else cur_sum + entry_precip_amount
                )

            # Weather symbol from matching period summary.
            entry_symbol = (period.get("summary") or {}).get("symbol_code")
            if entry_symbol and not cur["weather"]:
                cur["weather_code"] = None
                cur["weather"] = entry_symbol
                cur["weather_description"] = self._localize_symbol(
                    entry_symbol, language
                )

        daily_forecast = list(daily_map.values())[:forecast_days]

        return {
            "source": "met-norway",
            "retrieved_at": datetime.now(timezone.utc).isoformat(),
            "forecast_time": current_entry.get("time"),
            "forecast_time_gap_minutes": (
                round(forecast_time_gap_minutes, 1)
                if forecast_time_gap_minutes is not None
                else None
            ),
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
        # Keep original value — stripping suffix loses day/night distinction.
        descriptions = {
            "zh-TW": {"clearsky": "晴朗", "clearsky_day": "晴朗", "clearsky_night": "晴朗",
                      "partlycloudy": "部分多雲", "partlycloudy_day": "部分多雲", "partlycloudy_night": "部分多雲",
                      "cloudy": "多雲", "cloudy_day": "多雲", "cloudy_night": "多雲",
                      "overcast": "陰天", "overcast_day": "陰天", "overcast_night": "陰天",
                      "rain": "雨", "rain_day": "雨", "rain_night": "雨",
                      "heavyrain": "大雨", "heavyrain_day": "大雨", "heavyrain_night": "大雨",
                      "lightrain": "小雨", "lightrain_day": "小雨", "lightrain_night": "小雨",
                      "rain_showers": "陣雨", "rain_showers_day": "陣雨", "rain_showers_night": "陣雨",
                      "snow": "雪", "snow_day": "雪", "snow_night": "雪",
                      "heavysnow": "大雪", "heavysnow_day": "大雪", "heavysnow_night": "大雪",
                      "lightsnow": "小雪", "lightsnow_day": "小雪", "lightsnow_night": "小雪",
                      "snow_showers": "陣雪", "snow_showers_day": "陣雪", "snow_showers_night": "陣雪",
                      "sleet": "雨夾雪", "sleet_day": "雨夾雪", "sleet_night": "雨夾雪",
                      "thunder": "雷暴", "thunder_day": "雷暴", "thunder_night": "雷暴",
                      "unknown": "未知"},
            "en": {"clearsky": "Clear", "clearsky_day": "Clear", "clearsky_night": "Clear",
                   "partlycloudy": "Partly cloudy", "partlycloudy_day": "Partly cloudy", "partlycloudy_night": "Partly cloudy",
                   "cloudy": "Cloudy", "cloudy_day": "Cloudy", "cloudy_night": "Cloudy",
                   "overcast": "Overcast", "overcast_day": "Overcast", "overcast_night": "Overcast",
                   "rain": "Rain", "rain_day": "Rain", "rain_night": "Rain",
                   "heavyrain": "Heavy rain", "heavyrain_day": "Heavy rain", "heavyrain_night": "Heavy rain",
                   "lightrain": "Light rain", "lightrain_day": "Light rain", "lightrain_night": "Light rain",
                   "rain_showers": "Rain showers", "rain_showers_day": "Rain showers", "rain_showers_night": "Rain showers",
                   "snow": "Snow", "snow_day": "Snow", "snow_night": "Snow",
                   "heavysnow": "Heavy snow", "heavysnow_day": "Heavy snow", "heavysnow_night": "Heavy snow",
                   "lightsnow": "Light snow", "lightsnow_day": "Light snow", "lightsnow_night": "Light snow",
                   "snow_showers": "Snow showers", "snow_showers_day": "Snow showers", "snow_showers_night": "Snow showers",
                   "sleet": "Sleet", "sleet_day": "Sleet", "sleet_night": "Sleet",
                   "thunder": "Thunderstorm", "thunder_day": "Thunderstorm", "thunder_night": "Thunderstorm",
                   "unknown": "Unknown"},
            "ja": {"clearsky": "快晴", "clearsky_day": "快晴", "clearsky_night": "快晴",
                   "partlycloudy": "一部曇り", "partlycloudy_day": "一部曇り", "partlycloudy_night": "一部曇り",
                   "cloudy": "曇り", "cloudy_day": "曇り", "cloudy_night": "曇り",
                   "overcast": "曇天", "overcast_day": "曇天", "overcast_night": "曇天",
                   "rain": "雨", "rain_day": "雨", "rain_night": "雨",
                   "heavyrain": "大雨", "heavyrain_day": "大雨", "heavyrain_night": "大雨",
                   "lightrain": "小雨", "lightrain_day": "小雨", "lightrain_night": "小雨",
                   "rain_showers": "にわか雨", "rain_showers_day": "にわか雨", "rain_showers_night": "にわか雨",
                   "snow": "雪", "snow_day": "雪", "snow_night": "雪",
                   "heavysnow": "大雪", "heavysnow_day": "大雪", "heavysnow_night": "大雪",
                   "lightsnow": "小雪", "lightsnow_day": "小雪", "lightsnow_night": "小雪",
                   "snow_showers": "にわか雪", "snow_showers_day": "にわか雪", "snow_showers_night": "にわか雪",
                   "sleet": "みぞれ", "sleet_day": "みぞれ", "sleet_night": "みぞれ",
                   "thunder": "雷雨", "thunder_day": "雷雨", "thunder_night": "雷雨",
                   "unknown": "不明"},
        }
        lang_map = descriptions.get(language, descriptions["zh-TW"])
        return lang_map.get(symbol_code, lang_map["unknown"])
