"""Open-Meteo weather integration.

Responsibilities (spec 6.2):
- accept latitude/longitude
- query the Open-Meteo forecast API
- translate fields into a unified WeatherData
- handle API errors and timeouts
- record fetched_at separately from forecast_time
"""

from datetime import datetime, timezone

import httpx

from app.core.config import settings
from app.core.logging import get_logger
from app.integrations.base import (
    IntegrationError,
    IntegrationInvalidResponseError,
    IntegrationTimeoutError,
)
from app.schemas.weather import WeatherData

logger = get_logger("integrations.open_meteo")

FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
GEOCODING_URL = "https://geocoding-api.open-meteo.com/v1/search"


class OpenMeteoClient:
    def __init__(self, base_url: str = FORECAST_URL, timeout: int | None = None):
        self.base_url = base_url
        self.timeout = timeout or settings.REQUEST_TIMEOUT

    async def get_weather(
        self, latitude: float, longitude: float
    ) -> WeatherData:
        """Fetch current weather for a coordinate pair."""
        params = {
            "latitude": latitude,
            "longitude": longitude,
            "current": "temperature_2m,precipitation_probability,weather_code",
            "daily": "precipitation_probability_max",
            "timezone": "auto",
        }
        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                resp = await client.get(self.base_url, params=params)
        except httpx.TimeoutException as exc:
            raise IntegrationTimeoutError(
                message="Open-Meteo request timed out", details={"lat": latitude, "lon": longitude}
            ) from exc
        except httpx.RequestError as exc:
            raise IntegrationError(
                message=f"Open-Meteo request failed: {exc}",
                details={"lat": latitude, "lon": longitude},
            ) from exc

        if resp.status_code >= 400:
            raise IntegrationInvalidResponseError(
                message=f"Open-Meteo returned HTTP {resp.status_code}",
                details={"status": resp.status_code},
            )

        try:
            data = resp.json()
        except ValueError as exc:
            raise IntegrationInvalidResponseError(
                message="Open-Meteo returned non-JSON response"
            ) from exc

        current = data.get("current", {}) or {}

        return WeatherData(
            latitude=float(latitude),
            longitude=float(longitude),
            temperature=current.get("temperature_2m"),
            apparent_temperature=current.get("apparent_temperature"),
            precipitation_probability=current.get("precipitation_probability"),
            weather_code=current.get("weather_code"),
            forecast_time=current.get("time"),
            fetched_at=datetime.now(timezone.utc).isoformat(),
            source="Open-Meteo",
        )

    async def geocode_city(self, city: str, language: str = "zh-TW") -> dict:
        """Geocode a city name to latitude/longitude (best effort)."""
        params = {"name": city, "count": 1, "language": language, "format": "json"}
        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                resp = await client.get(GEOCODING_URL, params=params)
        except httpx.TimeoutException as exc:
            raise IntegrationTimeoutError(message="Geocoding request timed out") from exc
        except httpx.RequestError as exc:
            raise IntegrationError(message=f"Geocoding request failed: {exc}") from exc

        if resp.status_code >= 400:
            raise IntegrationInvalidResponseError(message="Geocoding API error")

        try:
            data = resp.json()
        except ValueError as exc:
            raise IntegrationInvalidResponseError(message="Geocoding returned non-JSON") from exc

        results = data.get("results") or []
        if not results:
            raise IntegrationError(message=f"City not found: {city}", details={"city": city})

        result = results[0]
        return {
            "city": result.get("name", city),
            "latitude": result["latitude"],
            "longitude": result["longitude"],
        }
