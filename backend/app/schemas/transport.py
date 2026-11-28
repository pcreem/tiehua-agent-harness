"""Transport schemas."""


from pydantic import BaseModel, Field

from app.schemas.common import Coordinates


class TransportRequest(BaseModel):
    origin: str = Field(..., description="起點地名或 lat,lon")
    destination: str = Field(..., description="終點地名或 lat,lon")
    mode: str = Field(default="driving", description="driving / walking / cycling")
    language: str = Field(default="zh-TW", description="回應語言")


class RouteResult(BaseModel):
    distance_meters: float
    duration_seconds: float
    geometry: dict | None = None
    origin: Coordinates
    destination: Coordinates
    profile: str
    source: str = "OSRM"


class TransportResponse(BaseModel):
    origin: str
    destination: str
    mode: str
    distance_meters: int
    distance_km: float
    duration_seconds: int
    duration_min: float
    route_summary: str | None = None
    source: str = "osrm"
    language: str = "zh-TW"
    geometry: str | None = None
