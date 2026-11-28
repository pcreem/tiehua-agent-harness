"""OSRM routing integration.

Responsibilities (spec 6.3):
- validate origin/destination coordinates
- query the OSRM routing API
- compute distance/duration
- convert route geometry into a unified RouteResult
- driving profile only in the first version
"""

import httpx

from app.core.config import settings
from app.core.logging import get_logger
from app.integrations.base import (
    IntegrationError,
    IntegrationInvalidResponseError,
    IntegrationTimeoutError,
)
from app.schemas.common import Coordinates
from app.schemas.transport import RouteResult

logger = get_logger("integrations.osrm")

ROUTE_URL = "https://router.project-osrm.org/route/v1/{profile}/{lon1},{lat1};{lon2},{lat2}"


class OsrmClient:
    def __init__(self, base_url: str = "https://router.project-osrm.org", timeout: int | None = None):
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout or settings.REQUEST_TIMEOUT

    async def get_route(
        self,
        origin_lat: float,
        origin_lon: float,
        destination_lat: float,
        destination_lon: float,
        profile: str = "driving",
    ) -> RouteResult:
        """Query OSRM for a road route between two points."""
        if profile not in ("driving", "walking", "cycling"):
            profile = "driving"

        url = self.base_url + f"/route/v1/{profile}/{origin_lon},{origin_lat};{destination_lon},{destination_lat}"
        params = {"overview": "false", "geometries": "polyline"}

        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                resp = await client.get(url, params=params)
        except httpx.TimeoutException as exc:
            raise IntegrationTimeoutError(message="OSRM route request timed out") from exc
        except httpx.RequestError as exc:
            raise IntegrationError(message=f"OSRM route request failed: {exc}") from exc

        if resp.status_code >= 400:
            raise IntegrationInvalidResponseError(message=f"OSRM returned HTTP {resp.status_code}")

        try:
            data = resp.json()
        except ValueError as exc:
            raise IntegrationInvalidResponseError(message="OSRM returned non-JSON response") from exc

        routes = data.get("routes") or []
        if not routes:
            raise IntegrationError(message="No route found", details={"profile": profile})

        route = routes[0]
        distance_meters = float(route.get("distance", 0))
        duration_seconds = float(route.get("duration", 0))
        geometry = route.get("geometry")

        return RouteResult(
            distance_meters=distance_meters,
            duration_seconds=duration_seconds,
            geometry=geometry,
            origin=Coordinates(latitude=origin_lat, longitude=origin_lon),
            destination=Coordinates(latitude=destination_lat, longitude=destination_lon),
            profile=profile,
            source="OSRM",
        )
