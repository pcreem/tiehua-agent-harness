"""Weather data normalizer for unified provider output."""

import copy
from typing import Any, Optional


def normalize_probability(
    value: Any,
    *,
    scale: str = "percent",
) -> Optional[int]:
    """Normalize precipitation probability to 0~100 integer percentage.

    Args:
        value: Raw probability value from provider. Can be:
            - 0~1 fraction (e.g. 0.71) when scale="fraction"
            - 0~100 integer (e.g. 71) when scale="percent"
        scale: "fraction" if input is 0~1, "percent" if input is 0~100.

    Returns:
        Integer 0~100, or None if input is None.
    """
    if value is None:
        return None

    try:
        value = float(value)
    except (TypeError, ValueError):
        return None

    if scale == "fraction":
        # 0~1 fraction -> 0~100 percent
        value *= 100

    # Clamp to 0~100
    return max(0, min(100, round(value)))


def _safe_get(data: dict, key: str, index: int, default: Any = None) -> Any:
    """Safely get array element by index, returning default if out of range."""
    values = data.get(key) or []
    if not isinstance(values, list):
        return default
    return values[index] if index < len(values) else default


def _safe_str(value: Any) -> Optional[str]:
    """Safely convert value to string, returning None if not a string-like value."""
    if value is None:
        return None
    if isinstance(value, str):
        return value
    return str(value)


def normalize_weather_data(raw: dict, source: str) -> dict:
    """Normalize raw provider response into unified WeatherOutput-compatible dict.

    All providers return weather data in different formats. This function
    converts them into a consistent schema before Pydantic validation.

    Args:
        raw: Raw response dict from a weather provider.
        source: Provider identifier ("open-meteo", "weatherapi", "met-norway").

    Returns:
        Normalized dict compatible with WeatherOutput fields.
    """
    if not isinstance(raw, dict):
        raw = {}

    current = raw.get("current", {}) or {}
    if not isinstance(current, dict):
        current = {}
    daily = raw.get("daily", []) or []
    if not isinstance(daily, list):
        daily = []

    language = raw.get("language", "zh-TW")
    if not isinstance(language, str):
        language = "zh-TW"

    # Normalize precipitation probability based on provider unit convention.
    # Providers are expected to have already converted their raw values to
    # 0~100 percent integers in their Client layer. The normalizer only
    # clamps and validates here to avoid double-conversion (e.g. 0.71 -> 71
    # being applied twice).
    precip_prob = None
    if source == "weatherapi":
        # WeatherAPI current does not provide precipitation probability.
        # Daily probability uses daily_chance_of_rain from daily forecast.
        precip_prob = None
    elif source == "met-norway":
        # MET Norway Client already normalized probability_of_precipitation
        # (0~100 percent) via normalize_probability(scale="percent").
        precip_prob = normalize_probability(
            current.get("precipitation_probability"), scale="percent"
        )
    else:
        # Open-Meteo returns 0~100 integer already.
        precip_prob = normalize_probability(
            current.get("precipitation_probability"), scale="percent"
        )

    # Daily precipitation probability: use daily[0] consistently for all providers.
    daily_precip_max = None
    if daily:
        first_day = daily[0]
        if isinstance(first_day, dict):
            daily_precip_max = normalize_probability(
                first_day.get("precipitation_probability_max"), scale="percent"
            )

    # Build normalized daily forecast list.
    normalized_daily = []
    for day in daily:
        if not isinstance(day, dict):
            continue
        weather_desc = _safe_str(day.get("weather_description"))
        weather_code = day.get("weather_code")
        if weather_code is not None:
            try:
                weather_code = int(weather_code)
            except (TypeError, ValueError):
                weather_code = None
        normalized_daily.append({
            "date": day.get("date"),
            "temperature_max": day.get("temperature_max"),
            "temperature_min": day.get("temperature_min"),
            "precipitation_probability_max": normalize_probability(
                day.get("precipitation_probability_max"), scale="percent"
            ),
            "precipitation_sum": day.get("precipitation_sum"),
            "weather_code": weather_code,
            "weather": day.get("weather"),
            "weather_description": weather_desc,
        })

    # Safe weather description for current.
    current_weather_desc = _safe_str(current.get("weather_description"))
    # Use the full description as the short weather label. The previous
    # split()[0] was fragile: multi-word descriptions (e.g. "Partly cloudy")
    # would lose information, and single-word localized descriptions already
    # return the whole string. Consumers read weather_description for display.
    current_weather = current_weather_desc

    return copy.deepcopy({
        "city": raw.get("city", ""),
        "latitude": raw.get("latitude"),
        "longitude": raw.get("longitude"),
        "temperature": current.get("temperature"),
        "precipitation_probability": precip_prob,
        "daily_precipitation_probability_max": daily_precip_max,
        "weather_code": current.get("weather_code"),
        "weather": current_weather,
        "weather_description": current_weather_desc,
        "source": source,
        "language": language,
        "daily_forecast": normalized_daily if normalized_daily else None,
        "is_fallback": raw.get("is_fallback", False),
        "is_stale": raw.get("is_stale", False),
        # Clients return retrieved_at; map to updated_at and data_time for
        # WeatherOutput model and frontend WeatherData.data_time compatibility.
        "updated_at": raw.get("retrieved_at") or raw.get("updated_at"),
        "data_time": raw.get("retrieved_at") or raw.get("updated_at"),
    })
