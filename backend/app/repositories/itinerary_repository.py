"""Itinerary repository."""

from sqlalchemy.orm import Session

from app.models.itinerary import Itinerary
from app.models.itinerary_item import ItineraryItem
from app.repositories.base import BaseRepository


class ItineraryRepository(BaseRepository[Itinerary]):
    def __init__(self, db: Session):
        super().__init__(Itinerary, db)

    def list_by_session(self, session_id: str) -> list[Itinerary]:
        return (
            self.db.query(Itinerary)
            .filter(Itinerary.session_id == session_id)
            .all()
        )

    def get(self, id: str, session_id: str | None = None) -> Itinerary | None:
        query = self.db.query(Itinerary).filter(Itinerary.id == id)
        if session_id:
            query = query.filter(Itinerary.session_id == session_id)
        return query.first()

    def add_item(self, itinerary_id: str, attraction_id: str, sort_order: int) -> ItineraryItem:
        item = ItineraryItem(itinerary_id=itinerary_id, attraction_id=attraction_id, sort_order=sort_order)
        self.db.add(item)
        self.db.commit()
        self.db.refresh(item)
        return item

    def list_items(self, itinerary_id: str) -> list[ItineraryItem]:
        return (
            self.db.query(ItineraryItem)
            .filter(ItineraryItem.itinerary_id == itinerary_id)
            .order_by(ItineraryItem.sort_order.asc())
            .all()
        )

    def remove_item(self, item_id: str, itinerary_id: str, session_id: str | None = None) -> bool:
        query = self.db.query(ItineraryItem).filter(ItineraryItem.id == item_id)
        if itinerary_id:
            query = query.filter(ItineraryItem.itinerary_id == itinerary_id)
        item = query.first()
        if not item:
            return False
        if session_id:
            itin = self.db.get(Itinerary, item.itinerary_id)
            if not itin or itin.session_id != session_id:
                return False
        self.db.delete(item)
        self.db.commit()
        return True

    def delete(self, id: str, session_id: str | None = None) -> bool:
        query = self.db.query(Itinerary).filter(Itinerary.id == id)
        if session_id:
            query = query.filter(Itinerary.session_id == session_id)
        obj = query.first()
        if not obj:
            return False
        self.db.delete(obj)
        self.db.commit()
        return True
