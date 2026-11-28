"""FastAPI dependencies."""

from collections.abc import Generator

from app.database.connection import SessionLocal


def get_db() -> Generator:
    """Yield a SQLAlchemy session and close it after the request."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
