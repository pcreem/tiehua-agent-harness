"""Health API (spec 12.1)."""

from fastapi import APIRouter

from app.core.config import settings

router = APIRouter()


@router.get("")
async def health():
    """Liveness probe - process is alive."""
    return {"status": "healthy", "service": settings.APP_NAME, "version": settings.APP_VERSION}


@router.get("/ready")
async def readiness():
    """Readiness probe - service can handle requests."""
    return {"status": "ready", "service": settings.APP_NAME}
