"""Favorites API v1 (spec 12.1 G)."""


from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.core.dependencies import get_db
from app.repositories.favorite_repository import FavoriteRepository
from app.schemas.favorite import FavoriteCreate, FavoriteResponse
from app.services.favorite_service import FavoriteService

router = APIRouter()


@router.get("", response_model=list[FavoriteResponse])
def list_favorites(session_id: str = Query(...), db: Session = Depends(get_db)):
    svc = FavoriteService(FavoriteRepository(db))
    return svc.list(session_id)


@router.post("", response_model=FavoriteResponse)
def add_favorite(data: FavoriteCreate, db: Session = Depends(get_db)):
    svc = FavoriteService(FavoriteRepository(db))
    return svc.add(data.session_id or "", data)


@router.delete("/{attraction_id}")
def remove_favorite(
    attraction_id: str,
    session_id: str = Query(...),
    db: Session = Depends(get_db),
):
    svc = FavoriteService(FavoriteRepository(db))
    ok = svc.remove(session_id, attraction_id)
    if not ok:
        raise HTTPException(status_code=404, detail="收藏不存在")
    return {"ok": True}
