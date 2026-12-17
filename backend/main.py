"""Taipei Tourism AI Agent - FastAPI Entry Point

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
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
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
    title="Taipei Tourism AI Agent",
    description="台北市觀光 × AI 旅遊探索 × Agent Harness 技術展示",
    version=settings.APP_VERSION,
    lifespan=lifespan,
)

# Unified application error handler
app.add_exception_handler(AppError, app_error_handler)

# CORS for frontend - allowed origins from environment (comma-separated)
_cors_origins = os.getenv("CORS_ORIGINS", "*")
allow_origins = [o.strip() for o in _cors_origins.split(",") if o.strip()]
# allow_credentials cannot be True with wildcard origins
allow_credentials = "*" not in allow_origins

app.add_middleware(
    CORSMiddleware,
    allow_origins=allow_origins,
    allow_credentials=allow_credentials,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Structured v1 API under /api/v1
app.include_router(api_router, prefix="/api/v1")


@app.get("/api/health")
async def health():
    """系統健康檢查"""
    return {"status": "ok",         "service": "taipei-tourism-ai-agent"}


# Serve frontend static assets (built React app) if present
frontend_dist = os.path.join(os.path.dirname(__file__), "..", "frontend", "dist")
if os.path.exists(frontend_dist):
    assets_dir = os.path.join(frontend_dist, "assets")
    if os.path.exists(assets_dir):
        app.mount("/assets", StaticFiles(directory=assets_dir), name="assets")

    index_path = os.path.join(frontend_dist, "index.html")

    @app.get("/{full_path:path}")
    async def spa_fallback(full_path: str):
        """SPA catch-all: serve index.html for client-side routes (non-API)."""
        if full_path.startswith("api/"):
            raise HTTPException(status_code=404, detail="Not found")
        return FileResponse(index_path)
