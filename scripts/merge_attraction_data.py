"""Convert and merge new Taiwan attraction data into processed/attractions.json.

Maps the new AttractionList.json format (from Taiwan Tourism Bureau) to the
existing AttractionResult schema, enriching existing entries and adding new ones.
"""

import json
from pathlib import Path
from collections import Counter

BASE_DIR = Path(__file__).resolve().parent.parent
EXISTING_PATH = BASE_DIR / "data" / "processed" / "attractions.json"
NEW_PATH = BASE_DIR / "data" / "raw" / "attraction_new" / "AttractionList.json"
OUTPUT_PATH = BASE_DIR / "data" / "processed" / "attractions.json"

# Map numeric AttractionClasses to our category schema
ATTRACTION_CLASS_MAP = {
    1: "nature",      # General nature
    2: "nature",      # Forest parks
    3: "sightseeing", # Historical buildings
    4: "sightseeing", # Temples
    5: "sightseeing", # Museums
    6: "activity",    # Cultural experience
    7: "nature",      # Parks
    8: "sightseeing", # Military/historical sites
    9: "activity",    # Farms/agricultural tourism
    10: "activity",   # Hot springs
    11: "nature",     # Beaches/scenic spots
    12: "nature",     # Beaches
    13: "activity",   # Parks/golf
    14: "activity",   # Breweries/experience
    15: "activity",   # Parks/squares
    16: "nature",     # Forest recreation areas
    17: "nature",     # Wetland forests
    18: "sightseeing",# Military sites
    19: "nature",     # Ecological parks
    20: "activity",   # Theme parks
    21: "activity",   # Leisure farms
    22: "sightseeing",# Old streets
    23: "activity",   # Trains/transport
    24: "nature",     # Ecological/fishing villages
    25: "sightseeing",# Cultural venues
    26: "nature",     # Nature education centers
    27: "activity",   # Playgrounds
    254: "nature",    # Hiking trails/gold mining towns
}

DEFAULT_CATEGORY = "sightseeing"

# 服務狀態代碼對應說明（供 downstream 參考）
SERVICE_STATUS_MAP = {
    0: "normal",
    1: "normal",
    3: "closed_or_suspended",
}

# 暫停營運原因關鍵字（從景點名稱中推斷）
SUSPENSION_KEYWORDS = [
    "暫停營業", "封閉中", "施工閉園", "休園", "暫停開放",
    "停止營業", "整修中", "維修中",
]


def _normalize_family_suitability(value: str) -> str:
    """將舊資料的非標準值對齊到 taxonomy (high/medium/low/unknown)。"""
    if value == "family_friendly":
        return "high"
    if value in ("high", "medium", "low", "unknown"):
        return value
    return "unknown"


def _judge_family_suitability(tags, category, name):
    """根據 Tags、類別和名稱判斷親子適合度，避免硬編碼預設值。"""
    tag_str = " ".join(tags or [])
    name_str = name or ""
    category_str = (category or "").lower()

    high_keywords = ["親子", "家庭", "兒童", "孩童", "親子共遊", "兒童館", "水族館", "動物園", "遊樂場", "科學館"]
    medium_keywords = ["博物館", "美術館", "紀念館", "文化館", "圖書館", "教育", "展覽"]
    low_keywords = ["夜市", "酒吧", "KTV", "菸酒", "夜總會", "成人"]

    # low：不適合親子/長者的場域
    if any(k in tag_str for k in low_keywords) or any(k in name_str for k in low_keywords):
        return "low"
    if category_str in ("activity", "sightseeing") and any(k in tag_str for k in ["夜市", "酒吧"]):
        return "low"

    # high：明確標記親子/家庭，或屬於兒童友善類別
    if any(k in tag_str for k in high_keywords):
        return "high"
    if any(k in name_str for k in ["科學館", "兒童", "水族館", "動物園", "遊樂場", "親子"]):
        return "high"
    if category_str in ("activity", "sightseeing") and any(k in tag_str for k in ["教育", "互動", "體驗"]):
        return "high"

    # medium：博物館、美術館等教育場域
    if any(k in tag_str for k in medium_keywords):
        return "medium"
    if any(k in name_str for k in ["博物館", "美術館", "紀念館", "文化中心", "圖書館"]):
        return "medium"

    return "unknown"


