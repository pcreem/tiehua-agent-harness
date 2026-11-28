"""Favorite service."""

from app.repositories.favorite_repository import FavoriteRepository
from app.schemas.favorite import FavoriteCreate, FavoriteResponse


class FavoriteService:
    def __init__(self, repo: FavoriteRepository):
        self.repo = repo

    def list(self, session_id: str) -> list[FavoriteResponse]:
        favs = self.repo.list_by_session(session_id)
        return [FavoriteResponse.model_validate(f) for f in favs]

    def add(self, session_id: str, data: FavoriteCreate) -> FavoriteResponse:
        sid = data.session_id or session_id
        existing = self.repo.get_by_session_and_attraction(sid, data.attraction_id)
        if existing:
            return FavoriteResponse.model_validate(existing)
        from app.models.favorite import Favorite
        fav = Favorite(session_id=sid, attraction_id=data.attraction_id)
        return FavoriteResponse.model_validate(self.repo.add(fav))

    def remove(self, session_id: str, attraction_id: str) -> bool:
        fav = self.repo.get_by_session_and_attraction(session_id, attraction_id)
        if not fav:
            return False
        return self.repo.delete(fav.id)
