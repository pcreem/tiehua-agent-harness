"""Itinerary API v1 (spec 12.1 F)."""


from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.core.dependencies import get_db
from app.repositories.itinerary_repository import ItineraryRepository
from app.schemas.itinerary import (
    ItineraryCreate,
    ItineraryItemCreate,
    ItineraryItemReorder,
    ItineraryItemResponse,
    ItineraryResponse,
)
from app.services.itinerary_service import ItineraryService

router = APIRouter()


@router.get("", response_model=list[ItineraryResponse])
def list_itineraries(session_id: str = Query(...), db: Session = Depends(get_db)):
    svc = ItineraryService(ItineraryRepository(db))
    return svc.list(session_id)


@router.post("", response_model=ItineraryResponse)
def create_itinerary(data: ItineraryCreate, db: Session = Depends(get_db)):
    svc = ItineraryService(ItineraryRepository(db))
    return svc.create(data.session_id or "", data)


@router.get("/{itinerary_id}", response_model=ItineraryResponse)
def get_itinerary(itinerary_id: str, session_id: str = Query(...), db: Session = Depends(get_db)):
    svc = ItineraryService(ItineraryRepository(db))
    itin = svc.get(itinerary_id, session_id)
    if not itin:
        raise HTTPException(status_code=404, detail="行程不存在")
    return itin


@router.delete("/{itinerary_id}")
def delete_itinerary(itinerary_id: str, session_id: str = Query(...), db: Session = Depends(get_db)):
    svc = ItineraryService(ItineraryRepository(db))
    ok = svc.repo.delete(itinerary_id, session_id)
    if not ok:
        raise HTTPException(status_code=404, detail="行程不存在")
    return {"ok": True}


@router.post("/{itinerary_id}/items", response_model=ItineraryItemResponse)
def add_item(
    itinerary_id: str, data: ItineraryItemCreate, db: Session = Depends(get_db)
):
    svc = ItineraryService(ItineraryRepository(db))
    return svc.add_item(itinerary_id, data)


@router.delete("/{itinerary_id}/items/{item_id}")
def remove_item(itinerary_id: str, item_id: str, session_id: str = Query(...), db: Session = Depends(get_db)):
    svc = ItineraryService(ItineraryRepository(db))
    ok = svc.remove_item(item_id, itinerary_id, session_id)
    if not ok:
        raise HTTPException(status_code=404, detail="行程項目不存在")
    return {"ok": True}


@router.patch("/{itinerary_id}/items/reorder")
def reorder_items(
    itinerary_id: str,
    items: list[ItineraryItemReorder],
    db: Session = Depends(get_db),
):
    svc = ItineraryService(ItineraryRepository(db))
    svc.reorder(itinerary_id, items)
    return {"ok": True}
