"""Build Taipei attractions dataset with 27 official categories.

Reads raw AttractionList/ServiceTime/Fee JSON, filters Taipei City,
maps to 27 traditional Chinese categories, outputs processed JSON.
"""

import json
from pathlib import Path
from collections import Counter

BASE_DIR = Path(__file__).resolve().parent.parent
RAW_LIST = BASE_DIR / "data" / "raw" / "AttractionList.json"
RAW_FEE = BASE_DIR / "data" / "raw" / "AttractionFeeList.json"
RAW_ST = BASE_DIR / "data" / "raw" / "AttractionServiceTimeList.json"
OUT_JSON = BASE_DIR / "data" / "processed" / "attractions.json"
OUT_CAT_DESC = BASE_DIR / "data" / "processed" / "category_descriptions.json"

TAIPEI_CITY = "臺北市"

# 官方 27 類別代碼 -> 繁體中文名稱
ATTRACTION_CLASS_MAP = {
    1: "文化類",
    2: "生態類",
    3: "文化資產類",
    4: "宗教廟宇類",
    5: "藝術類",
    6: "商圈商店類",
    7: "國家公園類",
    8: "國家風景區類",
    9: "休閒農業類",
    10: "溫泉類",
    11: "自然風景類",
    12: "遊憩類",
    13: "體育健身類",
    14: "觀光工廠類",
    15: "都會公園類",
    16: "森林遊樂區類",
    17: "平地森林園區類",
    18: "國家自然公園類",
    19: "公園綠地類",
    20: "觀光遊樂業類",
    21: "原住民文化類",
    22: "客家文化類",
    23: "交通場站類",
    24: "水域環境類",
    25: "藝文場館類",
    26: "生態場館類",
    27: "娛樂場館類",
    254: "其他",
}

# 優先級：數字越小優先級越高（文化/人文 > 活動/體驗 > 自然/生態）
CATEGORY_PRIORITY = {
    "文化資產類": 0, "宗教廟宇類": 0, "原住民文化類": 0, "客家文化類": 0,
    "文化類": 1, "藝術類": 1, "觀光工廠類": 1, "藝文場館類": 1,
    "商圈商店類": 2, "休閒農業類": 2, "溫泉類": 2, "遊憩類": 2,
    "體育健身類": 2, "觀光遊樂業類": 2, "娛樂場館類": 2, "交通場站類": 2,
    "生態類": 3, "國家公園類": 3, "國家風景區類": 3, "自然風景類": 3,
    "森林遊樂區類": 3, "平地森林園區類": 3, "國家自然公園類": 3,
    "公園綠地類": 3, "水域環境類": 3, "生態場館類": 3,
    "其他": 99,
}

