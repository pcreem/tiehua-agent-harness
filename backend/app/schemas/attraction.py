"""Attraction schemas following the unified Attraction Schema."""


from pydantic import BaseModel, Field

from app.schemas.common import Coordinates, PaginatedResponse


class Attraction(BaseModel):
    """Standardized attraction record (spec Section 4.2)."""

    id: str
    name: str
    description: str | None = None
    city: str | None = None
    district: str | None = None
    category: str | None = None
    address: str | None = None
    coordinates: Coordinates
    phone: str | None = None
    website: str | None = None
    image_url: str | None = None
    source: str
    source_updated_at: str | None = None


class AttractionSearchRequest(BaseModel):
    city: str | None = Field(default=None, description="縣市")
    district: str | None = Field(default=None, description="行政區")
    category: str | None = Field(default=None, description="景點類別")
    keyword: str | None = Field(default=None, description="關鍵字")
    has_coordinates: bool | None = Field(default=None, description="是否有座標")
    limit: int = Field(default=20, ge=1, le=100, description="每頁筆數")
    offset: int = Field(default=0, ge=0, description="分頁位置")


class AttractionSearchResponse(PaginatedResponse[Attraction]):
    pass


class AttractionDetailResponse(BaseModel):
    attraction: Attraction


class FilterOptionsResponse(BaseModel):
    cities: list[str]
    categories: list[str]
    districts: list[str]
