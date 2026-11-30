"""Convert Taiwan Tourism Bureau raw open data (Hotel/Restaurant/Event JSON)
into the processed dataset format used by the Agent Harness tools.

Source: https://media.taiwan.net.tw/XMLReleaseAll_public/v2.0/Zh_tw/
- Hotel-json.zip   -> data/raw/hotel_raw/HotelList.json
- Restaurant-json.zip -> data/raw/restaurant_raw/RestaurantList.json
- Event-json.zip   -> data/raw/event_raw/EventList.json

Output:
- data/processed/hotels.json
- data/processed/restaurants.json
- data/processed/events.json
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

RAW_DIR = Path(__file__).resolve().parent.parent / "data" / "raw"
PROCESSED_DIR = Path(__file__).resolve().parent.parent / "data" / "processed"

# ---------------------------------------------------------------------------
# Cuisine class code -> name mapping (best-effort, from common Taiwan tourism
# open data code tables). Unknown codes fall back to "其他".
# ---------------------------------------------------------------------------
CUISINE_CLASS_MAP: Dict[int, str] = {
    1: "中餐", 2: "西餐", 3: "日本料理", 4: "韓國料理", 5: "東南亞料理",
    6: "印度料理", 7: "美國料理", 8: "義大利料理", 9: "法國料理", 10: "披薩",
    11: "漢堡", 12: "麵食", 13: "便當", 14: "快餐", 15: "素食", 16: "海鮮",
    17: "牛排", 18: "火鍋", 19: "燒烤", 20: "小吃", 21: "早餐", 22: "甜點",
    23: "飲料", 24: "咖啡", 25: "茶飲", 26: "酒吧", 27: "夜市", 99: "其他",
}


def _safe_str(v: Any, default: str = "") -> str:
    if v is None:
        return default
    return str(v).strip()


def _safe_float(v: Any) -> Optional[float]:
    if v is None:
        return None
    try:
        return float(v)
    except (ValueError, TypeError):
        return None


def _safe_int(v: Any) -> Optional[int]:
    if v is None:
        return None
    try:
        return int(v)
    except (ValueError, TypeError):
        return None


def _extract_phones(item: Dict[str, Any]) -> List[str]:
    phones = item.get("Telephones") or []
    out: List[str] = []
    for p in phones:
        if isinstance(p, dict):
            tel = p.get("Tel") or p.get("tel") or ""
        elif isinstance(p, str):
            tel = p
        else:
            tel = str(p)
        if tel:
            out.append(tel)
    return out


def _extract_images(item: Dict[str, Any]) -> List[Dict[str, Any]]:
    images = item.get("Images") or []
    out: List[Dict[str, Any]] = []
    for img in images:
        if isinstance(img, dict):
            out.append({
                "url": img.get("URL") or img.get("url") or "",
                "description": img.get("Description") or img.get("description") or "",
                "name": img.get("Name") or img.get("name") or "",
            })
    return out


def _address(item: Dict[str, Any]) -> Dict[str, Any]:
    addr = item.get("PostalAddress") or {}
    return {
        "city": _safe_str(addr.get("City")),
        "town": _safe_str(addr.get("Town")),
        "street": _safe_str(addr.get("StreetAddress")),
        "zip": _safe_str(addr.get("ZipCode")),
    }


# ===========================================================================
# Hotel conversion
# ===========================================================================
def convert_hotels(raw_path: Path, out_path: Path) -> int:
    with open(raw_path, "r", encoding="utf-8-sig") as f:
        data = json.load(f)

    raw_hotels: List[Dict[str, Any]] = data.get("Hotels", [])
    out_hotels: List[Dict[str, Any]] = []

    for h in raw_hotels:
        addr = _address(h)
        lat = _safe_float(h.get("PositionLat") or h.get("latitude"))
        lon = _safe_float(h.get("PositionLon") or h.get("longitude"))

        # Price range string like "2200-3600"
        lowest = _safe_int(h.get("LowestPrice"))
        ceiling = _safe_int(h.get("CeilingPrice"))
        price_range = None
        if lowest is not None and ceiling is not None:
            price_range = f"{lowest}-{ceiling}"
        elif lowest is not None:
            price_range = f"{lowest}+"

        stars = _safe_int(h.get("HotelStars"))
        hotel_classes = h.get("HotelClasses") or []

        out_hotels.append({
            "id": _safe_str(h.get("HotelID")),
            "name": _safe_str(h.get("HotelName")),
            "city": addr["city"],
            "district": addr["town"],
            "address": f"{addr['city']}{addr['town']}{addr['street']}".strip(),
            "tel": (_extract_phones(h)[0] if _extract_phones(h) else None),
            "rating_star": stars,
            "price_range": price_range,
            "latitude": lat,
            "longitude": lon,
            "website_url": _safe_str(h.get("WebsiteURL")),
            "description": _safe_str(h.get("Description")),
            "facility": ", ".join(_safe_str(x) for x in (h.get("Facilities") or [])),
            "room_type": None,
            "source": "taiwan-tourism-bureau",
            "source_url": _safe_str(h.get("MapURLs") or h.get("WebsiteURL")),
            "images": _extract_images(h),
            "phones": _extract_phones(h),
            "category": "accommodation",
            "tags": [f"{stars}星" if stars else "未評星"] + [
                f"{c}" for c in hotel_classes
            ],
            "service_time_info": None,
            "traffic_info": _safe_str(h.get("TrafficInfo")),
            "parking_info": _safe_str(h.get("ParkingInfo")),
            "fee_info": price_range,
            "visit_duration": None,
            "is_free": False,
            "social_media": [],
            "attraction_classes": [],
            "last_updated": _safe_str(h.get("UpdateTime")),
        })

    out_path.parent.mkdir(parents=True, exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump({
            "source": "taiwan-tourism-bureau-hotel",
            "count": len(out_hotels),
            "last_updated": _safe_str(data.get("UpdateTime")),
            "hotels": out_hotels,
        }, f, ensure_ascii=False, indent=2)

    return len(out_hotels)


# ===========================================================================
# Restaurant conversion
# ===========================================================================
def convert_restaurants(raw_path: Path, out_path: Path) -> int:
    with open(raw_path, "r", encoding="utf-8-sig") as f:
        data = json.load(f)

    raw_restaurants: List[Dict[str, Any]] = data.get("Restaurants", [])
    out_restaurants: List[Dict[str, Any]] = []

    for r in raw_restaurants:
        addr = _address(r)
        lat = _safe_float(r.get("PositionLat") or r.get("latitude"))
        lon = _safe_float(r.get("PositionLon") or r.get("longitude"))

        cuisine_codes = r.get("CuisineClasses") or []
        cuisine_names = [CUISINE_CLASS_MAP.get(c, f"類別{c}") for c in cuisine_codes]

        out_restaurants.append({
            "id": _safe_str(r.get("RestaurantID")),
            "name": _safe_str(r.get("RestaurantName")),
            "city": addr["city"],
            "district": addr["town"],
            "address": f"{addr['city']}{addr['town']}{addr['street']}".strip(),
            "tel": (_extract_phones(r)[0] if _extract_phones(r) else None),
            "category": cuisine_names[0] if cuisine_names else "其他",
            "price_range": None,  # Raw data has no price field
            "latitude": lat,
            "longitude": lon,
            "website_url": _safe_str(r.get("WebsiteURL")),
            "description": _safe_str(r.get("Description")),
            "opentime": None,
            "parking_info": _safe_str(r.get("ParkingInfo")),
            "source": "taiwan-tourism-bureau",
            "images": _extract_images(r),
            "phones": _extract_phones(r),
            "tags": cuisine_names,
            "facility": ", ".join(_safe_str(x) for x in (r.get("Facilities") or [])),
            "service_time_info": _safe_str(r.get("ServiceTimeInfo")),
            "last_updated": _safe_str(r.get("UpdateTime")),
        })

    out_path.parent.mkdir(parents=True, exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump({
            "source": "taiwan-tourism-bureau-restaurant",
            "count": len(out_restaurants),
            "last_updated": _safe_str(data.get("UpdateTime")),
            "restaurants": out_restaurants,
        }, f, ensure_ascii=False, indent=2)

    return len(out_restaurants)


# ===========================================================================
# Event conversion
# ===========================================================================
def convert_events(raw_path: Path, out_path: Path) -> int:
    with open(raw_path, "r", encoding="utf-8-sig") as f:
        data = json.load(f)

    raw_events: List[Dict[str, Any]] = data.get("Events", [])
    out_events: List[Dict[str, Any]] = []

    for e in raw_events:
        addr = _address(e)
        lat = _safe_float(e.get("PositionLat") or e.get("latitude"))
        lon = _safe_float(e.get("PositionLon") or e.get("longitude"))

        start = _safe_str(e.get("StartDateTime"))
        end = _safe_str(e.get("EndDateTime"))

        out_events.append({
            "id": _safe_str(e.get("EventID")),
            "title": _safe_str(e.get("EventName")),
            "city": addr["city"],
            "district": addr["town"],
            "location": _safe_str(e.get("Location")) or f"{addr['city']}{addr['town']}".strip(),
            "category": None,
            "start_date": start[:10] if start else None,
            "end_date": end[:10] if end else None,
            "description": _safe_str(e.get("Description")),
            "website_url": _safe_str(e.get("WebsiteURL")),
            "organizer": None,
            "contact_tel": (_extract_phones(e)[0] if _extract_phones(e) else None),
            "source": "taiwan-tourism-bureau",
            "images": _extract_images(e),
            "tags": [],
            "last_updated": _safe_str(e.get("UpdateTime")),
        })

    out_path.parent.mkdir(parents=True, exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump({
            "source": "taiwan-tourism-bureau-event",
            "count": len(out_events),
            "last_updated": _safe_str(data.get("UpdateTime")),
            "events": out_events,
        }, f, ensure_ascii=False, indent=2)

    return len(out_events)


# ===========================================================================
# Main
# ===========================================================================
def main() -> None:
    PROCESSED_DIR.mkdir(parents=True, exist_ok=True)

    h_count = convert_hotels(
        RAW_DIR / "hotel_raw" / "HotelList.json",
        PROCESSED_DIR / "hotels.json",
    )
    print(f"Hotels converted: {h_count}")

    r_count = convert_restaurants(
        RAW_DIR / "restaurant_raw" / "RestaurantList.json",
        PROCESSED_DIR / "restaurants.json",
    )
    print(f"Restaurants converted: {r_count}")

    e_count = convert_events(
        RAW_DIR / "event_raw" / "EventList.json",
        PROCESSED_DIR / "events.json",
    )
    print(f"Events converted: {e_count}")

    print(f"\nAll done. Output in: {PROCESSED_DIR}")


if __name__ == "__main__":
    main()