def _judge_indoor_outdoor(tags, description, category):
    """根據 Tags 與 Description 判斷室內/室外，避免硬編碼預設值。"""
    tag_str = " ".join(tags or [])
    desc = description or ""
    category_str = (category or "").lower()
    indoor_keywords = [
        "博物館", "美術館", "科學館", "展覽館", "紀念館",
        "圖書館", "文化館", "公會堂", "展示館", "陳列館",
        "遊客中心", "水族館", "動物園", "劇場", "音樂廳",
    ]
    indoor_desc_keywords = [
        "室內", "展覽館", "博物館", "美術館", "科學館", "紀念館",
        "文化館", "公會堂", "展示館", "陳列館", "館內", "展廳",
    ]
    if any(k in tag_str for k in indoor_keywords) or any(
        k in desc for k in indoor_desc_keywords
    ):
        return "indoor"
    # 室內類別
    if category_str in ("sightseeing", "activity") and any(k in tag_str for k in ["博物館", "美術館", "科學館"]):
        return "indoor"
    return "unknown"


def _infer_suspension_reason(name: str) -> str:
    """從景點名稱推斷暫停營運原因。"""
    for kw in SUSPENSION_KEYWORDS:
        if kw in name:
            return f"{kw}"
    return "服務狀態標示為暫停營運"


def map_category(attraction_classes):
    """Map numeric AttractionClasses to category string."""
    if not attraction_classes:
        return DEFAULT_CATEGORY
    # Return the first matching mapped category, default to sightseeing
    for cls in attraction_classes:
        if cls in ATTRACTION_CLASS_MAP:
            return ATTRACTION_CLASS_MAP[cls]
    return DEFAULT_CATEGORY


