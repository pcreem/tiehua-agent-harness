import json
import urllib.request
import zipfile
import subprocess
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
DATA = BASE / "data"
PROCESSED = DATA / "processed"
URLS = {
    "Attraction": "https://media.taiwan.net.tw/XMLReleaseAll_public/v2.0/Zh_tw/Attraction-json.zip",
    "Restaurant": "https://media.taiwan.net.tw/XMLReleaseAll_public/v2.0/Zh_tw/Restaurant-json.zip",
    "Event": "https://media.taiwan.net.tw/XMLReleaseAll_public/v2.0/Zh_tw/Event-json.zip",
}

def download_and_extract(name, url):
    zip_path = DATA / f"{name}-json.zip"
    urllib.request.urlretrieve(url, zip_path)
    out_dir = DATA / f"{name}-json"
    out_dir.mkdir(exist_ok=True)
    with zipfile.ZipFile(zip_path) as z:
        z.extractall(out_dir)
    zip_path.unlink(missing_ok=True)
    return out_dir

def main():
    PROCESSED.mkdir(parents=True, exist_ok=True)
    for name, url in URLS.items():
        out_dir = download_and_extract(name, url)
        # Process attractions
        if name == "Attraction":
            import shutil
            src = out_dir / "AttractionList.json"
            # reuse existing processed format by copying raw
            shutil.copy(src, PROCESSED / "attraction_raw.json")
            subprocess.run([sys.executable, str(BASE / "scripts" / "merge_attraction_data.py")], check=False)
        if name == "Restaurant":
            d = json.load(open(out_dir / "RestaurantList.json", encoding="utf-8-sig"))
            rs = [{"name": r["RestaurantName"], "city": r["PostalAddress"].get("City"),
                   "town": r["PostalAddress"].get("Town"), "address": r["PostalAddress"].get("StreetAddress"),
                   "description": r.get("Description"),
                   "phone": (r.get("Telephones") or [{}])[0].get("Tel"),
                   "url": r.get("WebsiteURL")} for r in d["Restaurants"]]
            json.dump({"restaurants": rs}, open(PROCESSED / "restaurants.json", "w", encoding="utf-8"), ensure_ascii=False, indent=2)
        if name == "Event":
            d = json.load(open(out_dir / "EventList.json", encoding="utf-8-sig"))
            es = [{"name": e["EventName"], "city": e["PostalAddress"].get("City"),
                   "town": e["PostalAddress"].get("Town"), "description": e.get("Description"),
                   "start": e.get("StartDateTime"), "end": e.get("EndDateTime"),
                   "url": e.get("WebsiteURL"), "tags": e.get("Tags", [])} for e in d["Events"]]
            json.dump({"events": es}, open(PROCESSED / "events.json", "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print("Update complete")

if __name__ == "__main__":
    main()
