"""Weather fallback coordinator: orchestrates providers with cache + circuit breaker."""

import copy
import logging
from datetime import datetime, timezone
from typing import Any

from src.observability.weather_cache import (
    _make_cache_key,
    get_cache,
    get_stale_cache,
    get_ttl_minutes,
    mark_stale,
    set_cache,
)
from src.observability.weather_circuit import CircuitBreaker
from src.observability.weather_clients import (
    MetNorwayWeatherClient,
    OpenMeteoWeatherClient,
    WeatherAPIClient,
    WeatherClient,
)

logger = logging.getLogger(__name__)


class WeatherFallbackCoordinator:
    """Coordinates weather providers with cache and circuit breaker."""

    def __init__(
        self,
        weatherapi_key: str | None = None,
        providers: list[WeatherClient] | None = None,
        circuit_breaker: CircuitBreaker | None = None,
    ):
        if providers is None:
            providers = []
            # Open-Meteo is the primary (free, no API key). MET Norway and
            # WeatherAPI are fallbacks in that order.
            providers.append(OpenMeteoWeatherClient())
            providers.append(MetNorwayWeatherClient())
            if weatherapi_key:
                providers.append(WeatherAPIClient(api_key=weatherapi_key))

        self.providers: list[WeatherClient] = providers
        self.circuit = circuit_breaker or CircuitBreaker()
        self._fallback_attempted: bool = False

    def fetch(
        self,
        city: str,
        latitude: float,
        longitude: float,
        language: str = "zh-TW",
        forecast_days: int = 1,
    ) -> dict[str, Any]:
        """Fetch weather with fallback chain. Returns unified dict."""
        cache_key = _make_cache_key(city, language, forecast_days)

        # 1. Check cache first (fresh cache)
        cached = get_cache(cache_key)
        if cached:
            logger.debug("Weather cache hit: %s", cache_key)
            result = copy.deepcopy(cached)
            # Preserve fallback flag based on source
            result["is_fallback"] = result.get("source", "") != "open-meteo"
            self._fallback_attempted = result["is_fallback"]
            return result

        # 2. Try providers in order
        last_error: str | None = None
        for provider in self.providers:
            provider_name = provider.__class__.__name__

            if not self.circuit.can_call(provider_name):
                logger.debug("Circuit breaker open for %s, skipping", provider_name)
                continue

            try:
                result = provider.fetch(
                    city=city,
                    latitude=latitude,
                    longitude=longitude,
                    language=language,
                    forecast_days=forecast_days,
                )
                # Success
                self.circuit.record_success(provider_name)
                result["is_fallback"] = not getattr(provider, "is_primary", False)
                self._fallback_attempted = result["is_fallback"]

                # Save to cache (deep copy to avoid shared object mutation)
                ttl = get_ttl_minutes(forecast_days)
                set_cache(cache_key, city, language, forecast_days, result.get("source", "unknown"), result, ttl)

                return copy.deepcopy(result)

            except Exception as exc:
                last_error = str(exc)
                self.circuit.record_failure(provider_name)
                logger.warning("Provider %s failed: %s", provider_name, exc)
                continue

        # 3. All providers failed — try stale cache
        stale = get_stale_cache(cache_key)
        if stale:
            result = copy.deepcopy(stale)
            result["is_stale"] = True
            mark_stale(cache_key)
            logger.warning("All providers failed, returning stale cache: %s", last_error)
            return result

        # 4. Nothing available — return generic error (no internal details leaked)
        return {
            "source": "none",
            "updated_at": datetime.now(timezone.utc).isoformat(),
            "is_fallback": False,
            "is_stale": False,
            "error": True,
            "error_type": "all_providers_failed",
            "message": "All weather providers failed. Unable to fetch weather data.",
            "current": {
                "temperature": None,
                "precipitation_probability": None,
                "weather_code": None,
                "weather_description": "無法取得天氣資料",
            },
            "daily": [],
            "city": city,
            "latitude": latitude,
            "longitude": longitude,
        }

    def is_fallback_used(self) -> bool:
        return self._fallback_attempted
