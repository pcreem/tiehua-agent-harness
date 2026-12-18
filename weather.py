"""本地天氣多來源測試腳本 - 一次查詢 Open-Meteo、MET Norway、WeatherAPI"""

import json
import os
from datetime import datetime, timezone
from dotenv import load_dotenv
import httpx

load_dotenv()

WEATHERAPI_KEY = os.getenv("WEATHERAPI_KEY")
TAIPEI_LAT = 25.033
TAIPEI_LON = 121.565

headers = {
    "User-Agent": "tiehua-agent-harness/1.0 (contact: hihij31894@blogwoman.com)",
    "Accept": "application/json",
}


def safe_get(data, key, index, default=None):
    """Safely get array element by index, returning default if out of range."""
    values = data.get(key) or []
    if not isinstance(values, list):
        return default
    return values[index] if index < len(values) else default


def fetch_openmeteo():
    """Open-Meteo - 無 API Key
    current 使用 precipitation（降水量），降雨機率從 hourly 取得。
    """
    url = "https://api.open-meteo.com/v1/forecast"
    params = {
        "latitude": TAIPEI_LAT,
        "longitude": TAIPEI_LON,
        "current": "temperature_2m,precipitation,weather_code",
        "hourly": "precipitation_probability",
        "daily": "temperature_2m_max,temperature_2m_min,precipitation_probability_max,precipitation_sum,weather_code",
        "timezone": "Asia/Taipei",
        "forecast_days": 3,
    }
    with httpx.Client(timeout=15, headers=headers) as client:
        resp = client.get(url, params=params)
        resp.raise_for_status()
        data = resp.json()
    current = data.get("current", {}) or {}
    daily = data.get("daily", {}) or {}
    hourly = data.get("hourly", {}) or {}

    hourly_times = hourly.get("time", []) or []
    hourly_precip_probs = hourly.get("precipitation_probability", []) or []
    current_precip_prob = None
    if hourly_times and hourly_precip_probs:
        current_precip_prob = hourly_precip_probs[0]

    return {
        "source": "open-meteo",
        "retrieved_at": datetime.now(timezone.utc).isoformat(),
        "current_temp": current.get("temperature_2m"),
        "current_precipitation": current.get("precipitation"),
        "current_precip_prob": current_precip_prob,
        "current_weather_code": current.get("weather_code"),
        "daily": [
            {
                "date": safe_get(daily, "time", i),
                "temp_max": safe_get(daily, "temperature_2m_max", i),
                "temp_min": safe_get(daily, "temperature_2m_min", i),
                "precip_prob_max": safe_get(daily, "precipitation_probability_max", i),
                "precip_sum": safe_get(daily, "precipitation_sum", i),
                "weather_code": safe_get(daily, "weather_code", i),
            }
            for i in range(min(3, len(daily.get("time", []))))
        ],
    }


