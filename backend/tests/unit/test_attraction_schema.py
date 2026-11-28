"""Tests for the Attraction schema (spec Section 4.2)."""

from app.schemas.attraction import Attraction
from app.schemas.common import Coordinates


def test_attraction_schema_coordinates():
    a = Attraction(
        id="attraction_001",
        name="測試景點",
        city="臺北市",
        district="北投區",
        category="nature",
        coordinates=Coordinates(latitude=25.1, longitude=121.5),
        source="交通部觀光署開放資料",
    )
    assert a.id == "attraction_001"
    assert a.coordinates.latitude == 25.1
    assert a.coordinates.longitude == 121.5
    assert a.source == "交通部觀光署開放資料"
    assert a.phone is None