def convert_attraction(item, fee_lookup: dict | None = None, service_time_lookup: dict | None = None):
    """Convert a single new-format attraction to the existing schema.

    Args:
        item: Raw attraction record from AttractionList.json.
        fee_lookup: Optional dict mapping AttractionID -> fee detail from AttractionFeeList.json.
        service_time_lookup: Optional dict mapping AttractionID -> service time detail from AttractionServiceTimeList.json.
    """
    postal = item.get("PostalAddress", {}) or {}
    images = item.get("Images", []) or []

    image_list = []
    for img in images[:5]:  # Limit to 5 images for map viz
        if img.get("URL"):
            image_list.append({
                "name": img.get("Name", ""),
                "url": img.get("URL", ""),
                "description": img.get("Description", ""),
            })

    telephones = item.get("Telephones", []) or []
    phone_list = [t.get("Tel", "") for t in telephones if t.get("Tel")]

    aid = item.get("AttractionID", "")
    fee_detail = (fee_lookup or {}).get(aid, {})
    service_time_detail = (service_time_lookup or {}).get(aid, {})

    # Map category classes to string for family/indoor judgment
    mapped_category = map_category(item.get("AttractionClasses", []))

    # Build fee_info from FeeList (more detailed than raw FeeInfo)
    fees = fee_detail.get("Fees", []) if fee_detail else []
    if fees:
        fee_parts = []
        for f in fees:
            name = f.get("Name", "")
            price = f.get("Price")
            desc = f.get("Description", "")
            price_str = f"{price}元" if price is not None else "免費"
            if desc:
                fee_parts.append(f"{name}({price_str}): {desc}")
            else:
                fee_parts.append(f"{name}({price_str})")
        fee_info = "; ".join(fee_parts)
    else:
        fee_info = item.get("FeeInfo", "") or ""

    # Build service_times from ServiceTimeList (more detailed than raw ServiceTimeInfo)
    service_times = service_time_detail.get("ServiceTimes", []) if service_time_detail else []
    service_times_list = []
    for st in service_times:
        start = st.get("StartTime", "")
        end = st.get("EndTime", "")
        days = ", ".join(st.get("ServiceDays", []) or [])
        name = st.get("Name", "")
        service_times_list.append({
            "name": name,
            "days": days,
            "start_time": start,
            "end_time": end,
        })

    # Suspension note when status == 3
    service_status = item.get("ServiceStatus")
    suspension_note = None
    if service_status == 3:
        reason = _infer_suspension_reason(item.get("AttractionName", ""))
        suspension_note = {
            "reason": reason,
            "last_updated": item.get("UpdateTime", ""),
            "message": f"此景點目前為暫停營運（{reason}），資料最後更新於 {item.get('UpdateTime', '')}，建議出發前再次確認。",
        }

    return {
        "id": aid,
        "name": item.get("AttractionName", ""),
        "city": postal.get("City", ""),
        "district": postal.get("Town", ""),
        "category": map_category(item.get("AttractionClasses", [])),
        "tags": item.get("Tags", []) or [],
        "description": item.get("Description", ""),
        "address": postal.get("StreetAddress", ""),
        "latitude": item.get("PositionLat"),
        "longitude": item.get("PositionLon"),
        "family_suitability": _judge_family_suitability(
            item.get("Tags", []),
            mapped_category,
            item.get("AttractionName", ""),
        ),
        "indoor_outdoor": _judge_indoor_outdoor(
            item.get("Tags", []), item.get("Description", ""),
            mapped_category,
        ),
        "source": "交通部觀光署開放資料",
        "source_url": item.get("WebsiteURL", ""),
        "map_urls": item.get("MapURLs", []) or [],
        "service_status": service_status,
        "last_updated": item.get("UpdateTime", ""),
        # New enriched fields
        "images": image_list,
        "phones": phone_list,
        "traffic_info": item.get("TrafficInfo", ""),
        "parking_info": item.get("ParkingInfo", ""),
        "website_url": item.get("WebsiteURL", ""),
        "social_media": item.get("SocialMediaURLs", []) or [],
        "attraction_classes": item.get("AttractionClasses", []) or [],
        "is_free": item.get("IsAccessibleForFree"),
        "visit_duration": item.get("VisitDuration"),
        # From FeeList / ServiceTimeList
        "fee_info": fee_info,
        "service_times": service_times_list,
        "suspension_note": suspension_note,
    }


