"""Pytest configuration for backend API tests.

Provides an in-memory SQLite database and a FastAPI TestClient with the
``get_db`` dependency overridden to use the test session.
"""

import os
import sys
import tempfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

# Make `backend/` importable so `app.*` resolves to `backend/app.*`
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

# Import models so they are registered on Base.metadata before create_all.
import app.models  # noqa: F401
from app.core.dependencies import get_db
from app.database.connection import Base

from backend.main import app


@pytest.fixture(scope="function")
def db_session():
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    engine = create_engine(
        f"sqlite:///{path}", connect_args={"check_same_thread": False}
    )
    TestingSessionLocal = sessionmaker(bind=engine)
    Base.metadata.create_all(bind=engine)
    db = TestingSessionLocal()
    try:
        yield db
    finally:
        db.close()
        engine.dispose()
        os.unlink(path)


@pytest.fixture(scope="function")
def client(db_session):
    def _get_db():
        yield db_session

    app.dependency_overrides[get_db] = _get_db
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()
