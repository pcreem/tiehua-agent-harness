"""Weather API v1."""

from fastapi import APIRouter, HTTPException

from app.schemas.weather import WeatherRequest, WeatherResponse
from app.services.weather_service import WeatherService

router = APIRouter()
_svc = WeatherService()


@router.get("", response_model=WeatherResponse)
async def get_weather(city: str, language: str = "zh-TW"):
    """取得指定縣市天氣資訊（使用景點座標查詢 Open-Meteo）"""
    try:
        return await _svc.get_weather(WeatherRequest(city=city, language=language))
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"天氣查詢失敗：{exc}") from exc