def fetch_metnorway():
    """MET Norway - 無 API Key，需 User-Agent
    遍歷 next_1_hours / next_6_hours / next_12_hours 取得 symbol_code 與 precipitation_probability。
    """
    url = "https://api.met.no/weatherapi/locationforecast/2.0/compact"
    params = {"lat": round(TAIPEI_LAT, 4), "lon": round(TAIPEI_LON, 4)}
    with httpx.Client(timeout=15, headers=headers) as client:
        resp = client.get(url, params=params)
        resp.raise_for_status()
        data = resp.json()
    timeseries = data.get("properties", {}).get("timeseries", [])
    if not timeseries:
        return {"source": "met-norway", "error": "No timeseries data"}
    first = timeseries[0]
    current_data = first.get("data", {}) or {}
    instant = current_data.get("instant", {}) or {}

    temperature = instant.get("details", {}).get("air_temperature")

    symbol_code = "unknown"
    precipitation_probability = None

    for period_name in ("next_1_hours", "next_6_hours", "next_12_hours"):
        period = current_data.get(period_name) or {}
        details = period.get("details") or {}
        summary = period.get("summary") or {}

        if precipitation_probability is None:
            precipitation_probability = details.get("probability_of_precipitation")

        if symbol_code == "unknown":
            symbol_code = summary.get("symbol_code", "unknown")

    if symbol_code and "_" in symbol_code:
        symbol_code = symbol_code.split("_")[0]

    # Daily forecast grouped by date
    daily_map = {}
    for entry in timeseries:
        valid_time = entry.get("time", "")
        if not valid_time:
            continue
        date = valid_time[:10]
        if date not in daily_map:
            daily_map[date] = {
                "date": date,
                "temp_max": None,
                "temp_min": None,
                "precip_prob_max": None,
                "precip_sum": None,
                "symbol_code": None,
            }
        entry_data = entry.get("data", {}) or {}
        entry_instant = entry_data.get("instant", {}) or {}
        entry_next_1h = entry_data.get("next_1_hours", {}) or {}
        entry_next_6h = entry_data.get("next_6_hours", {}) or {}

        entry_instant_details = entry_instant.get("details", {}) or {}
        temp = entry_instant_details.get("air_temperature")
        if temp is not None:
            cur = daily_map[date]
            if cur["temp_max"] is None or temp > cur["temp_max"]:
                cur["temp_max"] = temp
            if cur["temp_min"] is None or temp < cur["temp_min"]:
                cur["temp_min"] = temp

        entry_pop = entry_next_6h.get("details", {}).get("probability_of_precipitation")
        if entry_pop is not None:
            cur = daily_map[date]
            if cur["precip_prob_max"] is None or entry_pop > cur["precip_prob_max"]:
                cur["precip_prob_max"] = entry_pop

        entry_precip = entry_next_1h.get("details", {}) or {}
        entry_precip_amount = entry_precip.get("precipitation_amount")
        if entry_precip_amount is not None:
            cur = daily_map[date]
            cur["precip_sum"] = entry_precip_amount if cur["precip_sum"] is None else cur["precip_sum"] + entry_precip_amount

        entry_symbol = entry_next_1h.get("summary", {}) or {}
        entry_sym_code = entry_symbol.get("symbol_code")
        if entry_sym_code and not daily_map[date]["symbol_code"]:
            daily_map[date]["symbol_code"] = entry_sym_code

    daily_list = list(daily_map.values())[:3]

    return {
        "source": "met-norway",
        "retrieved_at": datetime.now(timezone.utc).isoformat(),
        "current_temp": temperature,
        "current_symbol_code": symbol_code,
        "current_precip_prob": precipitation_probability,
        "updated_at": data.get("properties", {}).get("meta", {}).get("updated_at"),
        "daily": daily_list,
    }


def fetch_weatherapi():
    """WeatherAPI - 需 API Key"""
    if not WEATHERAPI_KEY:
        return {"source": "weatherapi", "error": "WEATHERAPI_KEY not set"}
    url = "https://api.weatherapi.com/v1/forecast.json"
    params = {
        "key": WEATHERAPI_KEY,
        "q": "台北",
        "days": 3,
        "aqi": "no",
        "alerts": "no",
    }
    with httpx.Client(timeout=15, headers=headers) as client:
        resp = client.get(url, params=params)
        resp.raise_for_status()
        data = resp.json()
    location = data.get("location", {})
    current = data.get("current", {})
    condition = current.get("condition", {})
    forecast = data.get("forecast", {}).get("forecastday", [])
    return {
        "source": "weatherapi",
        "retrieved_at": datetime.now(timezone.utc).isoformat(),
        "city": location.get("name"),
        "current_temp": current.get("temp_c"),
        "current_condition": condition.get("text"),
        "current_condition_code": condition.get("code"),
        "daily": [
            {
                "date": day.get("date"),
                "temp_max": day.get("day", {}).get("maxtemp_c"),
                "temp_min": day.get("day", {}).get("mintemp_c"),
                "precip_prob_max": day.get("day", {}).get("daily_chance_of_rain"),
                "precip_sum": day.get("day", {}).get("totalprecip_mm"),
                "condition": day.get("day", {}).get("condition", {}).get("text"),
            }
            for day in forecast[:3]
        ],
    }


if __name__ == "__main__":
    print("=" * 60)
    print("台北天氣多來源查詢測試")
    print("=" * 60)

    for fetch_fn in [fetch_openmeteo, fetch_metnorway, fetch_weatherapi]:
        print(f"\n--- {fetch_fn.__name__.replace('fetch_', '').upper()} ---")
        try:
            result = fetch_fn()
            print(json.dumps(result, ensure_ascii=False, indent=2))
        except Exception as e:
            print(f"錯誤: {type(e).__name__}: {e}")

    print("\n" + "=" * 60)
    print("測試結束")
    print("=" * 60)
