"""Common schemas shared across the API."""

from typing import Any, Generic, TypeVar

from pydantic import BaseModel


class Coordinates(BaseModel):
    """Geographic coordinates."""

    latitude: float | None = None
    longitude: float | None = None


class ErrorResponse(BaseModel):
    """Unified error response."""

    code: str
    message: str
    details: dict[str, Any] | None = None
    request_id: str | None = None


class Pagination(BaseModel):
    """Pagination metadata."""

    total: int
    limit: int
    offset: int


class ResponseMeta(BaseModel):
    """Standard response metadata."""

    request_id: str
    timestamp: str


T = TypeVar("T")


class PaginatedResponse(BaseModel, Generic[T]):
    """Standard paginated list response."""

    items: list[T]
    pagination: Pagination
