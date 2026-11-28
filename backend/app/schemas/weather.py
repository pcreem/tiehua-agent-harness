"""Weather schemas."""


from pydantic import BaseModel, Field

from app.schemas.common import Coordinates


class WeatherRequest(BaseModel):
    city: str = Field(..., description="縣市名稱")
    language: str = Field(default="zh-TW", description="回應語言")


class WeatherData(BaseModel):
    latitude: float
    longitude: float
    temperature: float | None = None
    apparent_temperature: float | None = None
    precipitation_probability: float | None = None
    weather_code: int | None = None
    forecast_time: str | None = None
    fetched_at: str
    source: str = "Open-Meteo"


class WeatherResponse(BaseModel):
    city: str
    weather_description: str
    temperature: float
    precipitation_probability: float
    daily_precipitation_probability_max: float
    data_time: str
    language: str = "zh-TW"
    coordinates: Coordinates | None = None
