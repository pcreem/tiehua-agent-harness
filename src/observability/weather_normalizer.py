"""Weather data normalizer for unified provider output."""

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
    current = raw.get("current", {}) or {}
    daily = raw.get("daily", []) or []

    # Normalize precipitation probability based on provider unit convention
    if source == "weatherapi":
        # WeatherAPI current.precip_mm is precipitation AMOUNT (mm), not probability.
        # Current precipitation probability is not directly available; set None.
        # Daily precipitation probability uses daily_chance_of_rain (0~100 percent).
        precip_prob = None
        daily_precip_max = None
        if daily:
            daily_precip_max = normalize_probability(
                daily[0].get("daily_chance_of_rain"), scale="percent"
            )
    else:
        # Open-Meteo and MET Norway return 0~100 integer already
        precip_prob = normalize_probability(
            current.get("precipitation_probability"), scale="percent"
        )
        daily_precip_max = None
        if daily:
            daily_precip_max = normalize_probability(
                daily[0].get("precipitation_probability_max"), scale="percent"
            )

    # Build normalized daily forecast list
    normalized_daily = []
    for day in daily:
        normalized_daily.append({
            "date": day.get("date"),
            "temperature_max": day.get("temperature_max"),
            "temperature_min": day.get("temperature_min"),
            "precipitation_probability_max": normalize_probability(
                day.get("precipitation_probability_max"), scale="percent"
            ),
            "precipitation_sum": day.get("precipitation_sum"),
            "weather_code": day.get("weather_code"),
            "weather": day.get("weather"),
            "weather_description": day.get("weather_description"),
        })

    return {
        "city": raw.get("city", ""),
        "latitude": raw.get("latitude"),
        "longitude": raw.get("longitude"),
        "temperature": current.get("temperature"),
        "precipitation_probability": precip_prob,
        "daily_precipitation_probability_max": daily_precip_max,
        "weather_code": current.get("weather_code"),
        "weather": current.get("weather_description", "").split()[0]
        if current.get("weather_description")
        else None,
        "weather_description": current.get("weather_description"),
        "source": source,
        "language": raw.get("language", "zh-TW"),
        "daily_forecast": normalized_daily if normalized_daily else None,
        "is_fallback": raw.get("is_fallback", False),
        "is_stale": raw.get("is_stale", False),
        "updated_at": raw.get("updated_at"),
    }