def main():
    # Load existing data
    print(f"Loading existing data from {EXISTING_PATH}")
    with open(EXISTING_PATH, "r", encoding="utf-8") as f:
        existing = json.load(f)

    existing_attractions = existing.get("attractions", [])
    print(f"Existing attractions: {len(existing_attractions)}")

    # Build lookup by ID
    existing_by_id = {}
    for a in existing_attractions:
        aid = a.get("id")
        if aid:
            existing_by_id[aid] = a

    # Load new data
    print(f"Loading new data from {NEW_PATH}")
    with open(NEW_PATH, "r", encoding="utf-8-sig") as f:
        new_data = json.load(f)

    new_attractions = new_data.get("Attractions", [])
    print(f"New attractions: {len(new_attractions)}")

    # Load FeeList and ServiceTimeList as lookups by AttractionID
    fee_lookup = {}
    fee_path = BASE_DIR / "data" / "raw" / "attraction_new" / "AttractionFeeList.json"
    if fee_path.exists():
        with open(fee_path, "r", encoding="utf-8-sig") as f:
            fee_data = json.load(f)
        for item in fee_data.get("AttractionFees", []):
            fee_lookup[item.get("AttractionID")] = item
        print(f"Loaded fee details: {len(fee_lookup)}")

    service_time_lookup = {}
    st_path = BASE_DIR / "data" / "raw" / "attraction_new" / "AttractionServiceTimeList.json"
    if st_path.exists():
        with open(st_path, "r", encoding="utf-8-sig") as f:
            st_data = json.load(f)
        for item in st_data.get("AttractionServiceTimes", []):
            service_time_lookup[item.get("AttractionID")] = item
        print(f"Loaded service time details: {len(service_time_lookup)}")

    # Convert new data
    converted = [
        convert_attraction(it, fee_lookup, service_time_lookup)
        for it in new_attractions
    ]
    converted_by_id = {c["id"]: c for c in converted if c.get("id")}

    # Merge: existing entries enriched with new data, plus new-only entries
    merged = []
    new_only_count = 0
    enriched_count = 0

    for aid, existing_attr in existing_by_id.items():
        if aid in converted_by_id:
            # Enrich existing with new fields
            new_attr = converted_by_id[aid]
            merged_attr = existing_attr.copy()
            merged_attr.update({
                "images": new_attr.get("images", []),
                "phones": new_attr.get("phones", []),
                "traffic_info": new_attr.get("traffic_info", ""),
                "parking_info": new_attr.get("parking_info", ""),
                "website_url": new_attr.get("website_url", ""),
                "social_media": new_attr.get("social_media", []),
                "attraction_classes": new_attr.get("attraction_classes", []),
                "is_free": new_attr.get("is_free"),
                "visit_duration": new_attr.get("visit_duration"),
                # Use new data's category if existing was empty/default
                "category": new_attr.get("category", existing_attr.get("category", DEFAULT_CATEGORY)),
                # Use new data's address/phones if more complete
                "address": new_attr.get("address", existing_attr.get("address", "")),
                "last_updated": new_attr.get("last_updated", existing_attr.get("last_updated", "")),
                # New fields derived from raw data (not hardcoded defaults)
                "family_suitability": _normalize_family_suitability(
                    new_attr.get("family_suitability", existing_attr.get("family_suitability", "unknown"))
                ),
                "indoor_outdoor": new_attr.get("indoor_outdoor", existing_attr.get("indoor_outdoor", "unknown")),
                "service_status": new_attr.get("service_status", existing_attr.get("service_status")),
                "map_urls": new_attr.get("map_urls", existing_attr.get("map_urls", [])),
                "fee_info": new_attr.get("fee_info", existing_attr.get("fee_info", "")),
                "service_times": new_attr.get("service_times", existing_attr.get("service_times", [])),
                "suspension_note": new_attr.get("suspension_note", existing_attr.get("suspension_note")),
            })
            enriched_count += 1
        else:
            merged_attr = existing_attr.copy()
            merged_attr["family_suitability"] = _normalize_family_suitability(
                _judge_family_suitability(
                    existing_attr.get("tags", []),
                    existing_attr.get("category", ""),
                    existing_attr.get("name", ""),
                )
            )
            merged_attr["indoor_outdoor"] = _judge_indoor_outdoor(
                existing_attr.get("tags", []),
                existing_attr.get("description", ""),
                existing_attr.get("category", ""),
            )
        merged.append(merged_attr)

    # Add new-only attractions
    existing_ids = set(existing_by_id.keys())
    for aid, new_attr in converted_by_id.items():
        if aid not in existing_ids:
            merged.append(new_attr)
            new_only_count += 1

    # Build output
    output = {
        "metadata": {
            "source": "交通部觀光署開放資料 (merged)",
            "total": len(merged),
            "existing_count": len(existing_attractions),
            "new_only_count": new_only_count,
            "enriched_count": enriched_count,
            "last_updated": new_data.get("UpdateTime", ""),
        },
        "attractions": merged,
    }

    # Backup existing
    backup_path = BASE_DIR / "data" / "processed" / "attractions.json.bak"
    if not backup_path.exists():
        import shutil
        shutil.copy2(EXISTING_PATH, backup_path)
        print(f"Backup created: {backup_path}")

    # Write merged data
    with open(OUTPUT_PATH, "w", encoding="utf-8") as f:
        json.dump(output, f, ensure_ascii=False, indent=2)

    print(f"\nMerge complete:")
    print(f"  Total attractions: {len(merged)}")
    print(f"  Enriched from new data: {enriched_count}")
    print(f"  New-only entries: {new_only_count}")
    print(f"  Output: {OUTPUT_PATH}")


if __name__ == "__main__":
    main()
