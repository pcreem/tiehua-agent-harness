"""Itinerary schemas."""

from datetime import datetime

from pydantic import BaseModel, Field


class ItineraryItemBase(BaseModel):
    attraction_id: str
    sort_order: int = Field(default=0, ge=0)


class ItineraryItemCreate(ItineraryItemBase):
    pass


class ItineraryItemResponse(ItineraryItemBase):
    id: str
    itinerary_id: str
    created_at: datetime

    model_config = {"from_attributes": True}


class ItineraryBase(BaseModel):
    title: str | None = None
    travel_date: str | None = None


class ItineraryCreate(ItineraryBase):
    session_id: str | None = None


class ItineraryResponse(ItineraryBase):
    id: str
    session_id: str
    created_at: datetime
    updated_at: datetime
    items: list[ItineraryItemResponse] = Field(default_factory=list)

    model_config = {"from_attributes": True}


class ItineraryItemReorder(BaseModel):
    item_id: str
    sort_order: int = Field(ge=0)
