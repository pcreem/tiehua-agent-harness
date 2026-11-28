"""Itinerary service."""


import builtins

from app.repositories.itinerary_repository import ItineraryRepository
from app.schemas.itinerary import (
    ItineraryCreate,
    ItineraryItemCreate,
    ItineraryItemReorder,
    ItineraryItemResponse,
    ItineraryResponse,
)


class ItineraryService:
    def __init__(self, repo: ItineraryRepository):
        self.repo = repo

    def list(self, session_id: str) -> list[ItineraryResponse]:
        return [ItineraryResponse.model_validate(i) for i in self.repo.list_by_session(session_id)]

    def create(self, session_id: str, data: ItineraryCreate) -> ItineraryResponse:
        from app.models.itinerary import Itinerary
        sid = data.session_id or session_id
        itin = Itinerary(session_id=sid, title=data.title or "新行程", travel_date=data.travel_date)
        self.repo.db.add(itin)
        self.repo.db.commit()
        self.repo.db.refresh(itin)
        return ItineraryResponse.model_validate(itin)

    def get(self, itinerary_id: str, session_id: str | None = None) -> ItineraryResponse | None:
        itin = self.repo.get(itinerary_id, session_id)
        if not itin:
            return None
        return ItineraryResponse.model_validate(itin)

    def add_item(self, itinerary_id: str, data: ItineraryItemCreate) -> ItineraryItemResponse:
        existing = self.repo.list_items(itinerary_id)
        sort_order = data.sort_order if data.sort_order is not None else len(existing)
        item = self.repo.add_item(itinerary_id, data.attraction_id, sort_order)
        return ItineraryItemResponse.model_validate(item)

    def remove_item(self, item_id: str, itinerary_id: str, session_id: str | None = None) -> bool:
        return self.repo.remove_item(item_id, itinerary_id, session_id)

    def reorder(self, itinerary_id: str, items: builtins.list[ItineraryItemReorder]) -> None:
        for item in items:
            db_item = self.repo.db.get(__import__("app.models.itinerary_item", fromlist=["ItineraryItem"]).ItineraryItem, item.item_id)
            if db_item and db_item.itinerary_id == itinerary_id:
                db_item.sort_order = item.sort_order
        self.repo.db.commit()
