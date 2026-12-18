"""本地天氣多來源測試腳本 (V3) - 一次查詢 Open-Meteo、MET Norway、WeatherAPI

架構：
Layer 1 — Data Fetching：獨立 API 抓取，保留原始資料
Layer 2 — Normalization & Validation：時區、單位、欄位統一，品質檢查
Layer 3 — Temporal Intelligence：即時觀測 vs 逐時預報分離，時間對齊
Layer 4 — Weather Intelligence：溫度共識、降雨共識、跨來源一致性、可信度評估
Layer 5 — Agent-ready Output：結構化輸出，供 Tiehua Agent 使用
"""

import itertools
import json
import os
import sys
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import httpx
from dotenv import load_dotenv

load_dotenv()

WEATHERAPI_KEY = os.getenv("WEATHERAPI_KEY")
TAIPEI_LAT = 25.033
TAIPEI_LON = 121.565
TAIPEI_TZ = ZoneInfo("Asia/Taipei")

SYNC_OK_MINUTES = 60
SYNC_WARN_MINUTES = 180
MAX_AGE_MINUTES = 180  # 資料超過此分鐘數視為過期

RAIN_SPREAD_GOOD = 15
RAIN_SPREAD_FAIR = 30

TEMP_SPREAD_GOOD = 1.0
TEMP_SPREAD_FAIR = 3.0

MAX_PRECIP_MM = 500  # 單日降雨量合理上限（mm）

headers = {
    "User-Agent": "tiehua-agent-harness/1.0 (contact: hihij31894@blogwoman.com)",
    "Accept": "application/json",
}


def safe_get(data, key, index, default=None):
    """Safely get array element by index, with negative index protection."""
    values = data.get(key) or []
    if not isinstance(values, list):
        return default
    if not isinstance(index, int) or index < 0:
        return default
    return values[index] if index < len(values) else default


def parse_provider_time(value, source_tz=timezone.utc):
    """解析各供應商的時間字串為 aware datetime。

    參數：
        value: ISO 8601 字串或 datetime 物件
        source_tz: 當字串無時區資訊時，預設該資料所屬的時區。
                   Open-Meteo 設 timezone=Asia/Taipei 時，回傳台北當地時間。
                   MET Norway 回傳 UTC 時間（帶 Z 或不帶時區）。
                   WeatherAPI 回傳當地時間（台北）。

    回傳 aware datetime（UTC），失敗回傳 None。
    """
    if not value:
        return None
    try:
        if isinstance(value, datetime):
            dt = value
        else:
            dt = datetime.fromisoformat(value.replace("Z", "+00:00"))

        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=source_tz)

        # 統一轉成 UTC 供內部比較使用
        return dt.astimezone(timezone.utc)
    except (ValueError, TypeError):
        return None


def parse_provider_time_local(value, source_tz=timezone.utc):
    """如 parse_provider_time，但回傳原始時區的 aware datetime（不轉 UTC）。

    用於需要保留原始時區資訊的場景（例如顯示給使用者）。
    """
    if not value:
        return None
    try:
        if isinstance(value, datetime):
            dt = value
        else:
            dt = datetime.fromisoformat(value.replace("Z", "+00:00"))

        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=source_tz)

        return dt
    except (ValueError, TypeError):
        return None


def to_taipei_iso(dt):
    """將 aware datetime 轉換為 Asia/Taipei 的 ISO 8601 字串。"""
    if dt is None:
        return None
    try:
        return dt.astimezone(TAIPEI_TZ).isoformat()
    except Exception:
        return None


def to_utc_iso(dt):
    """將 aware datetime 轉換為 UTC 的 ISO 8601 字串。"""
    if dt is None:
        return None
    try:
        return dt.astimezone(timezone.utc).isoformat()
    except Exception:
        return None


def find_closest_hourly_temp(times, temps, target_dt, max_diff_minutes=SYNC_OK_MINUTES):
    """在 hourly time 陣列中找到最接近 target_dt 的溫度。

    若時間差超過 max_diff_minutes，回傳 None。
    只取預報有效時間，不做跨小時推算。
    """
    if not times or not temps or target_dt is None:
        return None

    best_idx = None
    best_diff = None

    for i, t in enumerate(times):
        dt = parse_provider_time(t, source_tz=timezone.utc)
        if dt is None:
            continue
        diff = abs((dt - target_dt).total_seconds()) / 60
        if best_diff is None or diff < best_diff:
            best_diff = diff
            best_idx = i

    if best_idx is None:
        return None

    if best_diff > max_diff_minutes:
        return None

    return temps[best_idx] if best_idx < len(temps) else None


def find_hourly_precip_prob(times, probs, target_dt, max_diff_minutes=SYNC_OK_MINUTES):
    """在 hourly time 陣列中找到最接近 target_dt 的降雨機率。"""
    if not times or not probs or target_dt is None:
        return None

    best_idx = None
    best_diff = None

    for i, t in enumerate(times):
        dt = parse_provider_time(t, source_tz=timezone.utc)
        if dt is None:
            continue
        diff = abs((dt - target_dt).total_seconds()) / 60
        if best_diff is None or diff < best_diff:
            best_diff = diff
            best_idx = i

    if best_idx is None:
        return None

    if best_diff > max_diff_minutes:
        return None

    return probs[best_idx] if best_idx < len(probs) else None


