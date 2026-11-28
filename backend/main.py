"""Taiwan Tourism AI Agent - FastAPI Entry Point

Exposes:
- Structured v1 API under /api/v1
- Serves built frontend static files at /
"""

# ruff: noqa: E402  (sys.path.insert must precede `from app.*` imports)

import os
import sys
from contextlib import asynccontextmanager
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

# Ensure `backend/` is importable so `app.*` resolves to `backend/app.*`
sys.path.insert(0, str(Path(__file__).resolve().parent))

# Ensure project root is importable so `src.*` (Agent Harness) resolves.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

# Load project-root .env so KILO_API_KEY etc. are available via os.environ.
load_dotenv(dotenv_path=Path(__file__).resolve().parent.parent / ".env", override=False)

from app.api.router import api_router
from app.core.config import settings
from app.core.exceptions import AppError, app_error_handler
from app.core.logging import get_logger, setup_logging
from app.database.connection import init_db

_logger = get_logger("api")


@asynccontextmanager
async def lifespan(app: FastAPI):
    setup_logging(level=os.getenv("LOG_LEVEL", "INFO"), json_logs=False)
    init_db()
    _logger.info("api_started", version=settings.APP_VERSION)
    yield
    _logger.info("api_shutdown")


app = FastAPI(
    title="Taiwan Tourism AI Agent",
    description="AI 旅遊探索 × 智慧行程規劃 × Agent Harness 技術展示",
    version=settings.APP_VERSION,
    lifespan=lifespan,
)

# Unified application error handler
app.add_exception_handler(AppError, app_error_handler)

# CORS for frontend
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Structured v1 API under /api/v1
app.include_router(api_router, prefix="/api/v1")


@app.get("/api/health")
async def health():
    """系統健康檢查"""
    return {"status": "ok", "service": "taiwan-tourism-ai-agent"}


@app.get("/")
async def root():
    return {
        "name": "Taiwan Tourism AI Agent",
        "description": "AI 旅遊探索 × 智慧行程規劃 × Agent Harness 技術展示",
        "version": settings.APP_VERSION,
        "endpoints": {
            "health": "/api/health",
            "health_v1": "/api/v1/health",
            "ready_v1": "/api/v1/health/ready",
            "attractions_v1": "/api/v1/attractions",
            "weather_v1": "/api/v1/weather",
            "transport_v1": "/api/v1/transport/route",
            "chat_v1": "/api/v1/chat",
            "chat_stream_v1": "/api/v1/chat/stream",
            "conversations_v1": "/api/v1/conversations",
            "favorites_v1": "/api/v1/favorites",
            "itineraries_v1": "/api/v1/itineraries",
            "agent_v1": "/api/v1/agent",
        },
    }


# Serve frontend static files (built React app) if present
frontend_dist = os.path.join(os.path.dirname(__file__), "..", "frontend", "dist")
if os.path.exists(frontend_dist):
    app.mount("/", StaticFiles(directory=frontend_dist, html=True), name="frontend")