# 類別語意描述（供向量層使用）
CATEGORY_DESCRIPTIONS = {
    "文化類": "文化 歷史 人文 傳統 藝文 活動 展覽 表演",
    "生態類": "生態 自然生態 保育 棲息地 生物多樣性 自然觀察",
    "文化資產類": "古蹟 歷史建築 文資 國定古蹟 百年歷史 文化遺產 古老建築 保存完好",
    "宗教廟宇類": "廟 寺 宮 祠 教堂 宗教 信仰 參拜 祈福 歷史廟宇",
    "藝術類": "藝術 美術 雕塑 當代藝術 藝術展覽 創作 工藝",
    "商圈商店類": "夜市 商圈 購物 老街 商店街 逛街 小吃 伴手禮",
    "國家公園類": "國家公園 陽明山 墾丁 太魯閣 雪霸 保護區 自然景觀",
    "國家風景區類": "國家風景區 風景區 遊憩區 觀景台 絕景",
    "休閒農業類": "休閒農場 農場 採果 農業體驗 田園 牧場 騎馬",
    "溫泉類": "溫泉 泡湯 冷泉 湯屋 溫泉飯店 露天溫泉 私人湯屋 療癒 放鬆 養生",
    "自然風景類": "自然風景 賞景 觀景台 絕景 山景 海景 日出 日落 雲海",
    "遊憩類": "遊憩 碼頭 河濱公園 親水 腳踏車道 散步 野餐 露營 戶外活動",
    "體育健身類": "體育 運動 健身 游泳池 棒球場 運動中心 體育館 爬山 步道",
    "觀光工廠類": "觀光工廠 工廠參觀 產業觀光 製程體驗 手作 DIY 品牌故事",
    "都會公園類": "都會公園 市民廣場 都市公園 城市綠地 休憩 散步 親子",
    "森林遊樂區類": "森林遊樂區 林場 森林鐵路 蹦蹦車 步道 賞鳥 賞蝶 自然導覽 親子踏青 登山 健行",
    "平地森林園區類": "平地森林 森林公園 樹林 步道 親子 自然教育 觀察",
    "國家自然公園類": "自然公園 保育 自然景觀 生態系統",
    "公園綠地類": "公園 綠地 廣場 植物園 花園 親子 散步 野餐 戶外",
    "觀光遊樂業類": "遊樂園 主題樂園 水上樂園 摩天輪 過山車 親子 娛樂",
    "原住民文化類": "原住民 部落 泰雅 阿美 排灣 原民 文化 體驗 歌舞 織布",
    "客家文化類": "客家 客庄 客家文化 桐花 擂茶 客家菜 古厝 宗祠",
    "交通場站類": "車站 轉運站 碼頭 機場 高鐵站 交通樞紐 候車",
    "水域環境類": "海灘 沙灘 濕地 湖泊 水庫 河口 海岸 親水 觀鯨 賞鳥",
    "藝文場館類": "博物館 美術館 科學館 紀念館 文化中心 圖書館 展演館 展覽 室內 冷氣 親子 教育",
    "生態場館類": "水族館 動物園 鳥園 蝴蝶園 昆蟲館 親子 教育 室內 觀賞",
    "娛樂場館類": "電影院 KTV 電玩 娛樂城 表演場館 秀場 夜生活",
    "其他": "其他 未分類 綜合",
}


def is_taipei(item: dict) -> bool:
    postal = item.get("PostalAddress", {}) or {}
    city = postal.get("City", "")
    return city == TAIPEI_CITY


def map_categories(attraction_classes: list) -> tuple[str, list[str]]:
    """Map numeric codes to (primary_category, all_categories)."""
    if not attraction_classes:
        return "其他", ["其他"]

    mapped = [ATTRACTION_CLASS_MAP.get(c, "其他") for c in attraction_classes if c in ATTRACTION_CLASS_MAP]
    if not mapped:
        return "其他", ["其他"]

    # 去重保持順序
    seen = set()
    unique = []
    for c in mapped:
        if c not in seen:
            seen.add(c)
            unique.append(c)

    # 主分類：優先級最高者
    primary = min(unique, key=lambda x: CATEGORY_PRIORITY.get(x, 99))
    return primary, unique


