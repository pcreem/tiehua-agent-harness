"""Favorite repository."""


from sqlalchemy.orm import Session

from app.models.favorite import Favorite
from app.repositories.base import BaseRepository


class FavoriteRepository(BaseRepository[Favorite]):
    def __init__(self, db: Session):
        super().__init__(Favorite, db)

    def list_by_session(self, session_id: str) -> list[Favorite]:
        return (
            self.db.query(Favorite)
            .filter(Favorite.session_id == session_id)
            .all()
        )

    def get_by_session_and_attraction(self, session_id: str, attraction_id: str) -> Favorite | None:
        return (
            self.db.query(Favorite)
            .filter(Favorite.session_id == session_id, Favorite.attraction_id == attraction_id)
            .first()
        )