def fetch_openmeteo():
    """Open-Meteo - 無 API Key
    current 使用 precipitation（降水量），降雨機率從 hourly 取得。
    """
    url = "https://api.open-meteo.com/v1/forecast"
    params = {
        "latitude": TAIPEI_LAT,
        "longitude": TAIPEI_LON,
        "current": "temperature_2m,precipitation,weather_code",
        "hourly": "temperature_2m,precipitation_probability",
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
    hourly_temps = hourly.get("temperature_2m", []) or []
    hourly_precip_probs = hourly.get("precipitation_probability", []) or []

    current_time_raw = current.get("time")
    current_dt = parse_provider_time(current_time_raw, source_tz=TAIPEI_TZ)

    # Open-Meteo hourly time 已經是 Asia/Taipei 字串（因為設了 timezone=Asia/Taipei）
    # 找與 current 同小時的 precipitation_probability
    current_hour_precip_prob = None
    if current_dt and hourly_times:
        target_hour = current_dt.replace(minute=0, second=0, microsecond=0)
        for i, t in enumerate(hourly_times):
            t_dt = parse_provider_time(t, source_tz=TAIPEI_TZ)
            if t_dt and t_dt.replace(minute=0, second=0, microsecond=0) == target_hour:
                current_hour_precip_prob = hourly_precip_probs[i] if i < len(hourly_precip_probs) else None
                break

    retrieved_at = datetime.now(timezone.utc).isoformat()
    current_hour_iso = (
        to_taipei_iso(current_dt.replace(minute=0, second=0, microsecond=0))
        if current_dt else None
    )

    return {
        "source": "open-meteo",
        "retrieved_at": retrieved_at,
        "observed_at": None,
        "model_valid_at": to_taipei_iso(current_dt),
        "forecast_valid_at": to_taipei_iso(current_dt),
        "provider_updated_at": retrieved_at,
        "hourly_times": hourly_times,
        "hourly_temps": hourly_temps,
        "hourly_precip_probs": hourly_precip_probs,
        "current": {
            "temperature": current.get("temperature_2m"),
            "precipitation": current.get("precipitation"),
            "precipitation_valid_at": to_taipei_iso(current_dt),
            "precipitation_period": "current_hour",
            "precipitation_probability": current_hour_precip_prob,
            "precipitation_probability_valid_at": current_hour_iso,
            "precipitation_probability_period": "current_hour",
            "weather_code": current.get("weather_code"),
            "data_type": "model_current",
        },
        "daily": [
            {
                "date": safe_get(daily, "time", i),
                "temp_max": safe_get(daily, "temperature_2m_max", i),
                "temp_min": safe_get(daily, "temperature_2m_min", i),
                "precip_prob_max": safe_get(daily, "precipitation_probability_max", i),
                "precip_sum_mm": safe_get(daily, "precipitation_sum", i),
                "weather_code": safe_get(daily, "weather_code", i),
                "quality": {
                    "temperature": "valid" if (
                        safe_get(daily, "temperature_2m_max", i) is not None
                        and safe_get(daily, "temperature_2m_min", i) is not None
                    ) else "missing",
                    "precipitation": "valid" if (
                        safe_get(daily, "precipitation_sum", i) is not None
                    ) else "missing",
                },
            }
            for i in range(min(3, len(daily.get("time", []))))
        ],
        "metadata": {
            "observed_at": None,
            "model_valid_at": to_taipei_iso(current_dt),
            "forecast_valid_at": to_taipei_iso(current_dt),
            "provider_updated_at": None,
        },
        "_hourly_source_tz": "taipei",
    }

def fetch_metnorway():
    """
    MET Norway Locationforecast 2.0

    - UTC 原始時間統一轉 Asia/Taipei
    - Instant temperature 保留為逐時預報溫度
    - Precipitation probability 保留所屬預報區間，沒有資料則保留 None
    - Daily precipitation 只累加 next_1_hours
    - 不完整的每日降雨量明確標記
    - 支援逐時與六小時解析度混合的 timeseries
    - observed_at 設為 None，因為 MET Norway 提供的是預報而非實際地面觀測
    """
    url = "https://api.met.no/weatherapi/locationforecast/2.0/compact"

    params = {
        "lat": round(TAIPEI_LAT, 4),
        "lon": round(TAIPEI_LON, 4),
    }

    with httpx.Client(timeout=15, headers=headers) as client:
        resp = client.get(url, params=params)
        resp.raise_for_status()
        data = resp.json()

    properties = data.get("properties", {}) or {}
    timeseries = properties.get("timeseries", []) or []
    meta = properties.get("meta", {}) or {}

    if not timeseries:
        return {
            "source": "met-norway",
            "error": "No timeseries data",
        }

    provider_updated_dt = parse_provider_time(
        meta.get("updated_at"),
        source_tz=timezone.utc,
    )

    # --------------------------------------------------
    # 1. Parse forecast entries
    # --------------------------------------------------

    entries = []

    for item in timeseries:
        dt = parse_provider_time(
            item.get("time"),
            source_tz=timezone.utc,
        )

        if dt is None:
            continue

        entry_data = item.get("data", {}) or {}
        instant = entry_data.get("instant", {}) or {}
        instant_details = instant.get("details", {}) or {}

        entries.append({
            "dt": dt,
            "data": entry_data,
            "temperature": instant_details.get("air_temperature"),
        })

    entries.sort(key=lambda x: x["dt"])

    if not entries:
        return {
            "source": "met-norway",
            "error": "No valid forecast timestamps",
        }

    first = entries[0]
    first_data = first["data"]
    first_dt = first["dt"]

    # --------------------------------------------------
    # 2. Current forecast snapshot
    # --------------------------------------------------

    now_utc = datetime.now(timezone.utc)
    first_gap_minutes = (
        abs((first_dt - now_utc).total_seconds()) / 60 if first_dt else None
    )
    # 只有當第一筆預報與現在時間足夠接近時，才視為當前狀態；
    # 否則避免用未來預報冒充即時觀測。
    temperature = first["temperature"] if (
        first_gap_minutes is not None and first_gap_minutes <= SYNC_OK_MINUTES
    ) else None

    precipitation_probability = None
    precipitation_probability_period = None
    symbol_code = "unknown"

    # 優先使用最短可用預報區間。
    for period_name in (
        "next_1_hours",
        "next_6_hours",
        "next_12_hours",
    ):
        period = first_data.get(period_name) or {}
        details = period.get("details") or {}
        summary = period.get("summary") or {}

        if (
            precipitation_probability is None
            and details.get("probability_of_precipitation") is not None
        ):
            precipitation_probability = (
                details["probability_of_precipitation"]
            )
            precipitation_probability_period = period_name

        if symbol_code == "unknown":
            code = summary.get("symbol_code")
            if code:
                symbol_code = code.split("_")[0]

    # --------------------------------------------------
    # 3. Hourly temperature forecast
    # --------------------------------------------------

    hourly_times = []
    hourly_temps = []
    hourly_resolutions = []

    sorted_entries = sorted(entries, key=lambda x: x["dt"])

    for i, entry in enumerate(sorted_entries):
        dt_taipei = entry["dt"].astimezone(TAIPEI_TZ)
        hourly_times.append(dt_taipei.isoformat())
        hourly_temps.append(entry["temperature"])

        # 根據相鄰 forecast timestamp 的時間差判斷解析度
        if i == 0:
            # 第一筆無法單獨判斷間隔，參考第二筆；若只有一筆則預設 hourly
            if len(sorted_entries) > 1:
                next_dt = sorted_entries[1]["dt"]
                interval_minutes = abs((next_dt - entry["dt"]).total_seconds()) / 60
                if interval_minutes <= 90:
                    resolution = "hourly"
                elif interval_minutes <= 420:
                    resolution = "coarse_6h"
                else:
                    resolution = f"coarse_{int(interval_minutes)}m"
            else:
                resolution = "hourly"
        else:
            prev_dt = sorted_entries[i - 1]["dt"]
            interval_minutes = abs((entry["dt"] - prev_dt).total_seconds()) / 60
            if interval_minutes <= 90:
                resolution = "hourly"
            elif interval_minutes <= 420:
                resolution = "coarse_6h"
            else:
                resolution = f"coarse_{int(interval_minutes)}m"

        hourly_resolutions.append(resolution)

    # --------------------------------------------------
    # 4. Daily aggregation
    # --------------------------------------------------

    daily_map = {}

    for entry in entries:
        dt = entry["dt"]
        local_date = dt.astimezone(TAIPEI_TZ).date().isoformat()

        if local_date not in daily_map:
            daily_map[local_date] = {
                "date": local_date,
                "forecast_temp_max": None,
                "forecast_temp_min": None,
                "precip_prob_max": None,
                "precip_sum_estimated": 0.0,
                "precip_sum_coverage_hours": 0,
                "precip_sum_complete": False,
                "precip_sum_method": "next_1_hours_sum",
                "symbol_code": None,
                "has_precip_amount": False,
                "has_missing_hourly_precip": False,
                "precipitation_hours": set(),
                "forecast_intervals": [],
            }

        day = daily_map[local_date]
        entry_data = entry["data"]

        # Temperature: instant values
        temp = entry["temperature"]

        if temp is not None:
            if day["forecast_temp_max"] is None:
                day["forecast_temp_max"] = temp
                day["forecast_temp_min"] = temp
            else:
                day["forecast_temp_max"] = max(
                    day["forecast_temp_max"], temp
                )
                day["forecast_temp_min"] = min(
                    day["forecast_temp_min"], temp
                )

        # Precipitation probability:
        # 保留 period probability，不將不同區間相加。
        for period_name in (
            "next_1_hours",
            "next_6_hours",
            "next_12_hours",
        ):
            period = entry_data.get(period_name) or {}
            details = period.get("details") or {}

            pop = details.get("probability_of_precipitation")

            if pop is not None:
                if day["precip_prob_max"] is None:
                    day["precip_prob_max"] = pop
                else:
                    day["precip_prob_max"] = max(
                        day["precip_prob_max"], pop
                    )

        # Precipitation amount:
        # 只使用 next_1_hours，避免 1h / 6h / 12h 重複加總。
        next_1h = entry_data.get("next_1_hours")
        entry_hour = dt.astimezone(TAIPEI_TZ).hour
        interval_end = dt + timedelta(hours=1)

        # 記錄預報區間的起訖時間，用於判斷完整性與重疊檢查
        day["forecast_intervals"].append({
            "start": dt,
            "end": interval_end,
            "hour": entry_hour,
        })

        if next_1h is not None:
            details = next_1h.get("details") or {}
            amount = details.get("precipitation_amount")

            amount_valid = (
                amount is not None
                and isinstance(amount, (int, float))
                and not isinstance(amount, bool)
                and amount == amount  # NaN 檢查
                and amount != float('inf') and amount != float('-inf')
                and amount >= 0
            )

            if amount_valid:
                # 記錄該小時有有效降雨量
                day["precipitation_hours"].add(entry_hour)
                day["precip_sum_estimated"] += amount
                day["precip_sum_coverage_hours"] += 1
                day["has_precip_amount"] = True
            else:
                day["has_missing_hourly_precip"] = True
        else:
            # 該小時完全沒有 next_1h，標記為缺失
            day["has_missing_hourly_precip"] = True

        # Weather symbol
        if day["symbol_code"] is None:
            for period_name in (
                "next_1_hours",
                "next_6_hours",
                "next_12_hours",
            ):
                period = entry_data.get(period_name) or {}
                code = (
                    period.get("summary", {}).get("symbol_code")
                )
                if code:
                    day["symbol_code"] = code
                    break

    # --------------------------------------------------
    # 5. Finalize daily data
    # --------------------------------------------------

    daily_list = []

    for date in sorted(daily_map.keys())[:3]:
        day = daily_map[date]

        # 嚴格檢查：所有 24 個小時都有有效降雨量才標記完整
        coverage_hours = len(day["precipitation_hours"])
        coverage_ratio = round(coverage_hours / 24, 2)

        # 以預報區間的起訖時間判斷是否涵蓋完整的當地日曆日 (00:00～24:00)
        intervals = day.get("forecast_intervals", [])
        covered_hours = set()
        for interval in intervals:
            start = interval["start"]
            end = interval["end"]
            # 計算區間內屬於該日期的小時（使用台北當地小時，與 precipitation_hours 一致）
            current = start
            while current < end:
                covered_hours.add(current.astimezone(TAIPEI_TZ).hour)
                current = current + timedelta(hours=1)

        # 檢查預報區間是否重疊
        sorted_intervals = sorted(intervals, key=lambda x: x["start"])
        has_overlap = False
        for i in range(1, len(sorted_intervals)):
            if sorted_intervals[i]["start"] < sorted_intervals[i - 1]["end"]:
                has_overlap = True
                break

        # 需要完整的 24 小時、每小時都有有效降雨量、且無區間重疊，才標記 complete
        day["precip_sum_complete"] = (
            coverage_hours == 24
            and covered_hours == set(range(24))
            and not day["has_missing_hourly_precip"]
            and not has_overlap
        )
        day["precip_sum_coverage_hours"] = coverage_hours
        day["precip_sum_coverage_ratio"] = coverage_ratio
        day["precip_intervals_overlap"] = has_overlap

        precip_sum = (
            round(day["precip_sum_estimated"], 2)
            if day["has_precip_amount"]
            else None
        )

        daily_list.append({
            "date": day["date"],
            "temp_max": day["forecast_temp_max"],
            "temp_min": day["forecast_temp_min"],
            "precip_prob_max": day["precip_prob_max"],
            "precip_sum_mm": precip_sum,
            "precip_sum_complete": day["precip_sum_complete"],
            "precip_sum_coverage_hours": coverage_hours,
            "precip_sum_coverage_ratio": coverage_ratio,
            "precip_sum_method": day["precip_sum_method"],
            "symbol_code": day["symbol_code"],
            "quality": {
                "temperature": (
                    "valid"
                    if day["forecast_temp_max"] is not None
                    and day["forecast_temp_min"] is not None
                    else "missing"
                ),
                "precipitation": (
                    "valid"
                    if precip_sum is not None
                    else "missing"
                ),
            },
        })

    # --------------------------------------------------
    # 6. Return normalized source data
    # --------------------------------------------------

    forecast_dt = first["dt"]

    return {
        "source": "met-norway",

        "retrieved_at": datetime.now(timezone.utc).isoformat(),

        "observed_at": None,

        "forecast_valid_at": to_taipei_iso(forecast_dt),

        "provider_updated_at": to_taipei_iso(
            provider_updated_dt
        ),

        "hourly_times": hourly_times,

        "hourly_temps": hourly_temps,

        "current": {
            # 注意：這是最近一筆 forecast instant，
            # 並非 MET Norway 的實際地面觀測。
            "temperature": temperature,
            "forecast_time_gap_minutes": first_gap_minutes,
            "precipitation": None,
            "precipitation_probability": precipitation_probability,
            "precipitation_probability_period": (
                precipitation_probability_period
            ),
            "precipitation_probability_missing_reason": (
                None if precipitation_probability is not None
                else "api_field_not_available"
            ),
            "weather_code": symbol_code,
            "data_type": "forecast",
        },

        "daily": daily_list,

        "metadata": {
            "observed_at": None,
            "forecast_valid_at": to_taipei_iso(forecast_dt),
            "provider_updated_at": to_taipei_iso(
                provider_updated_dt
            ),
        },
        "_hourly_source_tz": "taipei",
        "_hourly_resolutions": hourly_resolutions,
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

    current_last_updated_raw = current.get("last_updated")
    current_dt = parse_provider_time(current_last_updated_raw, source_tz=TAIPEI_TZ)

    # 從所有 forecast days 的 hour 取得逐時資料（不限第一天）
    hourly_times = []
    hourly_temps = []
    current_precip_probability = None
    first_hour_valid_at = None
    aligned_hour_valid_at = None

    # Step 1: 收集所有逐時資料（不中斷）
    if forecast:
        for day in forecast:
            hours = day.get("hour", [])
            for hour in hours:
                hour_time_str = hour.get("time")
                hour_dt = parse_provider_time(hour_time_str, source_tz=TAIPEI_TZ)
                if hour_dt is None:
                    continue

                hourly_times.append(hour_time_str)
                hourly_temps.append(hour.get("temp_c"))

                if first_hour_valid_at is None:
                    first_hour_valid_at = hour_dt

    # Step 2: 匹配當前時間的降雨機率（獨立迴圈，不中斷收集）
    matched_prob_time = None
    matched_prob_diff = None
    if forecast and current_dt:
        target_hour = current_dt.replace(minute=0, second=0, microsecond=0)
        best_prob = None
        best_diff = None
        best_prob_time = None

        for day in forecast:
            hours = day.get("hour", [])
            for hour in hours:
                hour_time_str = hour.get("time")
                hour_dt = parse_provider_time(hour_time_str, source_tz=TAIPEI_TZ)
                if hour_dt is None:
                    continue

                if hour_dt.replace(minute=0, second=0, microsecond=0) == target_hour:
                    current_precip_probability = hour.get("chance_of_rain")
                    aligned_hour_valid_at = hour_dt
                    matched_prob_time = hour_dt
                    matched_prob_diff = 0
                    break
                diff = abs((hour_dt - current_dt).total_seconds()) / 60
                if diff <= SYNC_OK_MINUTES and (best_diff is None or diff < best_diff):
                    best_diff = diff
                    best_prob = hour.get("chance_of_rain")
                    best_prob_time = hour_dt

        if current_precip_probability is None:
            current_precip_probability = best_prob
            matched_prob_time = best_prob_time
            matched_prob_diff = best_diff

    # forecast_valid_at 使用與 target 對齊的預報時間，若沒對齊則用第一筆
    forecast_valid_dt = aligned_hour_valid_at if aligned_hour_valid_at else first_hour_valid_at

    return {
        "source": "weatherapi",
        "retrieved_at": datetime.now(timezone.utc).isoformat(),
        "observed_at": to_taipei_iso(current_dt),
        "forecast_valid_at": to_taipei_iso(forecast_valid_dt),
        "provider_updated_at": None,
        "hourly_times": hourly_times,
        "hourly_temps": hourly_temps,
        "current": {
            "temperature": current.get("temp_c"),
            "precipitation": current.get("precip_mm"),
            "precipitation_probability": current_precip_probability,
            "precipitation_probability_valid_at": (
                to_taipei_iso(matched_prob_time) if matched_prob_time else None
            ),
            "precipitation_probability_time_diff_minutes": matched_prob_diff,
            "weather_code": condition.get("code"),
            "data_type": "observation",
        },
        "daily": [
            {
                "date": day.get("date"),
                "temp_max": day.get("day", {}).get("maxtemp_c"),
                "temp_min": day.get("day", {}).get("mintemp_c"),
                "precip_prob_max": day.get("day", {}).get("daily_chance_of_rain"),
                "precip_sum_mm": day.get("day", {}).get("totalprecip_mm"),
                "condition": day.get("day", {}).get("condition", {}).get("text"),
                "quality": {
                    "temperature": "valid" if (
                        day.get("day", {}).get("maxtemp_c") is not None
                        and day.get("day", {}).get("mintemp_c") is not None
                    ) else "missing",
                    "precipitation": "valid" if (
                        day.get("day", {}).get("totalprecip_mm") is not None
                    ) else "missing",
                },
            }
            for day in forecast[:3]
        ],
        "metadata": {
            "observed_at": to_taipei_iso(current_dt),
            "forecast_valid_at": to_taipei_iso(forecast_valid_dt),
            "provider_updated_at": None,
        },
        "_hourly_source_tz": "taipei",
    }


def normalize_day(day):
    """統一每日預報欄位名稱，供後續 Agent 使用。"""
    return {
        "date": day.get("date"),
        "temp_max": day.get("temp_max"),
        "temp_min": day.get("temp_min"),
        "precip_prob_max": day.get("precip_prob_max"),
        "precip_sum_mm": day.get("precip_sum_mm"),
        "precip_sum_complete": day.get("precip_sum_complete"),
        "precip_sum_coverage_hours": day.get("precip_sum_coverage_hours"),
        "precip_sum_method": day.get("precip_sum_method"),
        "symbol_code": day.get("symbol_code"),
        "condition": day.get("condition"),
        "weather_code": day.get("weather_code"),
        "quality": day.get("quality", {
            "temperature": "valid" if (
                day.get("temp_max") is not None
                and day.get("temp_min") is not None
            ) else "missing",
            "precipitation": "valid" if (
                day.get("precip_sum_mm") is not None
            ) else "missing",
        }),
    }


def normalize_current(current):
    """統一即時資料欄位名稱，加入語意註記。"""
    return {
        "temperature": {
            "value": current.get("temperature"),
            "unit": "celsius",
            "data_type": current.get("data_type", "unknown"),
        },
        "precipitation": {
            "value": current.get("precipitation"),
            "unit": "mm",
        },
        "precipitation_probability": {
            "value": current.get("precipitation_probability"),
            "unit": "percent",
            "period": current.get("precipitation_probability_period"),
            "missing_reason": current.get("precipitation_probability_missing_reason"),
        },
        "weather_code": current.get("weather_code"),
        "data_type": current.get("data_type"),
    }


def normalize_weather(raw_results):
    """將三個來源轉換為統一格式：current / daily / metadata。"""
    normalized = {}
    for result in raw_results:
        src = result.get("source", "unknown")
        if result.get("error"):
            normalized[src] = {
                "error": result["error"],
                "current": None,
                "daily": [],
                "metadata": {
                    "observed_at": None,
                    "forecast_valid_at": None,
                    "provider_updated_at": None,
                },
            }
            continue
        normalized[src] = {
            "current": normalize_current(result.get("current", {})),
            "daily": [normalize_day(d) for d in result.get("daily", [])],
            "metadata": result.get("metadata", {
                "observed_at": result.get("observed_at"),
                "forecast_valid_at": result.get("forecast_valid_at"),
                "provider_updated_at": result.get("provider_updated_at"),
            }),
            "_hourly_times": result.get("hourly_times", []),
            "_hourly_temps": result.get("hourly_temps", []),
            "_hourly_precip_probs": result.get("hourly_precip_probs", []),
            "_hourly_resolutions": result.get("hourly_resolutions", []),
            "_hourly_source_tz": result.get("_hourly_source_tz", "utc"),
        }
    return normalized


def validate_weather_result(result):
    """檢查單一來源的資料品質，回傳 (critical_issues, warnings)。

    檢查項目：
    - 數值型別與合理範圍
    - 欄位完整性
    - 資料新鮮度
    - hourly 陣列長度一致性
    """
    critical = []
    warnings = []

    if result.get("error"):
        critical.append(result["error"])
        return critical, warnings

    cur = result.get("current") or {}

    # Temperature type and range check
    temp_obj = cur.get("temperature")
    temp = temp_obj.get("value") if isinstance(temp_obj, dict) else temp_obj
    if temp is None:
        critical.append("Missing current temperature")
    elif isinstance(temp, bool):
        critical.append("Invalid current temperature type (boolean)")
    elif not isinstance(temp, (int, float)):
        critical.append("Invalid current temperature type")
    elif not -50 <= temp <= 60:
        critical.append("Invalid current temperature value")
    elif temp != temp:  # NaN check
        critical.append("Invalid current temperature value (NaN)")
    elif temp == float('inf') or temp == float('-inf'):
        critical.append("Invalid current temperature value (Infinity)")

    # Precipitation probability type and range check
    pop_obj = cur.get("precipitation_probability")
    pop = pop_obj.get("value") if isinstance(pop_obj, dict) else pop_obj
    pop_missing_reason = pop_obj.get("missing_reason") if isinstance(pop_obj, dict) else cur.get("precipitation_probability_missing_reason")
    if pop is None:
        # 只有當非 API 欄位缺失時才視為警告；API 欄位本身不提供屬於資料語義差異，不降低品質
        if pop_missing_reason != "api_field_not_available":
            warnings.append("Missing current precipitation probability")
    elif isinstance(pop, bool):
        warnings.append("Invalid current precipitation probability type (boolean)")
    elif not isinstance(pop, (int, float)):
        warnings.append("Invalid current precipitation probability type")
    elif not 0 <= pop <= 100:
        warnings.append("Invalid current precipitation probability value")
    elif pop != pop:  # NaN check
        warnings.append("Invalid current precipitation probability value (NaN)")
    elif pop == float('inf') or pop == float('-inf'):
        warnings.append("Invalid current precipitation probability value (Infinity)")

    # Precipitation amount range check
    precip_obj = cur.get("precipitation")
    precip = precip_obj.get("value") if isinstance(precip_obj, dict) else precip_obj
    if precip is not None:
        if isinstance(precip, bool):
            warnings.append("Invalid current precipitation type (boolean)")
        elif not isinstance(precip, (int, float)):
            warnings.append("Invalid current precipitation type")
        elif precip < 0:
            warnings.append("Invalid current precipitation value")
        elif precip > MAX_PRECIP_MM:
            warnings.append(
                f"Current precipitation exceeds reasonable range ({precip} mm)"
            )
        elif precip != precip:  # NaN check
            warnings.append("Invalid current precipitation value (NaN)")
        elif precip == float('inf') or precip == float('-inf'):
            warnings.append("Invalid current precipitation value (Infinity)")

    # Data freshness check - use provider_updated_at for data freshness,
    # not forecast_valid_at (which is a future time by design)
    md = result.get("metadata", {})
    observed_at = md.get("observed_at")
    forecast_valid_at = md.get("forecast_valid_at")
    provider_updated_at = md.get("provider_updated_at")

    if observed_at:
        obs_dt = parse_provider_time(observed_at, source_tz=timezone.utc)
        if obs_dt:
            age_seconds = (datetime.now(timezone.utc) - obs_dt).total_seconds()
            age_minutes = abs(age_seconds) / 60
            if age_seconds < 0:
                warnings.append(
                    f"Observed data is future timestamp ({round(age_minutes, 1)} minutes ahead)"
                )
            elif age_seconds > MAX_AGE_MINUTES * 60:
                warnings.append(
                    f"Observed data is stale ({round(age_minutes, 1)} minutes old)"
                )

    # Use provider_updated_at for data freshness, not forecast_valid_at
    if provider_updated_at:
        pu_dt = parse_provider_time(provider_updated_at, source_tz=timezone.utc)
        if pu_dt:
            age_seconds = (datetime.now(timezone.utc) - pu_dt).total_seconds()
            age_minutes = abs(age_seconds) / 60
            if age_seconds < 0:
                warnings.append(
                    f"Provider data is future timestamp ({round(age_minutes, 1)} minutes ahead)"
                )
            elif age_seconds > MAX_AGE_MINUTES * 60:
                warnings.append(
                    f"Provider data is stale ({round(age_minutes, 1)} minutes old)"
                )

    # forecast_valid_at 驗證：格式與缺失，未來時間視為正常（預報本質，不判過期）
    if forecast_valid_at:
        fv_dt = parse_provider_time(forecast_valid_at, source_tz=timezone.utc)
        if fv_dt is None:
            warnings.append("Invalid forecast_valid_at time format")
    else:
        warnings.append("Missing forecast_valid_at")

    # Daily forecast checks
    daily = result.get("daily")
    if not isinstance(daily, list) or not daily:
        critical.append("Missing or empty daily forecast")
    else:
        if len(daily) < 3:
            warnings.append("Less than 3 days forecast")

        for day in daily:
            temp_max = day.get("temp_max")
            if temp_max is None:
                critical.append(f"{day.get('date')}: missing temp_max")
            elif isinstance(temp_max, bool):
                critical.append(f"{day.get('date')}: invalid temp_max type (boolean)")
            elif not isinstance(temp_max, (int, float)):
                critical.append(f"{day.get('date')}: invalid temp_max type")
            elif temp_max != temp_max:
                critical.append(f"{day.get('date')}: invalid temp_max value (NaN)")
            elif temp_max == float('inf') or temp_max == float('-inf'):
                critical.append(f"{day.get('date')}: invalid temp_max value (Infinity)")
            elif not -50 <= temp_max <= 60:
                critical.append(f"{day.get('date')}: invalid temp_max value")

            temp_min = day.get("temp_min")
            if temp_min is None:
                critical.append(f"{day.get('date')}: missing temp_min")
            elif isinstance(temp_min, bool):
                critical.append(f"{day.get('date')}: invalid temp_min type (boolean)")
            elif not isinstance(temp_min, (int, float)):
                critical.append(f"{day.get('date')}: invalid temp_min type")
            elif temp_min != temp_min:
                critical.append(f"{day.get('date')}: invalid temp_min value (NaN)")
            elif temp_min == float('inf') or temp_min == float('-inf'):
                critical.append(f"{day.get('date')}: invalid temp_min value (Infinity)")
            elif not -50 <= temp_min <= 60:
                critical.append(f"{day.get('date')}: invalid temp_min value")

            if (
                isinstance(temp_max, (int, float))
                and isinstance(temp_min, (int, float))
                and temp_max < temp_min
            ):
                critical.append(
                    f"{day.get('date')}: invalid temperature range"
                )

            pop_day = day.get("precip_prob_max")
            if pop_day is not None:
                if isinstance(pop_day, bool):
                    critical.append(f"{day.get('date')}: invalid precipitation probability type (boolean)")
                elif not 0 <= pop_day <= 100:
                    critical.append(
                        f"{day.get('date')}: invalid precipitation probability"
                    )
                elif pop_day != pop_day:
                    critical.append(f"{day.get('date')}: invalid precipitation probability value (NaN)")
                elif pop_day == float('inf') or pop_day == float('-inf'):
                    critical.append(f"{day.get('date')}: invalid precipitation probability value (Infinity)")

            rain = day.get("precip_sum_mm")
            if rain is not None:
                if isinstance(rain, bool):
                    critical.append(f"{day.get('date')}: invalid precipitation amount type (boolean)")
                elif not isinstance(rain, (int, float)):
                    critical.append(
                        f"{day.get('date')}: invalid precipitation amount type"
                    )
                elif rain < 0:
                    critical.append(
                        f"{day.get('date')}: invalid precipitation amount"
                    )
                elif rain > MAX_PRECIP_MM:
                    warnings.append(
                        f"{day.get('date')}: precipitation amount exceeds reasonable range ({rain} mm)"
                    )
                elif rain != rain:
                    critical.append(f"{day.get('date')}: invalid precipitation amount value (NaN)")
                elif rain == float('inf') or rain == float('-inf'):
                    critical.append(f"{day.get('date')}: invalid precipitation amount value (Infinity)")

            if day.get("precip_sum_complete") is False:
                warnings.append(
                    f"{day.get('date')}: daily precipitation sum may be incomplete"
                )

    # Hourly array length consistency check
    hourly_times = result.get("_hourly_times", [])
    hourly_temps = result.get("_hourly_temps", [])
    if len(hourly_times) != len(hourly_temps):
        warnings.append(
            f"Hourly array length mismatch: times={len(hourly_times)}, temps={len(hourly_temps)}"
        )

    return critical, warnings


def assess_source_status(critical, warnings):
    """將單一來源品質分級為 valid / partial / invalid。"""
    if critical:
        return "invalid"
    if warnings:
        return "partial"
    return "valid"


def temporal_align_temperatures(normalized, target_dt, max_diff_minutes=SYNC_OK_MINUTES):
    """在統一的 target_time 取得三個來源逐時預報溫度。

    各來源使用各自的 hourly_times / hourly_temps 找最接近 target_dt 的溫度。
    若時間差超過限制，標記為 unavailable。

    MET Norway 的 hourly_resolutions 用於區分真正的逐時預報與粗解析度（6 小時）
    預報，避免將粗解析度資料誤認為逐時。

    回傳每個來源的 matched_time 與 time_diff_minutes，讓 Agent 知道每筆資料
    距離目標時間多久。
    """
    aligned = {}
    for source, data in normalized.items():
        hourly_times = data.get("_hourly_times", [])
        hourly_temps = data.get("_hourly_temps", [])
        hourly_resolutions = data.get("_hourly_resolutions", [])
        hourly_source_tz_str = data.get("_hourly_source_tz", "utc")

        # 將字串時區轉換為 tzinfo 物件
        if hourly_source_tz_str == "taipei":
            source_tz = TAIPEI_TZ
        else:
            source_tz = timezone.utc

        # 驗證陣列長度一致
        if len(hourly_times) != len(hourly_temps):
            print(f"WARNING [{source}] hourly_times={len(hourly_times)} != hourly_temps={len(hourly_temps)}", file=sys.stderr)
        if len(hourly_times) != len(hourly_resolutions):
            print(f"WARNING [{source}] hourly_times={len(hourly_times)} != hourly_resolutions={len(hourly_resolutions)}", file=sys.stderr)

        # 只對 resolution 為 "hourly" 的 entries 做對齊，粗解析度資料不參與
        filtered_times = []
        filtered_temps = []
        for i, t in enumerate(hourly_times):
            res = hourly_resolutions[i] if i < len(hourly_resolutions) else "hourly"
            if res == "hourly":
                filtered_times.append(t)
                filtered_temps.append(hourly_temps[i])

        temp, matched_time, diff_minutes = find_closest_hourly_temp_with_meta(
            filtered_times,
            filtered_temps,
            target_dt,
            max_diff_minutes,
            source_tz=source_tz,
        )
        aligned[source] = {
            "temperature": temp,
            "available": temp is not None,
            "matched_time": matched_time,
            "time_diff_minutes": diff_minutes,
        }
    return aligned


def find_closest_hourly_temp_with_meta(times, temps, target_dt, max_diff_minutes=SYNC_OK_MINUTES, source_tz=timezone.utc):
    """在 hourly time 陣列中找到最接近 target_dt 的溫度，並回傳匹配時間與差距。

    若時間差超過 max_diff_minutes，溫度回傳 None。
    所有時間統一用 UTC 比較。
    """
    if not times or not temps or target_dt is None:
        return None, None, None

    best_idx = None
    best_diff = None

    for i, t in enumerate(times):
        dt = parse_provider_time(t, source_tz=source_tz)
        if dt is None:
            continue
        diff = abs((dt - target_dt).total_seconds()) / 60
        if best_diff is None or diff < best_diff:
            best_diff = diff
            best_idx = i

    if best_idx is None:
        return None, None, None

    if best_diff > max_diff_minutes:
        return None, None, best_diff

    matched_dt = parse_provider_time(times[best_idx], source_tz=source_tz)
    matched_iso = to_taipei_iso(matched_dt) if matched_dt else times[best_idx]
    return temps[best_idx] if best_idx < len(temps) else None, matched_iso, best_diff


def temperature_consensus(normalized, aligned, target_dt, source_statuses=None, max_age_minutes=MAX_AGE_MINUTES):
    """計算溫度共識：區分即時觀測與逐時預報。

    即時溫度（current.temperature）用於當下狀態比較。
    對齊溫度（aligned）用於預報一致性比較。

    只有品質為 valid/partial 的來源才會納入共識計算。
    """
    if source_statuses is None:
        source_statuses = {}

    current_temps = {}
    forecast_temps = {}
    for source, data in normalized.items():
        # 僅納入品質可用的來源
        status = source_statuses.get(source, "invalid")
        if status == "invalid":
            continue
        cur = data.get("current") or {}
        temp_obj = cur.get("temperature")
        if temp_obj is None:
            continue
        # temperature 現在是 {value, unit, data_type} 結構
        t = temp_obj.get("value") if isinstance(temp_obj, dict) else temp_obj
        data_type = temp_obj.get("data_type", "unknown") if isinstance(temp_obj, dict) else cur.get("data_type", "unknown")
        if t is None:
            continue
        # 即時觀測資料納入 current_temps
        if data_type == "observation":
            current_temps[source] = t
        # model_current 不參與即時溫度共識，改用 aligned forecast
        elif data_type == "forecast":
            # 預報類型不參與即時溫度共識
            pass
        else:
            # 未知類型，保守地不納入即時共識
            pass

    # 使用 aligned_temperatures 作為預報溫度共識（不是 model_current）
    for source, v in aligned.items():
        if not v["available"]:
            continue
        if source_statuses.get(source, "invalid") == "invalid":
            continue
        forecast_temps[source] = v["temperature"]

    # 計算即時溫度中位數與溫差
    current_valid_temps = list(current_temps.values())
    forecast_valid_temps = list(forecast_temps.values())

    current_median = None
    current_spread = None
    current_temp_consistency = "unknown"
    if current_valid_temps:
        sorted_temps = sorted(current_valid_temps)
        n = len(sorted_temps)
        if n % 2 == 1:
            current_median = sorted_temps[n // 2]
        else:
            current_median = (sorted_temps[n // 2 - 1] + sorted_temps[n // 2]) / 2
        current_spread = round(max(current_valid_temps) - min(current_valid_temps), 2)
        if current_spread <= TEMP_SPREAD_GOOD:
            current_temp_consistency = "good"
        elif current_spread <= TEMP_SPREAD_FAIR:
            current_temp_consistency = "fair"
        else:
            current_temp_consistency = "poor"

    forecast_median = None
    forecast_spread = None
    forecast_temp_consistency = "unknown"
    if forecast_valid_temps:
        sorted_forecast = sorted(forecast_valid_temps)
        n = len(sorted_forecast)
        if n % 2 == 1:
            forecast_median = sorted_forecast[n // 2]
        else:
            forecast_median = (sorted_forecast[n // 2 - 1] + sorted_forecast[n // 2]) / 2
        forecast_spread = round(max(forecast_valid_temps) - min(forecast_valid_temps), 2)
        if forecast_spread <= TEMP_SPREAD_GOOD:
            forecast_temp_consistency = "good"
        elif forecast_spread <= TEMP_SPREAD_FAIR:
            forecast_temp_consistency = "fair"
        else:
            forecast_temp_consistency = "poor"

    # 計算對齊溫度中位數與溫差
    # 僅納入同時通過品質檢查與時間對齊的來源，確保 spread 與 reliable 使用同一批來源
    aligned_valid_entries = []
    for source, v in aligned.items():
        if not v["available"]:
            continue
        if source_statuses.get(source, "invalid") == "invalid":
            continue
        if v.get("time_diff_minutes") is not None and v["time_diff_minutes"] > SYNC_OK_MINUTES:
            continue
        aligned_valid_entries.append(v)

    aligned_temps = [v["temperature"] for v in aligned_valid_entries]
    aligned_median = None
    aligned_spread = None
    if aligned_temps:
        sorted_aligned = sorted(aligned_temps)
        n = len(sorted_aligned)
        if n % 2 == 1:
            aligned_median = sorted_aligned[n // 2]
        else:
            aligned_median = (sorted_aligned[n // 2 - 1] + sorted_aligned[n // 2]) / 2
        aligned_spread = round(max(aligned_temps) - min(aligned_temps), 2)

    # aligned_reliable 使用與 spread 相同的來源集合
    aligned_reliable = (
        len(aligned_valid_entries) >= 2
        and aligned_spread is not None
        and aligned_spread <= TEMP_SPREAD_FAIR
    )

    return {
        "current_temperatures": current_temps,
        "forecast_temperatures": forecast_temps,
        "current_median": round(current_median, 2) if current_median is not None else None,
        "current_spread": current_spread,
        "current_temp_consistency": current_temp_consistency,
        "forecast_median": round(forecast_median, 2) if forecast_median is not None else None,
        "forecast_spread": forecast_spread,
        "forecast_temp_consistency": forecast_temp_consistency,
        "aligned_temperatures": {k: v for k, v in aligned.items()},
        "aligned_median": round(aligned_median, 2) if aligned_median is not None else None,
        "aligned_spread": aligned_spread,
        "aligned_valid_sources": len(aligned_temps),
        "aligned_reliable": aligned_reliable,
    }


def rain_probability_consensus(normalized, source_statuses=None):
    """計算降雨機率共識，分開當前逐時與每日兩個尺度。

    不混用不同時間尺度的降雨機率。
    僅納入品質為 valid/partial 的來源。
    """
    if source_statuses is None:
        source_statuses = {}

    current_rain_probs = {}
    daily_rain_probs = {}

    for source, data in normalized.items():
        # 僅納入品質可用的來源
        status = source_statuses.get(source, "invalid")
        if status == "invalid":
            continue

        cur = data.get("current") or {}
        cp_obj = cur.get("precipitation_probability")
        cp = cp_obj.get("value") if isinstance(cp_obj, dict) else cp_obj
        cp_period = cp_obj.get("period") if isinstance(cp_obj, dict) else cur.get("precipitation_probability_period")
        cp_valid_at = cp_obj.get("valid_at") if isinstance(cp_obj, dict) else None
        # 回退到 metadata 的 forecast_valid_at 作為降雨機率有效時間
        if cp_valid_at is None:
            cp_valid_at = data.get("metadata", {}).get("forecast_valid_at")

        # 如果 period 為 None，嘗試從數據類型推斷：model_current/observation 皆為當前小時機率
        if cp_period is None:
            data_type = cur.get("data_type", "")
            if data_type in ("model_current", "observation"):
                cp_period = "current_hour"

        # 數值與範圍驗證
        if cp is not None:
            if not isinstance(cp, (int, float)):
                cp = None
                cp_period = None
            elif not 0 <= cp <= 100:
                cp = None
                cp_period = None

        # 記錄降雨機率的有效時間範圍，供比較時判斷相容性
        valid_from = cp_valid_at
        valid_to = None
        if cp_valid_at:
            try:
                cp_dt = parse_provider_time(cp_valid_at, source_tz=timezone.utc)
                if cp_dt:
                    valid_to = (cp_dt + timedelta(hours=1)).isoformat()
            except Exception:
                pass

        current_rain_probs[source] = {
            "probability": cp,
            "period": cp_period,
            "valid_from": valid_from,
            "valid_to": valid_to,
            "comparable": cp is not None and cp_period is not None,
        }

        daily = data.get("daily", [])
        if daily:
            dp = daily[0].get("precip_prob_max")
            if dp is not None:
                if not isinstance(dp, (int, float)):
                    dp = None
                elif not 0 <= dp <= 100:
                    dp = None
            daily_rain_probs[source] = {
                "probability": dp,
                "period": "daily_max",
                "valid_at": daily[0].get("date"),
            }
        else:
            daily_rain_probs[source] = None

    # 當前逐時降雨機率共識 - 僅比較時間區間相容的來源
    current_available_raw = {
        k: v for k, v in current_rain_probs.items()
        if v["probability"] is not None
    }

    # 檢查時間區間是否相容：兩個來源的有效時間範圍必須重疊
    def _intervals_overlap(v1, v2, min_overlap_minutes=30):
        if not v1.get("valid_from") or not v2.get("valid_from"):
            return False
        try:
            s1 = parse_provider_time(v1["valid_from"], source_tz=timezone.utc)
            e1 = parse_provider_time(v1["valid_to"], source_tz=timezone.utc) if v1.get("valid_to") else None
            s2 = parse_provider_time(v2["valid_from"], source_tz=timezone.utc)
            e2 = parse_provider_time(v2["valid_to"], source_tz=timezone.utc) if v2.get("valid_to") else None
            if not s1 or not s2:
                return False
            if e1 is None:
                e1 = s1 + timedelta(hours=1)
            if e2 is None:
                e2 = s2 + timedelta(hours=1)
            overlap_start = max(s1, s2)
            overlap_end = min(e1, e2)
            overlap_minutes = (overlap_end - overlap_start).total_seconds() / 60
            return overlap_minutes >= min_overlap_minutes
        except Exception:
            return False

    def _common_overlap(items):
        """檢查一組來源的降雨機率有效區間是否有共同重疊。

        回傳共同重疊區間 (start, end)，若無共同重疊則回傳 None。
        """
        starts = []
        ends = []
        for _, v in items:
            s = parse_provider_time(v.get("valid_from"), source_tz=timezone.utc) if v.get("valid_from") else None
            e = parse_provider_time(v.get("valid_to"), source_tz=timezone.utc) if v.get("valid_to") else None
            if s is None:
                return None
            if e is None:
                e = s + timedelta(hours=1)
            starts.append(s)
            ends.append(e)
        if not starts:
            return None
        latest_start = max(starts)
        earliest_end = min(ends)
        if latest_start < earliest_end:
            return (latest_start, earliest_end)
        return None

    # 找出最大相容群組：所有選入來源的區間必須有共同重疊
    current_available = {}
    if current_available_raw:
        items = list(current_available_raw.items())
        chosen = None
        # 從最大群組往下找，優先選取全部來源皆相容的組合
        for size in range(len(items), 0, -1):
            for combo in itertools.combinations(items, size):
                if _common_overlap(list(combo)) is not None:
                    chosen = dict(combo)
                    break
            if chosen is not None:
                break
        if chosen is not None:
            current_available = chosen

    current_values = [v["probability"] for v in current_available.values()]
    current_spread = None
    current_consistency = "unknown"
    current_comparable = False
    if current_values:
        current_spread = round(max(current_values) - min(current_values), 1)
        if len(current_values) >= 2:
            current_comparable = True
            if current_spread <= RAIN_SPREAD_GOOD:
                current_consistency = "good"
            elif current_spread <= RAIN_SPREAD_FAIR:
                current_consistency = "fair"
            else:
                current_consistency = "poor"
        elif len(current_values) == 1:
            current_consistency = "partial"

    # 每日降雨機率共識
    daily_available = {
        k: v for k, v in daily_rain_probs.items()
        if v is not None and v.get("probability") is not None
    }
    daily_values = [v["probability"] for v in daily_available.values()]
    daily_spread = None
    daily_consistency = "unknown"
    if daily_values:
        daily_spread = round(max(daily_values) - min(daily_values), 1)
        if len(daily_values) >= 2:
            if daily_spread <= RAIN_SPREAD_GOOD:
                daily_consistency = "good"
            elif daily_spread <= RAIN_SPREAD_FAIR:
                daily_consistency = "fair"
            else:
                daily_consistency = "poor"
        elif len(daily_values) == 1:
            daily_consistency = "partial"

    return {
        "current": {
            "rain_probability": current_rain_probs,
            "rain_available_sources": len(current_available),
            "rain_spread": current_spread,
            "rain_consistency": current_consistency,
            "rain_comparable": current_comparable,
        },
        "daily": {
            "rain_probability": daily_rain_probs,
            "rain_available_sources": len(daily_available),
            "rain_spread": daily_spread,
            "rain_consistency": daily_consistency,
        },
    }


def temporal_quality_assessment(normalized):
    """評估時間品質：區分 timestamp_alignment 與 observation_alignment。

    加入資料新鮮度檢查 (MAX_AGE_MINUTES)。
    """
    observed_times = {}
    forecast_times = {}

    for source, data in normalized.items():
        md = data.get("metadata", {})
        observed_times[source] = md.get("observed_at")
        forecast_times[source] = md.get("forecast_valid_at")

    def _max_diff_minutes(time_map):
        parsed = {}
        for source, ft in time_map.items():
            dt = parse_provider_time(ft, source_tz=timezone.utc)
            if dt:
                parsed[source] = dt
        if len(parsed) >= 2:
            vals = list(parsed.values())
            return round((max(vals) - min(vals)).total_seconds() / 60, 1)
        return None

    observed_diff = _max_diff_minutes(observed_times)
    forecast_diff = _max_diff_minutes(forecast_times)

    def _sync_status(diff):
        if diff is None:
            return "unknown"
        if diff <= SYNC_OK_MINUTES:
            return "synchronized"
        if diff <= SYNC_WARN_MINUTES:
            return "partial"
        return "unsynchronized"

    # 資料新鮮度檢查：使用 provider_updated_at（資料來源更新時間）而非 forecast_valid_at
    # forecast_valid_at 是預報生效時間（本質上可為未來），不適合做新鮮度判斷。
    now_utc = datetime.now(timezone.utc)
    freshness_issues = []
    for source, data in normalized.items():
        md = data.get("metadata", {})
        provider_updated_at = md.get("provider_updated_at")
        observed_at = md.get("observed_at")

        # provider_updated_at：資料來源更新/取得時間
        if provider_updated_at:
            pu_dt = parse_provider_time(provider_updated_at, source_tz=timezone.utc)
            if pu_dt:
                age_seconds = (now_utc - pu_dt).total_seconds()
                if age_seconds > MAX_AGE_MINUTES * 60:
                    freshness_issues.append({
                        "source": source,
                        "field": "provider_updated_at",
                        "age_minutes": round(age_seconds / 60, 1),
                        "type": "stale",
                    })
                elif age_seconds < 0:
                    freshness_issues.append({
                        "source": source,
                        "field": "provider_updated_at",
                        "age_minutes": round(abs(age_seconds) / 60, 1),
                        "type": "future",
                    })

        # observed_at：實際觀測時間，檢查是否過期或為未來時間
        if observed_at:
            obs_dt = parse_provider_time(observed_at, source_tz=timezone.utc)
            if obs_dt:
                age_seconds = (now_utc - obs_dt).total_seconds()
                if age_seconds > MAX_AGE_MINUTES * 60:
                    freshness_issues.append({
                        "source": source,
                        "field": "observed_at",
                        "age_minutes": round(age_seconds / 60, 1),
                        "type": "stale",
                    })
                elif age_seconds < 0:
                    freshness_issues.append({
                        "source": source,
                        "field": "observed_at",
                        "age_minutes": round(abs(age_seconds) / 60, 1),
                        "type": "future",
                    })

    return {
        "observed_times": observed_times,
        "forecast_times": forecast_times,
        "observed_diff_minutes": observed_diff,
        "forecast_diff_minutes": forecast_diff,
        "observed_sync_status": _sync_status(observed_diff),
        "forecast_sync_status": _sync_status(forecast_diff),
        "freshness_issues": freshness_issues,
    }


def build_quality_report(normalized, temporal_quality, consensus, rain_consensus):
    """多層品質報告：Source Quality / Forecast Temporal Quality / Cross-source Consistency。

    Observation Temporal Quality 不再納入整體品質評級，
    因為氣象來源不一定都有實際觀測資料。
    """
    source_statuses = {}
    all_critical = []
    all_warnings = []

    for source, data in normalized.items():
        critical, warnings = validate_weather_result(data)
        all_critical.extend([f"[{source}] {c}" for c in critical])
        all_warnings.extend([f"[{source}] {w}" for w in warnings])
        status = assess_source_status(critical, warnings)
        source_statuses[source] = status

    source_valid_count = sum(1 for s in source_statuses.values() if s == "valid")
    source_partial_count = sum(1 for s in source_statuses.values() if s == "partial")
    source_invalid_count = sum(1 for s in source_statuses.values() if s == "invalid")

    # 第一層：Source Quality
    if source_invalid_count > 0:
        source_quality = "error"
    elif source_partial_count > 0:
        source_quality = "warning"
    else:
        source_quality = "ok"

    # 第二層：Forecast Temporal Quality（獨立於 Observation）
    fcst_sync = temporal_quality.get("forecast_sync_status", "unknown")
    freshness_issues = temporal_quality.get("freshness_issues", [])
    if fcst_sync == "synchronized" and not freshness_issues:
        forecast_temporal_quality = "ok"
    elif fcst_sync in ("synchronized", "partial"):
        forecast_temporal_quality = "warning"
    else:
        forecast_temporal_quality = "error"

    # Observation Temporal Quality（僅供參考，不影響整體評級）
    obs_sync = temporal_quality.get("observed_sync_status", "unknown")
    if obs_sync == "synchronized":
        observation_temporal_quality = "ok"
    elif obs_sync == "partial":
        observation_temporal_quality = "warning"
    elif obs_sync == "unknown":
        observation_temporal_quality = "insufficient_data"
    else:
        observation_temporal_quality = "error"

    # 第三層：Cross-source Consistency
    # 分開評估即時溫度一致性與預報溫度一致性
    current_temp_consensus = consensus.get("current_temp_consistency", "unknown")
    forecast_temp_consensus = consensus.get("forecast_temp_consistency", "unknown")
    rain_consistency = rain_consensus.get("current", {}).get("rain_consistency", "unknown")

    # 即時溫度與預報溫度分開評估，避免單一維度主導整體品質
    temp_consistencies = [c for c in (current_temp_consensus, forecast_temp_consensus) if c != "unknown"]
    temp_consistency_overall = "unknown"
    if temp_consistencies:
        if all(c == "good" for c in temp_consistencies):
            temp_consistency_overall = "good"
        elif any(c == "poor" for c in temp_consistencies):
            temp_consistency_overall = "poor"
        else:
            temp_consistency_overall = "fair"

    if temp_consistency_overall == "unknown" and rain_consistency == "unknown":
        cross_source_quality = "insufficient_data"
    elif temp_consistency_overall == "good" and rain_consistency in ("good", "partial"):
        cross_source_quality = "ok"
    elif temp_consistency_overall in ("good", "fair") and rain_consistency in ("good", "fair", "partial", "unknown"):
        cross_source_quality = "warning"
    else:
        cross_source_quality = "error"

    # 第四層：各資料類型品質（避免降雨不完整連帶降低溫度品質）
    temperature_quality = "ok"
    precipitation_quality = "ok"
    if current_temp_consensus == "poor" or forecast_temp_consensus == "poor":
        temperature_quality = "warning"
    if rain_consistency == "poor":
        precipitation_quality = "warning"
    if rain_consistency == "unknown":
        precipitation_quality = "insufficient_data"

    # Overall：只考慮 Source / Forecast Temporal / Cross-source，不包含 Observation
    layer_statuses = [source_quality, forecast_temporal_quality, cross_source_quality]
    if "error" in layer_statuses:
        overall_status = "error"
    elif "warning" in layer_statuses:
        overall_status = "warning"
    elif "insufficient_data" in layer_statuses:
        overall_status = "insufficient_data"
    else:
        overall_status = "ok"

    return {
        "source_quality": source_quality,
        "temperature_quality": temperature_quality,
        "precipitation_quality": precipitation_quality,
        "forecast_temporal_quality": forecast_temporal_quality,
        "observation_temporal_quality": observation_temporal_quality,
        "cross_source_quality": cross_source_quality,
        "overall_status": overall_status,
        "source_statuses": source_statuses,
        "source_quality_detail": {
            "valid": source_valid_count,
            "partial": source_partial_count,
            "invalid": source_invalid_count,
        },
        "source_coverage": {
            "availability": round(
                sum(1 for s in source_statuses.values() if s != "invalid")
                / max(len(source_statuses), 1),
                2,
            ),
            "validity": round(
                source_valid_count / max(len(source_statuses), 1),
                2,
            ),
        },
        "total_sources": len(normalized),
        "critical_issues": all_critical,
        "warnings": all_warnings,
        "temporal_detail": temporal_quality,
    }


def assess_confidence(comparison, quality, consensus, rain_consensus):
    """Weather Confidence Score：分項評估可信度。

    充分考慮來源品質、時間品質、溫度一致性、降雨一致性、有效來源數量。
    即時溫度可信度與預報溫度可信度分開評估。
    Observation Temporal Quality 不會拖低整體可信度，
    因為氣象來源不一定都有實際觀測資料。
    """
    # 使用 Forecast Temporal Quality，不讓 Observation 問題拖低可信度
    temporal = quality.get("forecast_temporal_quality", "error")
    cross_source = quality.get("cross_source_quality", "error")
    source = quality.get("source_quality", "error")

    temp_consistency = consensus.get("current_temp_consistency", "unknown")
    forecast_temp_consistency = consensus.get("forecast_temp_consistency", "unknown")
    rain_consistency = rain_consensus.get("current", {}).get("rain_consistency", "unknown")
    aligned_reliable = consensus.get("aligned_reliable", False)
    aligned_valid = consensus.get("aligned_valid_sources", 0)
    current_valid = len(consensus.get("current_temperatures", {}))
    # 預報溫度來源數：使用通過時間對齊與品質檢查的來源（與 aligned_reliable 一致）
    forecast_valid = aligned_valid

    # 即時溫度可信度：僅使用 current_valid_sources
    if temp_consistency == "good" and current_valid >= 2:
        current_temp_confidence = "high"
    elif temp_consistency in ("good", "fair") and current_valid >= 1:
        current_temp_confidence = "medium"
    else:
        current_temp_confidence = "low"

    # 預報溫度可信度：需 aligned_reliable 為 True 且 sources >= 2
    if forecast_temp_consistency == "good" and forecast_valid >= 2:
        forecast_temp_confidence = "high"
    elif forecast_temp_consistency in ("good", "fair") and forecast_valid >= 1:
        forecast_temp_confidence = "medium"
    elif aligned_reliable and aligned_valid >= 2:
        forecast_temp_confidence = "medium"
    else:
        forecast_temp_confidence = "low"

    # 降雨可信度（使用當前逐時降雨機率，需時間區間相容）
    rain_available = rain_consensus.get("current", {}).get("rain_available_sources", 0)
    rain_comparable = rain_consensus.get("current", {}).get("rain_comparable", False)
    if rain_consistency == "good" and rain_available >= 3 and rain_comparable:
        precip_confidence = "high"
    elif rain_consistency == "good" and rain_available >= 2 and rain_comparable:
        precip_confidence = "medium"
    elif rain_consistency == "fair" and rain_available >= 2 and rain_comparable:
        precip_confidence = "medium"
    elif rain_consistency == "partial":
        precip_confidence = "low"
    else:
        precip_confidence = "unknown"

    # Overall confidence：必須同時考慮 cross_source_quality
    if (
        source == "ok"
        and temporal == "ok"
        and cross_source == "ok"
        and current_temp_confidence == "high"
    ):
        overall = "high"
    elif (
        source != "error"
        and temporal in ("ok", "warning")
        and cross_source in ("ok", "warning", "insufficient_data")
        and current_temp_confidence in ("high", "medium")
    ):
        overall = "medium"
    else:
        overall = "low"

    return {
        "overall": overall,
        "current_temperature": current_temp_confidence,
        "forecast_temperature": forecast_temp_confidence,
        "precipitation": precip_confidence,
        "source_coverage": quality.get("source_coverage", {}),
        "temporal_alignment": temporal,
        "cross_source_consistency": cross_source,
        "aligned_reliable": aligned_reliable,
    }


def build_final_output(location, normalized, temporal_quality, consensus, rain_consensus, quality, confidence, target_dt=None):
    """統一最終輸出結構 (Layer 5 - Agent-ready Output)。"""
    return {
        "location": location,
        "observations": {
            "temperature_consensus": {
                "current_temperatures": consensus.get("current_temperatures", {}),
                "current_median": consensus.get("current_median"),
                "current_spread": consensus.get("current_spread"),
                "current_temp_consistency": consensus.get("current_temp_consistency"),
                "current_sample_count": len(consensus.get("current_temperatures", {})),
                "forecast_temperatures": consensus.get("forecast_temperatures", {}),
                "forecast_median": consensus.get("forecast_median"),
                "forecast_spread": consensus.get("forecast_spread"),
                "forecast_temp_consistency": consensus.get("forecast_temp_consistency"),
                "forecast_sample_count": len(consensus.get("forecast_temperatures", {})),
                "aligned_temperatures": consensus.get("aligned_temperatures", {}),
                "aligned_median": consensus.get("aligned_median"),
                "aligned_spread": consensus.get("aligned_spread"),
                "aligned_valid_sources": consensus.get("aligned_valid_sources"),
                "aligned_reliable": consensus.get("aligned_reliable"),
                "aligned_sample_count": consensus.get("aligned_valid_sources", 0),
            },
            "precipitation_consensus": {
                "current": rain_consensus.get("current", {}),
                "daily": rain_consensus.get("daily", {}),
            },
            "data_comparability": {
                "temperature": "comparable" if consensus.get("current_spread") is not None else "not_comparable",
                "precipitation": (
                    "comparable" if rain_consensus.get("current", {}).get("rain_comparable")
                    else ("partially_comparable" if rain_consensus.get("current", {}).get("rain_available_sources", 0) >= 1 else "not_comparable")
                ),
            },
            "source_details": {
                src: {
                    "current": data.get("current"),
                    "daily": data.get("daily"),
                    "metadata": data.get("metadata"),
                    "status": quality.get("source_statuses", {}).get(src),
                }
                for src, data in normalized.items()
            },
            "excluded_sources": [
                src for src, status in quality.get("source_statuses", {}).items()
                if status == "invalid"
            ],
        },
        "quality": quality,
        "confidence": confidence,
        "warnings": quality.get("warnings", []),
        "metadata": {
            "retrieved_at": datetime.now(timezone.utc).isoformat(),
            "target_time": (target_dt or datetime.now(timezone.utc)).astimezone(TAIPEI_TZ).isoformat(),
            "sources_requested": 3,
            "sources_succeeded": sum(
                1 for d in normalized.values() if not d.get("error")
            ),
        },
    }


if __name__ == "__main__":
    print("=" * 60)
    print("台北天氣多來源查詢測試 (V3)")
    print("=" * 60)

    location = {
        "name": "Taipei",
        "latitude": TAIPEI_LAT,
        "longitude": TAIPEI_LON,
        "timezone": "Asia/Taipei",
    }

    raw_results = []
    SOURCE_NAMES = {
        fetch_openmeteo: "open-meteo",
        fetch_metnorway: "met-norway",
        fetch_weatherapi: "weatherapi",
    }
    for fetch_fn in [fetch_openmeteo, fetch_metnorway, fetch_weatherapi]:
        source_id = SOURCE_NAMES[fetch_fn]
        print(f"\n--- {source_id.upper()} ---")
        try:
            result = fetch_fn()
            raw_results.append(result)
            print(json.dumps(result, ensure_ascii=False, indent=2))
            critical, warnings = validate_weather_result(result)
            if critical:
                print("嚴重問題:")
                for issue in critical:
                    print(f"  - {issue}")
            if warnings:
                print("警告:")
                for issue in warnings:
                    print(f"  - {issue}")
            if not critical and not warnings:
                print("資料品質檢查通過")
        except Exception as e:
            print(f"錯誤: {type(e).__name__}: {e}")
            raw_results.append({
                "source": source_id,
                "error": f"{type(e).__name__}: {e}",
            })

    # 第二層：Normalization
    normalized = normalize_weather(raw_results)

    # 第三層：Temporal Intelligence
    target_dt = datetime.now(timezone.utc)
    aligned = temporal_align_temperatures(
        normalized,
        target_dt,
        max_diff_minutes=SYNC_OK_MINUTES,
    )
    temporal_quality = temporal_quality_assessment(normalized)

    # 先算出 source_statuses（供共識計算篩選使用）
    _source_statuses = {}
    for source, data in normalized.items():
        critical, warnings = validate_weather_result(data)
        _source_statuses[source] = assess_source_status(critical, warnings)

    # 第四層：Weather Intelligence
    consensus = temperature_consensus(
        normalized,
        aligned,
        target_dt,
        source_statuses=_source_statuses,
    )
    rain_consensus = rain_probability_consensus(normalized, _source_statuses)

    # 品質報告
    quality = build_quality_report(normalized, temporal_quality, consensus, rain_consensus)

    # 可信度評估
    comparison = {
        "temperature": {
            "current_median": consensus.get("current_median"),
            "current_spread": consensus.get("current_spread"),
            "aligned_median": consensus.get("aligned_median"),
            "aligned_spread": consensus.get("aligned_spread"),
            "aligned_reliable": consensus.get("aligned_reliable"),
            "aligned_valid_sources": consensus.get("aligned_valid_sources"),
        }
    }
    confidence = assess_confidence(comparison, quality, consensus, rain_consensus)

    # 第五層：Agent-ready Output
    final = build_final_output(
        location,
        normalized,
        temporal_quality,
        consensus,
        rain_consensus,
        quality,
        confidence,
        target_dt=target_dt,
    )

    print("\n" + "=" * 60)
    print("多來源比較摘要 (V3)")
    print("=" * 60)
    print(json.dumps({
        "target_time": target_dt.astimezone(TAIPEI_TZ).isoformat(),
        "current_temperatures": consensus.get("current_temperatures", {}),
        "current_median": consensus.get("current_median"),
        "current_spread": consensus.get("current_spread"),
        "current_temp_consistency": consensus.get("current_temp_consistency"),
        "forecast_temperatures": consensus.get("forecast_temperatures", {}),
        "forecast_median": consensus.get("forecast_median"),
        "forecast_spread": consensus.get("forecast_spread"),
        "forecast_temp_consistency": consensus.get("forecast_temp_consistency"),
        "aligned_temperatures": consensus.get("aligned_temperatures", {}),
        "aligned_median": consensus.get("aligned_median"),
        "aligned_spread": consensus.get("aligned_spread"),
        "aligned_reliable": consensus.get("aligned_reliable"),
        "rain_probability_current": rain_consensus.get("current", {}),
        "rain_probability_daily": rain_consensus.get("daily", {}),
        "temporal_quality": temporal_quality,
    }, ensure_ascii=False, indent=2))

    print("\n" + "=" * 60)
    print("資料品質報告（三層）")
    print("=" * 60)
    print(json.dumps(quality, ensure_ascii=False, indent=2))

    print("\n" + "=" * 60)
    print("可信度評估")
    print("=" * 60)
    print(json.dumps(confidence, ensure_ascii=False, indent=2))

    print("\n測試結束")
    print("=" * 60)