def convert_attraction(item: dict, fee_lookup: dict, st_lookup: dict) -> dict:
    postal = item.get("PostalAddress", {}) or {}
    images = item.get("Images", []) or []

    image_list = []
    for img in images[:5]:
        if img.get("URL"):
            image_list.append({
                "name": img.get("Name", ""),
                "url": img.get("URL", ""),
                "description": img.get("Description", ""),
            })

    telephones = item.get("Telephones", []) or []
    phone_list = [t.get("Tel", "") for t in telephones if t.get("Tel")]

    aid = item.get("AttractionID", "")
    fee_detail = fee_lookup.get(aid, {})
    st_detail = st_lookup.get(aid, {})

    primary_cat, all_cats = map_categories(item.get("AttractionClasses", []))

    # FeeInfo from FeeList
    fees = fee_detail.get("Fees", []) if fee_detail else []
    if fees:
        fee_parts = []
        for f in fees:
            name = f.get("Name", "")
            price = f.get("Price")
            desc = f.get("Description", "")
            price_str = f"{price}元" if price is not None else "免費"
            fee_parts.append(f"{name}({price_str})" + (f": {desc}" if desc else ""))
        fee_info = "; ".join(fee_parts)
    else:
        fee_info = item.get("FeeInfo", "") or ""

    # Service times from ServiceTimeList
    service_times = st_detail.get("ServiceTimes", []) if st_detail else []
    service_times_list = []
    for st in service_times:
        service_times_list.append({
            "name": st.get("Name", ""),
            "days": ", ".join(st.get("ServiceDays", []) or []),
            "start_time": st.get("StartTime", ""),
            "end_time": st.get("EndTime", ""),
        })

    # Suspension note
    service_status = item.get("ServiceStatus")
    suspension_note = None
    if service_status == 3:
        suspension_note = {
            "reason": "暫停營運",
            "last_updated": item.get("UpdateTime", ""),
            "message": f"此景點目前為暫停營運，資料最後更新於 {item.get('UpdateTime', '')}，建議出發前再次確認。",
        }

    # Tags: 官方 Tags + 類別中文名
    tags = list(item.get("Tags", []) or [])
    tags.extend(all_cats)

    return {
        "id": aid,
        "name": item.get("AttractionName", ""),
        "city": postal.get("City", ""),
        "district": postal.get("Town", ""),
        "category": primary_cat,
        "categories": all_cats,
        "attraction_classes": item.get("AttractionClasses", []) or [],
        "tags": tags,
        "description": item.get("Description", ""),
        "address": postal.get("StreetAddress", ""),
        "latitude": item.get("PositionLat"),
        "longitude": item.get("PositionLon"),
        "source": "交通部觀光署開放資料",
        "source_url": item.get("WebsiteURL", ""),
        "map_urls": item.get("MapURLs", []) or [],
        "service_status": service_status,
        "last_updated": item.get("UpdateTime", ""),
        "images": image_list,
        "phones": phone_list,
        "traffic_info": item.get("TrafficInfo", ""),
        "parking_info": item.get("ParkingInfo", ""),
        "website_url": item.get("WebsiteURL", ""),
        "social_media": item.get("SocialMediaURLs", []) or [],
        "is_free": item.get("IsAccessibleForFree"),
        "visit_duration": item.get("VisitDuration"),
        "fee_info": fee_info,
        "service_times": service_times_list,
        "suspension_note": suspension_note,
    }


def main():
    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)

    # Load lookups
    with open(RAW_FEE, "r", encoding="utf-8-sig") as f:
        fee_data = json.load(f)
    fee_lookup = {item.get("AttractionID"): item for item in fee_data.get("AttractionFees", [])}
    print(f"Loaded fee details: {len(fee_lookup)}")

    with open(RAW_ST, "r", encoding="utf-8-sig") as f:
        st_data = json.load(f)
    st_lookup = {item.get("AttractionID"): item for item in st_data.get("AttractionServiceTimes", [])}
    print(f"Loaded service time details: {len(st_lookup)}")

    # Load and convert
    with open(RAW_LIST, "r", encoding="utf-8-sig") as f:
        raw = json.load(f)

    raw_attractions = raw.get("Attractions", [])
    taipei_items = [it for it in raw_attractions if is_taipei(it)]
    print(f"Total raw: {len(raw_attractions)}, Taipei: {len(taipei_items)}")

    converted = [convert_attraction(it, fee_lookup, st_lookup) for it in taipei_items]

    # Stats
    cat_counter = Counter()
    for a in converted:
        cat_counter[a["category"]] += 1

    print("\nCategory distribution:")
    for cat, cnt in cat_counter.most_common():
        print(f"  {cat}: {cnt}")

    # Output attractions
    output = {
        "metadata": {
            "source": "交通部觀光署開放資料 (Taipei only)",
            "total": len(converted),
            "city": TAIPEI_CITY,
            "last_updated": raw.get("UpdateTime", ""),
            "categories": list(cat_counter.keys()),
        },
        "attractions": converted,
    }

    with open(OUT_JSON, "w", encoding="utf-8") as f:
        json.dump(output, f, ensure_ascii=False, indent=2)
    print(f"\nWritten: {OUT_JSON}")

    # Output category descriptions for vector layer
    with open(OUT_CAT_DESC, "w", encoding="utf-8") as f:
        json.dump(CATEGORY_DESCRIPTIONS, f, ensure_ascii=False, indent=2)
    print(f"Written: {OUT_CAT_DESC}")


if __name__ == "__main__":
    main()