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


def map_category(attraction_classes):
    """Map numeric AttractionClasses to category string."""
    if not attraction_classes:
        return DEFAULT_CATEGORY
    # Return the first matching mapped category, default to sightseeing
    for cls in attraction_classes:
        if cls in ATTRACTION_CLASS_MAP:
            return ATTRACTION_CLASS_MAP[cls]
    return DEFAULT_CATEGORY


def convert_attraction(item):
    """Convert a single new-format attraction to the existing schema."""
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

    return {
        "id": item.get("AttractionID", ""),
        "name": item.get("AttractionName", ""),
        "city": postal.get("City", ""),
        "district": postal.get("Town", ""),
        "category": map_category(item.get("AttractionClasses", [])),
        "tags": item.get("Tags", []) or [],
        "description": item.get("Description", ""),
        "address": postal.get("StreetAddress", ""),
        "latitude": item.get("PositionLat"),
        "longitude": item.get("PositionLon"),
        "family_suitability": "general",
        "indoor_outdoor": "outdoor",
        "source": "交通部觀光署開放資料",
        "source_url": item.get("WebsiteURL", ""),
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

    # Convert new data
    converted = [convert_attraction(it) for it in new_attractions]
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
            })
            enriched_count += 1
        else:
            merged_attr = existing_attr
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
