"""Favorite schemas."""

from datetime import datetime

from pydantic import BaseModel


class FavoriteBase(BaseModel):
    attraction_id: str


class FavoriteCreate(FavoriteBase):
    session_id: str | None = None


class FavoriteResponse(FavoriteBase):
    id: str
    session_id: str
    created_at: datetime

    model_config = {"from_attributes": True}
