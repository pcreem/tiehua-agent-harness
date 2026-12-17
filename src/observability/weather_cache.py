"""Weather cache access layer for fallback system."""

import json
import sys
from pathlib import Path
from datetime import datetime, timedelta
from typing import Optional

# Ensure backend/app is importable when used outside uvicorn context
_backend_dir = str(Path(__file__).resolve().parents[2] / "backend")
if _backend_dir not in sys.path:
    sys.path.insert(0, _backend_dir)

from app.database.connection import SessionLocal
from app.models.weather_cache import WeatherCache

# TTL settings (minutes)
CURRENT_WEATHER_TTL_MINUTES = 15
DAILY_FORECAST_TTL_MINUTES = 60
STALE_CACHE_TTL_HOURS = 24


def _make_cache_key(city: str, language: str, forecast_days: int) -> str:
    """Build deterministic cache key."""
    return f"{city.strip().lower()}:{language}:{forecast_days}"


def get_cache(cache_key: str) -> Optional[dict]:
    """Get cached weather data if not expired.

    Returns None if missing, expired, or stale. Stale cache (expired but within
    stale window) is handled by get_stale_cache() separately.
    """
    db = SessionLocal()
    try:
        entry = db.query(WeatherCache).filter(WeatherCache.cache_key == cache_key).first()
        if not entry:
            return None
        if entry.is_expired():
            # Purge if beyond stale window
            if datetime.utcnow() > entry.expires_at + timedelta(hours=STALE_CACHE_TTL_HOURS):
                db.delete(entry)
                db.commit()
            return None
        # Fresh cache: return a copy to avoid shared object mutation
        data = json.loads(entry.data)
        return copy.deepcopy(data)
    finally:
        db.close()


def get_stale_cache(cache_key: str) -> Optional[dict]:
    """Get stale cache data (expired but within stale window).

    Returns the data if the entry exists, is expired, and is within the stale
    window. Returns None otherwise.
    """
    import copy
    db = SessionLocal()
    try:
        entry = db.query(WeatherCache).filter(WeatherCache.cache_key == cache_key).first()
        if not entry:
            return None
        if not entry.is_expired():
            # Not expired yet, not stale
            return None
        # Within stale window?
        if datetime.utcnow() > entry.expires_at + timedelta(hours=STALE_CACHE_TTL_HOURS):
            db.delete(entry)
            db.commit()
            return None
        data = json.loads(entry.data)
        return copy.deepcopy(data)
    finally:
        db.close()


def set_cache(
    cache_key: str,
    city: str,
    language: str,
    forecast_days: int,
    source: str,
    data: dict,
    ttl_minutes: int,
) -> None:
    """Upsert weather cache entry."""
    import copy
    db = SessionLocal()
    try:
        entry = db.query(WeatherCache).filter(WeatherCache.cache_key == cache_key).first()
        expires_at = datetime.utcnow() + timedelta(minutes=ttl_minutes)
        payload = json.dumps(data, ensure_ascii=False)
        if entry:
            entry.city = city
            entry.language = language
            entry.forecast_days = forecast_days
            entry.source = source
            entry.data = payload
            entry.expires_at = expires_at
            entry.is_stale = False
            entry.created_at = datetime.utcnow()
        else:
            entry = WeatherCache(
                cache_key=cache_key,
                city=city,
                language=language,
                forecast_days=forecast_days,
                source=source,
                data=payload,
                expires_at=expires_at,
                is_stale=False,
            )
            db.add(entry)
        db.commit()
    finally:
        db.close()


def mark_stale(cache_key: str) -> None:
    """Mark cache entry as stale without deleting."""
    db = SessionLocal()
    try:
        entry = db.query(WeatherCache).filter(WeatherCache.cache_key == cache_key).first()
        if entry:
            entry.is_stale = True
            db.commit()
    finally:
        db.close()


def get_ttl_minutes(forecast_days: int) -> int:
    """Return TTL minutes based on forecast type."""
    if forecast_days <= 1:
        return CURRENT_WEATHER_TTL_MINUTES
    return DAILY_FORECAST_TTL_MINUTES
