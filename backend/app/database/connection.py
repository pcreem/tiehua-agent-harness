"""Database connection and session management (SQLAlchemy + SQLite)."""

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from app.core.config import settings


class Base(DeclarativeBase):
    """Base class for all SQLAlchemy models."""


engine = create_engine(
    settings.DATABASE_URL,
    connect_args={"check_same_thread": False}
    if settings.DATABASE_URL.startswith("sqlite")
    else {},
    pool_pre_ping=True,
)

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


def init_db() -> None:
    """Create all tables defined on the registered models."""
    import app.models  # noqa: F401  ensure all models are registered

    Base.metadata.create_all(bind=engine)

    # Idempotent column backfill for databases created before the `answer`
    # column was added to agent_runs (no Alembic in this project).
    from sqlalchemy import inspect, text
    inspector = inspect(engine)
    if inspector.has_table("agent_runs"):
        existing = {col["name"] for col in inspector.get_columns("agent_runs")}
        with engine.begin() as conn:
            if "answer" not in existing:
                conn.execute(text('ALTER TABLE agent_runs ADD COLUMN answer TEXT NOT NULL DEFAULT ""'))
