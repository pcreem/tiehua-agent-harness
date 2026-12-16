"""Unified location resolver for geographic context extraction.

Single source of truth for all landmark, city, and district mappings.
Used by agent_core, RAG search, and evaluation modules.

Improvements over the original dictionary matcher:
1. Disambiguation: landmarks can have multiple entries (e.g. 龍山寺 in 台北 and 彰化).
2. Coordinates: lat/lng filled for major landmarks to enable radius search.
3. Region mappings: one region -> multiple cities/counties.
4. Confidence & evidence: confidence score, matched_text, ambiguous flag, alternatives.
"""

from dataclasses import dataclass, field
from typing import Optional, Dict, List, Tuple
from functools import lru_cache


@dataclass(frozen=True)
class LandmarkEntry:
    """單一地標條目（支援同名地標在不同縣市的情況）."""
    city: str           # short name: 台北、新北、台中...
    district: str
    lat: Optional[float] = None
    lng: Optional[float] = None
    category: Optional[str] = None
    source: str = "manual"


@dataclass(frozen=True)
class GeoContext:
    """Resolved geographic context from a query."""
    city: Optional[str] = None           # Normalized short name: 台北、新北...
    district: Optional[str] = None
    neighborhood: Optional[str] = None
    landmark: Optional[str] = None
    lat: Optional[float] = None
    lng: Optional[float] = None
    region: Optional[str] = None
    candidate_cities: Tuple[str, ...] = ()
    source: str = "unknown"
    confidence: float = 0.0
    matched_text: Optional[str] = None
    ambiguous: bool = False
    alternatives: Tuple[str, ...] = ()

    def to_legacy(self) -> "GeoContext":
        """Return a backward-compatible view (city as str, no new fields)."""
        return self


class LocationResolver:
    """Centralized location resolution service.
    
    All modules (agent_core, rag_search, evaluation) should use this
    instead of maintaining their own landmark/city mappings.
    """
    
    # ============================================================
    # Landmark -> (city_short, district) mapping
    # city_short: "台北", "新北", "台中", "台南", "高雄", "桃園", "新竹", etc.
    # ============================================================
    LANDMARKS: Dict[str, List[LandmarkEntry]] = {
        # 台北市主要地標
        "國家圖書館": [LandmarkEntry(city="台北", district="中正區")],
        "国家图书馆": [LandmarkEntry(city="台北", district="中正區")],
        "總統府": [LandmarkEntry(city="台北", district="中正區")],
        "总统府": [LandmarkEntry(city="台北", district="中正區")],
        "中正紀念堂": [LandmarkEntry(city="台北", district="中正區")],
        "國立歷史博物館": [LandmarkEntry(city="台北", district="中正區")],
        "二二八和平公園": [LandmarkEntry(city="台北", district="中正區")],
        "台北101": [LandmarkEntry(city="台北", district="信義區")],
        "象山": [LandmarkEntry(city="台北", district="信義區")],
        "西門町": [LandmarkEntry(city="台北", district="萬華區")],
        "龍山寺": [LandmarkEntry(city="台北", district="萬華區")],
        "北投溫泉": [LandmarkEntry(city="台北", district="北投區")],
        "陽明山": [LandmarkEntry(city="台北", district="士林區")],
        "故宮博物院": [LandmarkEntry(city="台北", district="士林區")],
        "士林夜市": [LandmarkEntry(city="台北", district="士林區")],
        "大稻埕": [LandmarkEntry(city="台北", district="大同區")],
        "迪化街": [LandmarkEntry(city="台北", district="大同區")],
        "寧夏夜市": [LandmarkEntry(city="台北", district="大同區")],
        "東區": [LandmarkEntry(city="台北", district="大安區")],
        "信義商圈": [LandmarkEntry(city="台北", district="信義區")],
        "松山機場": [LandmarkEntry(city="台北", district="松山區")],
        "圓山": [LandmarkEntry(city="台北", district="中山區")],
        "華山1914": [LandmarkEntry(city="台北", district="中正區")],
        "松山文創園區": [LandmarkEntry(city="台北", district="信義區")],
        "台北車站": [LandmarkEntry(city="台北", district="中正區")],
        "西門紅樓": [LandmarkEntry(city="台北", district="萬華區")],
        "艋舺龍山寺": [LandmarkEntry(city="台北", district="萬華區")],
        "保安宮": [LandmarkEntry(city="台北", district="大同區")],
        "行天宮": [LandmarkEntry(city="台北", district="中山區")],
        "國父紀念館": [LandmarkEntry(city="台北", district="信義區")],
        "四四南村": [LandmarkEntry(city="台北", district="信義區")],
        "象山步道": [LandmarkEntry(city="台北", district="信義區")],
        "大安森林公園": [LandmarkEntry(city="台北", district="大安區")],
        "青年公園": [LandmarkEntry(city="台北", district="中正區")],
        "中山堂": [LandmarkEntry(city="台北", district="中正區")],
        "北門": [LandmarkEntry(city="台北", district="中正區")],
        "小巨蛋": [LandmarkEntry(city="台北", district="松山區")],
        "台北流行音樂中心": [LandmarkEntry(city="台北", district="南港區")],
        "南港展覽館": [LandmarkEntry(city="台北", district="南港區")],
        "內湖科技園區": [LandmarkEntry(city="台北", district="內湖區")],
        "碧湖公園": [LandmarkEntry(city="台北", district="內湖區")],
        "大直": [LandmarkEntry(city="台北", district="中山區")],
        "美麗華百樂園": [LandmarkEntry(city="台北", district="中山區")],
        "台北兒童新樂園": [LandmarkEntry(city="台北", district="士林區")],
        "天母": [LandmarkEntry(city="台北", district="士林區")],
        "劍潭": [LandmarkEntry(city="台北", district="士林區")],
        "芝山岩": [LandmarkEntry(city="台北", district="士林區")],
        "北投公園": [LandmarkEntry(city="台北", district="北投區")],
        "地熱谷": [LandmarkEntry(city="台北", district="北投區")],
        "梅庭": [LandmarkEntry(city="台北", district="北投區")],
        "草山行館": [LandmarkEntry(city="台北", district="北投區")],
        "陽明書屋": [LandmarkEntry(city="台北", district="士林區")],
        "林安泰古厝": [LandmarkEntry(city="台北", district="松山區")],
        "松山菸廠": [LandmarkEntry(city="台北", district="信義區")],
        "西門町": [LandmarkEntry(city="台北", district="萬華區")],
        "峨嵋街": [LandmarkEntry(city="台北", district="中正區")],
        "青島東路": [LandmarkEntry(city="台北", district="中正區")],
        "羅斯福路": [LandmarkEntry(city="台北", district="中正區")],
        "古亭": [LandmarkEntry(city="台北", district="大安區")],
        "公館": [LandmarkEntry(city="台北", district="大安區")],
        "台大": [LandmarkEntry(city="台北", district="大安區")],
        "師大": [LandmarkEntry(city="台北", district="大安區")],
        "政大": [LandmarkEntry(city="台北", district="文山區")],
        "中研院": [LandmarkEntry(city="台北", district="南港區")],
        "學研": [LandmarkEntry(city="台北", district="南港區")],
        "南港軟體園區": [LandmarkEntry(city="台北", district="南港區")],
        "五分埔": [LandmarkEntry(city="台北", district="信義區")],
        "永康街": [LandmarkEntry(city="台北", district="大安區")],
        "阜杭豆漿": [LandmarkEntry(city="台北", district="中正區")],
        "冰讚": [LandmarkEntry(city="台北", district="大安區")],
        "思慕昔": [LandmarkEntry(city="台北", district="大安區")],
        "鼎泰豐": [LandmarkEntry(city="台北", district="信義區")],
        "阿宗麵線": [LandmarkEntry(city="台北", district="西門町")],
        "豪大大雞排": [LandmarkEntry(city="台北", district="士林夜市")],
        "士林大餅": [LandmarkEntry(city="台北", district="士林夜市")],
        
        # 新北市主要地標
        "淡水老街": [LandmarkEntry(city="新北", district="淡水區")],
        "漁人碼頭": [LandmarkEntry(city="新北", district="淡水區")],
        "紅毛城": [LandmarkEntry(city="新北", district="淡水區")],
        "聖約翰大學": [LandmarkEntry(city="新北", district="淡水區")],
        "真理大學": [LandmarkEntry(city="新北", district="淡水區")],
        "淡江大學": [LandmarkEntry(city="新北", district="淡水區")],
        "九份老街": [LandmarkEntry(city="新北", district="瑞芳區")],
        "金瓜石": [LandmarkEntry(city="新北", district="瑞芳區")],
        "水湳洞": [LandmarkEntry(city="新北", district="瑞芳區")],
        "黃金博物館": [LandmarkEntry(city="新北", district="瑞芳區")],
        "黃金瀑布": [LandmarkEntry(city="新北", district="瑞芳區")],
        "陰陽海": [LandmarkEntry(city="新北", district="瑞芳區")],
        "十分瀑布": [LandmarkEntry(city="新北", district="平溪區")],
        "十分老街": [LandmarkEntry(city="新北", district="平溪區")],
        "平溪": [LandmarkEntry(city="新北", district="平溪區")],
        "天燈": [LandmarkEntry(city="新北", district="平溪區")],
        "猴硐": [LandmarkEntry(city="新北", district="瑞芳區")],
        "猴硐貓村": [LandmarkEntry(city="新北", district="瑞芳區")],
        "野柳地質公園": [LandmarkEntry(city="新北", district="萬里區")],
        "野柳": [LandmarkEntry(city="新北", district="萬里區")],
        "女王頭": [LandmarkEntry(city="新北", district="萬里區")],
        "鴨母寮": [LandmarkEntry(city="新北", district="萬里區")],
        "基隆河": [LandmarkEntry(city="新北", district="板橋區")],
        "板橋車站": [LandmarkEntry(city="新北", district="板橋區")],
        "新板特區": [LandmarkEntry(city="新北", district="板橋區")],
        "江子翠": [LandmarkEntry(city="新北", district="板橋區")],
        "林口": [LandmarkEntry(city="新北", district="林口區")],
        "林口長庚": [LandmarkEntry(city="新北", district="林口區")],
        "桃園機場": [LandmarkEntry(city="桃園", district="大園區")],  # 實際在桃園市
        "三峽老街": [LandmarkEntry(city="新北", district="三峽區")],
        "鶯歌陶瓷老街": [LandmarkEntry(city="新北", district="鶯歌區")],
        "鶯歌": [LandmarkEntry(city="新北", district="鶯歌區")],
        "三重": [LandmarkEntry(city="新北", district="三重區")],
        "蘆洲": [LandmarkEntry(city="新北", district="蘆洲區")],
        "五股": [LandmarkEntry(city="新北", district="五股區")],
        "泰山": [LandmarkEntry(city="新北", district="泰山區")],
        "新莊": [LandmarkEntry(city="新北", district="新莊區")],
        "中和": [LandmarkEntry(city="新北", district="中和區")],
        "永和": [LandmarkEntry(city="新北", district="永和區")],
        "土城": [LandmarkEntry(city="新北", district="土城區")],
        "樹林": [LandmarkEntry(city="新北", district="樹林區")],
        "鶯歌": [LandmarkEntry(city="新北", district="鶯歌區")],
        "三峽": [LandmarkEntry(city="新北", district="三峽區")],
        "瑞芳": [LandmarkEntry(city="新北", district="瑞芳區")],
        "平溪": [LandmarkEntry(city="新北", district="平溪區")],
        "雙溪": [LandmarkEntry(city="新北", district="雙溪區")],
        "貢寮": [LandmarkEntry(city="新北", district="貢寮區")],
        "石門": [LandmarkEntry(city="新北", district="石門區")],
        "三芝": [LandmarkEntry(city="新北", district="三芝區")],
        "淡水": [LandmarkEntry(city="新北", district="淡水區")],
        "八里": [LandmarkEntry(city="新北", district="八里區")],
        "萬里": [LandmarkEntry(city="新北", district="萬里區")],
        "金山": [LandmarkEntry(city="新北", district="金山區")],
        "烏來": [LandmarkEntry(city="新北", district="烏來區")],
        "坪林": [LandmarkEntry(city="新北", district="坪林區")],
        "石碇": [LandmarkEntry(city="新北", district="石碇區")],
        "深坑": [LandmarkEntry(city="新北", district="深坑區")],
        "新店": [LandmarkEntry(city="新北", district="新店區")],
        "安坑": [LandmarkEntry(city="新北", district="新店區")],
        "青潭": [LandmarkEntry(city="新北", district="新店區")],
        "小碧潭": [LandmarkEntry(city="新北", district="新店區")],
        "景美": [LandmarkEntry(city="新北", district="新店區")],
        "碧潭": [LandmarkEntry(city="新北", district="新店區")],
        "苦苓腳": [LandmarkEntry(city="新北", district="新店區")],
        
        # 桃園市主要地標
        "桃園車站": [LandmarkEntry(city="桃園", district="桃園區")],
        "中壢車站": [LandmarkEntry(city="桃園", district="中壢區")],
        "大溪老街": [LandmarkEntry(city="桃園", district="大溪區")],
        "拉拉山": [LandmarkEntry(city="桃園", district="復興區")],
        "小烏來": [LandmarkEntry(city="桃園", district="復興區")],
        "石門水庫": [LandmarkEntry(city="桃園", district="大溪區")],
        "大漢溪": [LandmarkEntry(city="桃園", district="桃園區")],
        "南崁": [LandmarkEntry(city="桃園", district="蘆竹區")],
        "航空城": [LandmarkEntry(city="桃園", district="大園區")],
        "大園": [LandmarkEntry(city="桃園", district="大園區")],
        "觀音": [LandmarkEntry(city="桃園", district="觀音區")],
        "新屋": [LandmarkEntry(city="桃園", district="新屋區")],
        "楊梅": [LandmarkEntry(city="桃園", district="楊梅區")],
        "龍潭": [LandmarkEntry(city="桃園", district="龍潭區")],
        "大園": [LandmarkEntry(city="桃園", district="大園區")],
        "龜山": [LandmarkEntry(city="桃園", district="龜山區")],
        "八德": [LandmarkEntry(city="桃園", district="八德區")],
        "蘆竹": [LandmarkEntry(city="桃園", district="蘆竹區")],
        "平鎮": [LandmarkEntry(city="桃園", district="平鎮區")],
        "楊梅": [LandmarkEntry(city="桃園", district="楊梅區")],
        "新屋": [LandmarkEntry(city="桃園", district="新屋區")],
        "觀音": [LandmarkEntry(city="桃園", district="觀音區")],
        "復興": [LandmarkEntry(city="桃園", district="復興區")],
        
        # 新竹市/縣主要地標
        "新竹車站": [LandmarkEntry(city="新竹", district="東區")],
        "新竹科學園區": [LandmarkEntry(city="新竹", district="東區")],
        "清大": [LandmarkEntry(city="新竹", district="東區")],
        "交大": [LandmarkEntry(city="新竹", district="東區")],
        "玻璃工藝博物館": [LandmarkEntry(city="新竹", district="東區")],
        "香山": [LandmarkEntry(city="新竹", district="北區")],
        "南寮漁港": [LandmarkEntry(city="新竹", district="北區")],
        "十八尖山": [LandmarkEntry(city="新竹", district="北區")],
        "青青草原": [LandmarkEntry(city="新竹", district="北區")],
        "竹北": [LandmarkEntry(city="新竹", district="竹北市")],
        "湖口": [LandmarkEntry(city="新竹", district="湖口鄉")],
        "新埔": [LandmarkEntry(city="新竹", district="新埔鎮")],
        "關西": [LandmarkEntry(city="新竹", district="關西鎮")],
        "芎林": [LandmarkEntry(city="新竹", district="芎林鄉")],
        "橫山": [LandmarkEntry(city="新竹", district="橫山鄉")],
        "北埔": [LandmarkEntry(city="新竹", district="北埔鄉")],
        "峨眉": [LandmarkEntry(city="新竹", district="峨眉鄉")],
        "寶山": [LandmarkEntry(city="新竹", district="寶山鄉")],
        "五峰": [LandmarkEntry(city="新竹", district="五峰鄉")],
        "尖石": [LandmarkEntry(city="新竹", district="尖石鄉")],
        "竹東": [LandmarkEntry(city="新竹", district="竹東鎮")],
        "五峰": [LandmarkEntry(city="新竹", district="五峰鄉")],
        
        # 苗栗縣主要地標
        "苗栗車站": [LandmarkEntry(city="苗栗", district="苗栗市")],
        "飛牛牧場": [LandmarkEntry(city="苗栗", district="通霄鎮")],
        "大湖草莓": [LandmarkEntry(city="苗栗", district="大湖鄉")],
        "南庄老街": [LandmarkEntry(city="苗栗", district="南庄鄉")],
        "獅潭": [LandmarkEntry(city="苗栗", district="獅潭鄉")],
        "造橋": [LandmarkEntry(city="苗栗", district="造橋鄉")],
        "三義": [LandmarkEntry(city="苗栗", district="三義鄉")],
        "木雕": [LandmarkEntry(city="苗栗", district="三義鄉")],
        "西湖": [LandmarkEntry(city="苗栗", district="西湖鄉")],
        "公館": [LandmarkEntry(city="苗栗", district="公館鄉")],
        "銅鑼": [LandmarkEntry(city="苗栗", district="銅鑼鄉")],
        "頭份": [LandmarkEntry(city="苗栗", district="頭份市")],
        "後龍": [LandmarkEntry(city="苗栗", district="後龍鎮")],
        "通霄": [LandmarkEntry(city="苗栗", district="通霄鎮")],
        "苑裡": [LandmarkEntry(city="苗栗", district="苑裡鎮")],
        "卓蘭": [LandmarkEntry(city="苗栗", district="卓蘭鎮")],
        "大湖": [LandmarkEntry(city="苗栗", district="大湖鄉")],
        "泰安": [LandmarkEntry(city="苗栗", district="泰安鄉")],
        
        # 台中市主要地標
        "台中車站": [LandmarkEntry(city="台中", district="中區")],
        "台中公園": [LandmarkEntry(city="台中", district="中區")],
        "柳川": [LandmarkEntry(city="台中", district="中區")],
        "綠川": [LandmarkEntry(city="台中", district="中區")],
        "國立台灣美術館": [LandmarkEntry(city="台中", district="西區")],
        "一中商圈": [LandmarkEntry(city="台中", district="中區")],
        "逢甲商圈": [LandmarkEntry(city="台中", district="西屯區")],
        "逢甲大學": [LandmarkEntry(city="台中", district="西屯區")],
        "東海大學": [LandmarkEntry(city="台中", district="西屯區")],
        "靜宜大學": [LandmarkEntry(city="台中", district="沙鹿區")],
        "高美濕地": [LandmarkEntry(city="台中", district="清水區")],
        "大甲媽祖": [LandmarkEntry(city="台中", district="大甲區")],
        "大甲鎮瀾宮": [LandmarkEntry(city="台中", district="大甲區")],
        "梧棲漁港": [LandmarkEntry(city="台中", district="梧棲區")],
        "高鐵台中站": [LandmarkEntry(city="台中", district="烏日區")],
        "高鐵特區": [LandmarkEntry(city="台中", district="烏日區")],
        "彩虹眷村": [LandmarkEntry(city="台中", district="南屯區")],
        "春社": [LandmarkEntry(city="台中", district="南屯區")],
        "大坑": [LandmarkEntry(city="台中", district="北屯區")],
        "太平": [LandmarkEntry(city="台中", district="太平區")],
        "大里": [LandmarkEntry(city="台中", district="大里區")],
        "霧峰": [LandmarkEntry(city="台中", district="霧峰區")],
        "豐原": [LandmarkEntry(city="台中", district="豐原區")],
        "后里": [LandmarkEntry(city="台中", district="后里區")],
        "石岡": [LandmarkEntry(city="台中", district="石岡區")],
        "東勢": [LandmarkEntry(city="台中", district="東勢區")],
        "和平": [LandmarkEntry(city="台中", district="和平區")],
        "新社": [LandmarkEntry(city="台中", district="新社區")],
        "潭子": [LandmarkEntry(city="台中", district="潭子區")],
        "大雅": [LandmarkEntry(city="台中", district="大雅區")],
        "神岡": [LandmarkEntry(city="台中", district="神岡區")],
        "大肚": [LandmarkEntry(city="台中", district="大肚區")],
        "沙鹿": [LandmarkEntry(city="台中", district="沙鹿區")],
        "龍井": [LandmarkEntry(city="台中", district="龍井區")],
        "梧棲": [LandmarkEntry(city="台中", district="梧棲區")],
        "清水": [LandmarkEntry(city="台中", district="清水區")],
        "大甲": [LandmarkEntry(city="台中", district="大甲區")],
        "外埔": [LandmarkEntry(city="台中", district="外埔區")],
        "大安": [LandmarkEntry(city="台中", district="大安區")],
        
        # 彰化縣主要地標
        "彰化車站": [LandmarkEntry(city="彰化", district="彰化市")],
        "八卦山": [LandmarkEntry(city="彰化", district="彰化市")],
        "鹿港老街": [LandmarkEntry(city="彰化", district="鹿港鎮")],
        "龍山寺": [LandmarkEntry(city="彰化", district="鹿港鎮")],
        "天后宮": [LandmarkEntry(city="彰化", district="鹿港鎮")],
        "彰化扇形車庫": [LandmarkEntry(city="彰化", district="彰化市")],
        "員林": [LandmarkEntry(city="彰化", district="員林市")],
        "溪湖": [LandmarkEntry(city="彰化", district="溪湖鎮")],
        "二林": [LandmarkEntry(city="彰化", district="二林鎮")],
        "北斗": [LandmarkEntry(city="彰化", district="北斗鎮")],
        "田中": [LandmarkEntry(city="彰化", district="田中鎮")],
        "社頭": [LandmarkEntry(city="彰化", district="社頭鄉")],
        "二水": [LandmarkEntry(city="彰化", district="二水鄉")],
        "田尾": [LandmarkEntry(city="彰化", district="田尾鄉")],
        "埤頭": [LandmarkEntry(city="彰化", district="埤頭鄉")],
        "芳苑": [LandmarkEntry(city="彰化", district="芳苑鄉")],
        "大城": [LandmarkEntry(city="彰化", district="大城鄉")],
        "竹塘": [LandmarkEntry(city="彰化", district="竹塘鄉")],
        "溪州": [LandmarkEntry(city="彰化", district="溪州鄉")],
        "福興": [LandmarkEntry(city="彰化", district="福興鄉")],
        "秀水": [LandmarkEntry(city="彰化", district="秀水鄉")],
        "花壇": [LandmarkEntry(city="彰化", district="花壇鄉")],
        "芬園": [LandmarkEntry(city="彰化", district="芬園鄉")],
        "埔心": [LandmarkEntry(city="彰化", district="埔心鄉")],
        "埔鹽": [LandmarkEntry(city="彰化", district="埔鹽鄉")],
        "永靖": [LandmarkEntry(city="彰化", district="永靖鄉")],
        "伸港": [LandmarkEntry(city="彰化", district="伸港鄉")],
        "線西": [LandmarkEntry(city="彰化", district="線西鄉")],
        "和美": [LandmarkEntry(city="彰化", district="和美鎮")],
        
        # 南投縣主要地標
        "日月潭": [LandmarkEntry(city="南投", district="魚池鄉")],
        "玄光寺": [LandmarkEntry(city="南投", district="魚池鄉")],
        "伊達邵": [LandmarkEntry(city="南投", district="魚池鄉")],
        "向山遊客中心": [LandmarkEntry(city="南投", district="魚池鄉")],
        "環湖自行車道": [LandmarkEntry(city="南投", district="魚池鄉")],
        "九族文化村": [LandmarkEntry(city="南投", district="魚池鄉")],
        "清境農場": [LandmarkEntry(city="南投", district="仁愛鄉")],
        "松鶴農場": [LandmarkEntry(city="南投", district="仁愛鄉")],
        "合歡山": [LandmarkEntry(city="南投", district="仁愛鄉")],
        "武嶺": [LandmarkEntry(city="南投", district="仁愛鄉")],
        "杉林溪": [LandmarkEntry(city="南投", district="信義鄉")],
        "溪頭": [LandmarkEntry(city="南投", district="鹿谷鄉")],
        "鳳凰谷": [LandmarkEntry(city="南投", district="鹿谷鄉")],
        "集集": [LandmarkEntry(city="南投", district="集集鎮")],
        "車埕": [LandmarkEntry(city="南投", district="集集鎮")],
        "水里": [LandmarkEntry(city="南投", district="水里鄉")],
        "信義": [LandmarkEntry(city="南投", district="信義鄉")],
        "仁愛": [LandmarkEntry(city="南投", district="仁愛鄉")],
        "國姓": [LandmarkEntry(city="南投", district="國姓鄉")],
        "中寮": [LandmarkEntry(city="南投", district="中寮鄉")],
        "草屯": [LandmarkEntry(city="南投", district="草屯鎮")],
        "名間": [LandmarkEntry(city="南投", district="名間鄉")],
        "竹山": [LandmarkEntry(city="南投", district="竹山鎮")],
        "林內": [LandmarkEntry(city="南投", district="林內鄉")],
        "鹿谷": [LandmarkEntry(city="南投", district="鹿谷鄉")],
        
        # 雲林縣主要地標
        "斗六": [LandmarkEntry(city="雲林", district="斗六市")],
        "北港朝天宮": [LandmarkEntry(city="雲林", district="北港鎮")],
        "北港": [LandmarkEntry(city="雲林", district="北港鎮")],
        "西螺": [LandmarkEntry(city="雲林", district="西螺鎮")],
        "西螺大橋": [LandmarkEntry(city="雲林", district="西螺鎮")],
        "虎尾": [LandmarkEntry(city="雲林", district="虎尾鎮")],
        "土庫": [LandmarkEntry(city="雲林", district="土庫鎮")],
        "褒忠": [LandmarkEntry(city="雲林", district="褒忠鄉")],
        "東勢": [LandmarkEntry(city="雲林", district="東勢鄉")],
        "台西": [LandmarkEntry(city="雲林", district="台西鄉")],
        "崙背": [LandmarkEntry(city="雲林", district="崙背鄉")],
        "麥寮": [LandmarkEntry(city="雲林", district="麥寮鄉")],
        "大埤": [LandmarkEntry(city="雲林", district="大埤鄉")],
        "二崙": [LandmarkEntry(city="雲林", district="二崙鄉")],
        "元長": [LandmarkEntry(city="雲林", district="元長鄉")],
        "口湖": [LandmarkEntry(city="雲林", district="口湖鄉")],
        "水林": [LandmarkEntry(city="雲林", district="水林鄉")],
        "古坑": [LandmarkEntry(city="雲林", district="古坑鄉")],
        "林內": [LandmarkEntry(city="雲林", district="林內鄉")],
        
        # 嘉義市/縣主要地標
        "嘉義車站": [LandmarkEntry(city="嘉義", district="東區")],
        "阿里山": [LandmarkEntry(city="嘉義", district="阿里山鄉")],
        "阿里山森林鐵路": [LandmarkEntry(city="嘉義", district="阿里山鄉")],
        "祝山": [LandmarkEntry(city="嘉義", district="阿里山鄉")],
        "姊妹潭": [LandmarkEntry(city="嘉義", district="阿里山鄉")],
        "塔山": [LandmarkEntry(city="嘉義", district="阿里山鄉")],
        "受鎮宮": [LandmarkEntry(city="嘉義", district="阿里山鄉")],
        "奮起湖": [LandmarkEntry(city="嘉義", district="竹崎鄉")],
        "竹崎": [LandmarkEntry(city="嘉義", district="竹崎鄉")],
        "梅山": [LandmarkEntry(city="嘉義", district="梅山鄉")],
        "大埔": [LandmarkEntry(city="嘉義", district="大埔鄉")],
        "阿里山公路": [LandmarkEntry(city="嘉義", district="阿里山鄉")],
        "嘉義公園": [LandmarkEntry(city="嘉義", district="東區")],
        "射日塔": [LandmarkEntry(city="嘉義", district="東區")],
        "蘭潭": [LandmarkEntry(city="嘉義", district="東區")],
        "民雄": [LandmarkEntry(city="嘉義", district="民雄鄉")],
        "故宮南院": [LandmarkEntry(city="嘉義", district="太保市")],
        "太保": [LandmarkEntry(city="嘉義", district="太保市")],
        "朴子": [LandmarkEntry(city="嘉義", district="朴子市")],
        "六腳": [LandmarkEntry(city="嘉義", district="六腳鄉")],
        "新港": [LandmarkEntry(city="嘉義", district="新港鄉")],
        "東石": [LandmarkEntry(city="嘉義", district="東石鄉")],
        "布袋": [LandmarkEntry(city="嘉義", district="布袋鎮")],
        "義竹": [LandmarkEntry(city="嘉義", district="義竹鄉")],
        "鹿草": [LandmarkEntry(city="嘉義", district="鹿草鄉")],
        "太保": [LandmarkEntry(city="嘉義", district="太保市")],
        "中埔": [LandmarkEntry(city="嘉義", district="中埔鄉")],
        "大林": [LandmarkEntry(city="嘉義", district="大林鎮")],
        "溪口": [LandmarkEntry(city="嘉義", district="溪口鄉")],
        "番路": [LandmarkEntry(city="嘉義", district="番路鄉")],
        "大埔": [LandmarkEntry(city="嘉義", district="大埔鄉")],
        "阿里山": [LandmarkEntry(city="嘉義", district="阿里山鄉")],
        
        # 台南市主要地標
        "台南車站": [LandmarkEntry(city="台南", district="東區")],
        "安平古堡": [LandmarkEntry(city="台南", district="安平區")],
        "億載金城": [LandmarkEntry(city="台南", district="安平區")],
        "安平樹屋": [LandmarkEntry(city="台南", district="安平區")],
        "安平老街": [LandmarkEntry(city="台南", district="安平區")],
        "赤崁樓": [LandmarkEntry(city="台南", district="中西區")],
        "孔子廟": [LandmarkEntry(city="台南", district="中西區")],
        "祀典武廟": [LandmarkEntry(city="台南", district="中西區")],
        "大天后宮": [LandmarkEntry(city="台南", district="中西區")],
        "開基凌霄寶殿": [LandmarkEntry(city="台南", district="中西區")],
        "神農街": [LandmarkEntry(city="台南", district="中西區")],
        "海安路藝術街": [LandmarkEntry(city="台南", district="中西區")],
        "國立台灣文學館": [LandmarkEntry(city="台南", district="中西區")],
        "台南公園": [LandmarkEntry(city="台南", district="北區")],
        "小北百貨": [LandmarkEntry(city="台南", district="北區")],
        "大億麗緻": [LandmarkEntry(city="台南", district="東區")],
        "花園夜市": [LandmarkEntry(city="台南", district="東區")],
        "大東夜市": [LandmarkEntry(city="台南", district="東區")],
        "六合夜市": [LandmarkEntry(city="台南", district="中西區")],
        "小北夜市": [LandmarkEntry(city="台南", district="北區")],
        "永康": [LandmarkEntry(city="台南", district="永康區")],
        "鹽水": [LandmarkEntry(city="台南", district="鹽水區")],
        "鹽水蜂炮": [LandmarkEntry(city="台南", district="鹽水區")],
        "學甲": [LandmarkEntry(city="台南", district="學甲區")],
        "佳里": [LandmarkEntry(city="台南", district="佳里區")],
        "西港": [LandmarkEntry(city="台南", district="西港區")],
        "七股": [LandmarkEntry(city="台南", district="七股區")],
        "將軍": [LandmarkEntry(city="台南", district="將軍區")],
        "北門": [LandmarkEntry(city="台南", district="北門區")],
        "新營": [LandmarkEntry(city="台南", district="新營區")],
        "後壁": [LandmarkEntry(city="台南", district="後壁區")],
        "白河": [LandmarkEntry(city="台南", district="白河區")],
        "東山": [LandmarkEntry(city="台南", district="東山區")],
        "六甲": [LandmarkEntry(city="台南", district="六甲區")],
        "下營": [LandmarkEntry(city="台南", district="下營區")],
        "柳營": [LandmarkEntry(city="台南", district="柳營區")],
        "鹽水": [LandmarkEntry(city="台南", district="鹽水區")],
        "善化": [LandmarkEntry(city="台南", district="善化區")],
        "大內": [LandmarkEntry(city="台南", district="大內區")],
        "山上": [LandmarkEntry(city="台南", district="山上區")],
        "新市": [LandmarkEntry(city="台南", district="新市區")],
        "安定": [LandmarkEntry(city="台南", district="安定區")],
        
        # 高雄市主要地標
        "高雄車站": [LandmarkEntry(city="高雄", district="三民區")],
        "高雄港": [LandmarkEntry(city="高雄", district="鼓山區")],
        "駁二藝術特區": [LandmarkEntry(city="高雄", district="鹽埕區")],
        "哈瑪星": [LandmarkEntry(city="高雄", district="鼓山區")],
        "壽山": [LandmarkEntry(city="高雄", district="鼓山區")],
        "西子灣": [LandmarkEntry(city="高雄", district="鼓山區")],
        "英國領事館": [LandmarkEntry(city="高雄", district="鼓山區")],
        "打狗領事館": [LandmarkEntry(city="高雄", district="鼓山區")],
        "六合夜市": [LandmarkEntry(city="高雄", district="新興區")],
        "瑞豐夜市": [LandmarkEntry(city="高雄", district="左營區")],
        "蓮池潭": [LandmarkEntry(city="高雄", district="左營區")],
        "龍虎塔": [LandmarkEntry(city="高雄", district="左營區")],
        "春秋閣": [LandmarkEntry(city="高雄", district="左營區")],
        "舊城城牆": [LandmarkEntry(city="高雄", district="左營區")],
        "高雄孔子廟": [LandmarkEntry(city="高雄", district="左營區")],
        "高雄巨蛋": [LandmarkEntry(city="高雄", district="左營區")],
        "漢神百貨": [LandmarkEntry(city="高雄", district="前金區")],
        "新崛江百貨": [LandmarkEntry(city="高雄", district="前金區")],
        "夢時代": [LandmarkEntry(city="高雄", district="前鎮區")],
        "Costco": [LandmarkEntry(city="高雄", district="前鎮區")],
        "IKEA": [LandmarkEntry(city="高雄", district="前鎮區")],
        "愛河": [LandmarkEntry(city="高雄", district="前金區")],
        "真愛碼頭": [LandmarkEntry(city="高雄", district="前鎮區")],
        "輕軌": [LandmarkEntry(city="高雄", district="前鎮區")],
        "Cijin": [LandmarkEntry(city="高雄", district="旗津區")],
        "旗津": [LandmarkEntry(city="高雄", district="旗津區")],
        "旗山": [LandmarkEntry(city="高雄", district="旗山區")],
        "美濃": [LandmarkEntry(city="高雄", district="美濃區")],
        "茂林": [LandmarkEntry(city="高雄", district="茂林區")],
        "六龜": [LandmarkEntry(city="高雄", district="六龜區")],
        "甲仙": [LandmarkEntry(city="高雄", district="甲仙區")],
        "桃源": [LandmarkEntry(city="高雄", district="桃源區")],
        "那瑪夏": [LandmarkEntry(city="高雄", district="那瑪夏區")],
        "內門": [LandmarkEntry(city="高雄", district="內門區")],
        "杉林": [LandmarkEntry(city="高雄", district="杉林區")],
        "岡山": [LandmarkEntry(city="高雄", district="岡山區")],
        "路竹": [LandmarkEntry(city="高雄", district="路竹區")],
        "阿蓮": [LandmarkEntry(city="高雄", district="阿蓮區")],
        "田寮": [LandmarkEntry(city="高雄", district="田寮區")],
        "燕巢": [LandmarkEntry(city="高雄", district="燕巢區")],
        "橋頭": [LandmarkEntry(city="高雄", district="橋頭區")],
        "梓官": [LandmarkEntry(city="高雄", district="梓官區")],
        "彌陀": [LandmarkEntry(city="高雄", district="彌陀區")],
        "永安": [LandmarkEntry(city="高雄", district="永安區")],
        "湖內": [LandmarkEntry(city="高雄", district="湖內區")],
        "鳳山": [LandmarkEntry(city="高雄", district="鳳山區")],
        "大寮": [LandmarkEntry(city="高雄", district="大寮區")],
        "林園": [LandmarkEntry(city="高雄", district="林園區")],
        "鳥松": [LandmarkEntry(city="高雄", district="鳥松區")],
        "大樹": [LandmarkEntry(city="高雄", district="大樹區")],
        "仁武": [LandmarkEntry(city="高雄", district="仁武區")],
        "大社": [LandmarkEntry(city="高雄", district="大社區")],
        "楠梓": [LandmarkEntry(city="高雄", district="楠梓區")],
        "小港": [LandmarkEntry(city="高雄", district="小港區")],
        "前鎮": [LandmarkEntry(city="高雄", district="前鎮區")],
        "三民": [LandmarkEntry(city="高雄", district="三民區")],
        "左營": [LandmarkEntry(city="高雄", district="左營區")],
        "苓雅": [LandmarkEntry(city="高雄", district="苓雅區")],
        "前金": [LandmarkEntry(city="高雄", district="前金區")],
        "新興": [LandmarkEntry(city="高雄", district="新興區")],
        "鹽埕": [LandmarkEntry(city="高雄", district="鹽埕區")],
        "鼓山": [LandmarkEntry(city="高雄", district="鼓山區")],
        "旗津": [LandmarkEntry(city="高雄", district="旗津區")],
        
        # 屏東縣主要地標
        "屏東車站": [LandmarkEntry(city="屏東", district="屏東市")],
        "墾丁": [LandmarkEntry(city="屏東", district="恆春鎮")],
        "墾丁國家公園": [LandmarkEntry(city="屏東", district="恆春鎮")],
        "南灣": [LandmarkEntry(city="屏東", district="恆春鎮")],
        "大鵬灣": [LandmarkEntry(city="屏東", district="東港鎮")],
        "琉球嶼": [LandmarkEntry(city="屏東", district="琉球鄉")],
        "小琉球": [LandmarkEntry(city="屏東", district="琉球鄉")],
        "恆春古城": [LandmarkEntry(city="屏東", district="恆春鎮")],
        "鵝鑾鼻": [LandmarkEntry(city="屏東", district="恆春鎮")],
        "墾丁大街": [LandmarkEntry(city="屏東", district="恆春鎮")],
        "白沙灣": [LandmarkEntry(city="屏東", district="恆春鎮")],
        "南灣": [LandmarkEntry(city="屏東", district="恆春鎮")],
        "大街": [LandmarkEntry(city="屏東", district="恆春鎮")],
        "墾丁海水浴場": [LandmarkEntry(city="屏東", district="恆春鎮")],
        "小灣": [LandmarkEntry(city="屏東", district="恆春鎮")],
        "大灣": [LandmarkEntry(city="屏東", district="恆春鎮")],
        "射寮": [LandmarkEntry(city="屏東", district="恆春鎮")],
        "後壁湖": [LandmarkEntry(city="屏東", district="恆春鎮")],
        "龍磐公園": [LandmarkEntry(city="屏東", district="恆春鎮")],
        "車城": [LandmarkEntry(city="屏東", district="車城鄉")],
        "滿州": [LandmarkEntry(city="屏東", district="滿州鄉")],
        "枋山": [LandmarkEntry(city="屏東", district="枋山鄉")],
        "春日": [LandmarkEntry(city="屏東", district="春日鄉")],
        "獅子": [LandmarkEntry(city="屏東", district="獅子鄉")],
        "牡丹": [LandmarkEntry(city="屏東", district="牡丹鄉")],
        "恆春": [LandmarkEntry(city="屏東", district="恆春鎮")],
        "東港": [LandmarkEntry(city="屏東", district="東港鎮")],
        "新園": [LandmarkEntry(city="屏東", district="新園鄉")],
        "崁頂": [LandmarkEntry(city="屏東", district="崁頂鄉")],
        "林邊": [LandmarkEntry(city="屏東", district="林邊鄉")],
        "南州": [LandmarkEntry(city="屏東", district="南州鄉")],
        "佳冬": [LandmarkEntry(city="屏東", district="佳冬鄉")],
        "琉球": [LandmarkEntry(city="屏東", district="琉球鄉")],
        "高樹": [LandmarkEntry(city="屏東", district="高樹鄉")],
        "萬丹": [LandmarkEntry(city="屏東", district="萬丹鄉")],
        "萬巒": [LandmarkEntry(city="屏東", district="萬巒鄉")],
        "長治": [LandmarkEntry(city="屏東", district="長治鄉")],
        "麟洛": [LandmarkEntry(city="屏東", district="麟洛鄉")],
        "九如": [LandmarkEntry(city="屏東", district="九如鄉")],
        "里港": [LandmarkEntry(city="屏東", district="里港鄉")],
        "鹽埔": [LandmarkEntry(city="屏東", district="鹽埔鄉")],
        "內埔": [LandmarkEntry(city="屏東", district="內埔鄉")],
        "竹田": [LandmarkEntry(city="屏東", district="竹田鄉")],
        "新埤": [LandmarkEntry(city="屏東", district="新埤鄉")],
        "枋寮": [LandmarkEntry(city="屏東", district="枋寮鄉")],
        "泰武": [LandmarkEntry(city="屏東", district="泰武鄉")],
        "來義": [LandmarkEntry(city="屏東", district="來義鄉")],
        "瑪家": [LandmarkEntry(city="屏東", district="瑪家鄉")],
        "三地門": [LandmarkEntry(city="屏東", district="三地門鄉")],
        "霧台": [LandmarkEntry(city="屏東", district="霧台鄉")],
        "馬賽": [LandmarkEntry(city="屏東", district="馬賽鄉")],
        
        # 宜蘭縣主要地標
        "宜蘭車站": [LandmarkEntry(city="宜蘭", district="宜蘭市")],
        "國立傳統藝術中心": [LandmarkEntry(city="宜蘭", district="五結鄉")],
        "羅東夜市": [LandmarkEntry(city="宜蘭", district="羅東鎮")],
        "羅東": [LandmarkEntry(city="宜蘭", district="羅東鎮")],
        "冬山河": [LandmarkEntry(city="宜蘭", district="冬山鄉")],
        "五結": [LandmarkEntry(city="宜蘭", district="五結鄉")],
        "蘇澳": [LandmarkEntry(city="宜蘭", district="蘇澳鎮")],
        "蘇澳冷泉": [LandmarkEntry(city="宜蘭", district="蘇澳鎮")],
        "南方澳": [LandmarkEntry(city="宜蘭", district="蘇澳鎮")],
        "烏石港": [LandmarkEntry(city="宜蘭", district="頭城鎮")],
        "頭城": [LandmarkEntry(city="宜蘭", district="頭城鎮")],
        "龜山島": [LandmarkEntry(city="宜蘭", district="頭城鎮")],
        "龜山島賞鯨": [LandmarkEntry(city="宜蘭", district="頭城鎮")],
        "太平山": [LandmarkEntry(city="宜蘭", district="大同鄉")],
        "太平山森林遊樂區": [LandmarkEntry(city="宜蘭", district="大同鄉")],
        "明池": [LandmarkEntry(city="宜蘭", district="大同鄉")],
        "四季春": [LandmarkEntry(city="宜蘭", district="大同鄉")],
        "桃源谷": [LandmarkEntry(city="宜蘭", district="大同鄉")],
        "茂興": [LandmarkEntry(city="宜蘭", district="大同鄉")],
        "員山": [LandmarkEntry(city="宜蘭", district="員山鄉")],
        "三星": [LandmarkEntry(city="宜蘭", district="三星鄉")],
        "大同": [LandmarkEntry(city="宜蘭", district="大同鄉")],
        "南澳": [LandmarkEntry(city="宜蘭", district="南澳鄉")],
        "南澳賞鯨": [LandmarkEntry(city="宜蘭", district="南澳鄉")],
        "清水地熱": [LandmarkEntry(city="宜蘭", district="大同鄉")],
        "礁溪": [LandmarkEntry(city="宜蘭", district="礁溪鄉")],
        "礁溪溫泉": [LandmarkEntry(city="宜蘭", district="礁溪鄉")],
        "五峰旗": [LandmarkEntry(city="宜蘭", district="礁溪鄉")],
        "鳳凰瀑布": [LandmarkEntry(city="宜蘭", district="大同鄉")],
        "棲蘭": [LandmarkEntry(city="宜蘭", district="大同鄉")],
        "武陵": [LandmarkEntry(city="宜蘭", district="大同鄉")],
        
        # 花蓮縣主要地標
        "花蓮車站": [LandmarkEntry(city="花蓮", district="花蓮市")],
        "太魯閣": [LandmarkEntry(city="花蓮", district="秀林鄉")],
        "太魯閣國家公園": [LandmarkEntry(city="花蓮", district="秀林鄉")],
        "長春祠": [LandmarkEntry(city="花蓮", district="秀林鄉")],
        "燕子口": [LandmarkEntry(city="花蓮", district="秀林鄉")],
        "天祥": [LandmarkEntry(city="花蓮", district="秀林鄉")],
        "九曲洞": [LandmarkEntry(city="花蓮", district="秀林鄉")],
        "錐麓": [LandmarkEntry(city="花蓮", district="秀林鄉")],
        "砂卡礑": [LandmarkEntry(city="花蓮", district="秀林鄉")],
        "立霧溪": [LandmarkEntry(city="花蓮", district="秀林鄉")],
        "合流": [LandmarkEntry(city="花蓮", district="秀林鄉")],
        "七星潭": [LandmarkEntry(city="花蓮", district="新城鄉")],
        "鯉魚潭": [LandmarkEntry(city="花蓮", district="秀林鄉")],
        "壽豐": [LandmarkEntry(city="花蓮", district="壽豐鄉")],
        "鳳林": [LandmarkEntry(city="花蓮", district="鳳林鎮")],
        "光復": [LandmarkEntry(city="花蓮", district="光復鄉")],
        "瑞穗": [LandmarkEntry(city="花蓮", district="瑞穗鄉")],
        "富里": [LandmarkEntry(city="花蓮", district="富里鄉")],
        "玉里": [LandmarkEntry(city="花蓮", district="玉里鎮")],
        "卓溪": [LandmarkEntry(city="花蓮", district="卓溪鄉")],
        "萬榮": [LandmarkEntry(city="花蓮", district="萬榮鄉")],
        "秀林": [LandmarkEntry(city="花蓮", district="秀林鄉")],
        "新城": [LandmarkEntry(city="花蓮", district="新城鄉")],
        "花蓮海岸": [LandmarkEntry(city="花蓮", district="花蓮市")],
        "太巴塱": [LandmarkEntry(city="花蓮", district="秀林鄉")],
        "布洛灣": [LandmarkEntry(city="花蓮", district="秀林鄉")],
        
        # 台東縣主要地標
        "台東車站": [LandmarkEntry(city="台東", district="台東市")],
        "台東鐵道藝術村": [LandmarkEntry(city="台東", district="台東市")],
        "綠島": [LandmarkEntry(city="台東", district="綠島鄉")],
        "蘭嶼": [LandmarkEntry(city="台東", district="蘭嶼鄉")],
        "三仙台": [LandmarkEntry(city="台東", district="成功鎮")],
        "八仙洞": [LandmarkEntry(city="台東", district="長濱鄉")],
        "小野柳": [LandmarkEntry(city="台東", district="成功鎮")],
        "都蘭": [LandmarkEntry(city="台東", district="東河鄉")],
        "都蘭山": [LandmarkEntry(city="台東", district="東河鄉")],
        "都蘭海邊": [LandmarkEntry(city="台東", district="東河鄉")],
        "知本": [LandmarkEntry(city="台東", district="台東市")],
        "知本溫泉": [LandmarkEntry(city="台東", district="台東市")],
        "鹿野高台": [LandmarkEntry(city="台東", district="鹿野鄉")],
        "池上": [LandmarkEntry(city="台東", district="池上鄉")],
        "池上飯包": [LandmarkEntry(city="台東", district="池上鄉")],
        "伯朗大道": [LandmarkEntry(city="台東", district="池上鄉")],
        "御神木": [LandmarkEntry(city="台東", district="池上鄉")],
        "關山": [LandmarkEntry(city="台東", district="關山鎮")],
        "海端": [LandmarkEntry(city="台東", district="海端鄉")],
        "延平": [LandmarkEntry(city="台東", district="延平鄉")],
        "金峰": [LandmarkEntry(city="台東", district="金峰鄉")],
        "達仁": [LandmarkEntry(city="台東", district="達仁鄉")],
        "大武": [LandmarkEntry(city="台東", district="大武鄉")],
        "太麻里": [LandmarkEntry(city="台東", district="太麻里鄉")],
        "金峰": [LandmarkEntry(city="台東", district="金峰鄉")],
        "知本": [LandmarkEntry(city="台東", district="台東市")],
        "成功": [LandmarkEntry(city="台東", district="成功鎮")],
        "長濱": [LandmarkEntry(city="台東", district="長濱鄉")],
        "東河": [LandmarkEntry(city="台東", district="東河鄉")],
        "綠島": [LandmarkEntry(city="台東", district="綠島鄉")],
        "蘭嶼": [LandmarkEntry(city="台東", district="蘭嶼鄉")],
        
        # 澎湖縣主要地標
        "澎湖": [LandmarkEntry(city="澎湖", district="馬公市")],
        "馬公": [LandmarkEntry(city="澎湖", district="馬公市")],
        "七美": [LandmarkEntry(city="澎湖", district="七美鄉")],
        "西嶼": [LandmarkEntry(city="澎湖", district="西嶼鄉")],
        "望安": [LandmarkEntry(city="澎湖", district="望安鄉")],
        "湖西": [LandmarkEntry(city="澎湖", district="湖西鄉")],
        "白沙": [LandmarkEntry(city="澎湖", district="白沙鄉")],
        "吉貝": [LandmarkEntry(city="澎湖", district="白沙鄉")],
        "虎井": [LandmarkEntry(city="澎湖", district="望安鄉")],
        "南海": [LandmarkEntry(city="澎湖", district="南海鄉")],
        "澎湖跨海大橋": [LandmarkEntry(city="澎湖", district="湖西鄉")],
        "風櫃": [LandmarkEntry(city="澎湖", district="望安鄉")],
        "員貝": [LandmarkEntry(city="澎湖", district="湖西鄉")],
        "樹皮": [LandmarkEntry(city="澎湖", district="白沙鄉")],
        "案山": [LandmarkEntry(city="澎湖", district="白沙鄉")],
        
        # 金門縣主要地標
        "金門": [LandmarkEntry(city="金門", district="金城鎮")],
        "金門酒廠": [LandmarkEntry(city="金門", district="金湖鎮")],
        "古寧頭戰史館": [LandmarkEntry(city="金門", district="金湖鎮")],
        "翟山坑道": [LandmarkEntry(city="金門", district="金湖鎮")],
        "獅山砲陣": [LandmarkEntry(city="金門", district="金湖鎮")],
        "古寧頭": [LandmarkEntry(city="金門", district="金湖鎮")],
        "金門國家公園": [LandmarkEntry(city="金門", district="金湖鎮")],
        "太武山": [LandmarkEntry(city="金門", district="金湖鎮")],
        "古岳峰": [LandmarkEntry(city="金門", district="金湖鎮")],
        "古樓山": [LandmarkEntry(city="金門", district="金湖鎮")],
        "浯江溪": [LandmarkEntry(city="金門", district="金城鎮")],
        "金城": [LandmarkEntry(city="金門", district="金城鎮")],
        "金湖": [LandmarkEntry(city="金門", district="金湖鎮")],
        "金沙": [LandmarkEntry(city="金門", district="金沙鎮")],
        "金寧": [LandmarkEntry(city="金門", district="金寧鄉")],
        "烈嶼": [LandmarkEntry(city="金門", district="烈嶼鄉")],
        "烏坵": [LandmarkEntry(city="金門", district="烏坵鄉")],
        
        # 馬祖主要地標
        "馬祖": [LandmarkEntry(city="馬祖", district="南竿鄉")],
        "南竿": [LandmarkEntry(city="馬祖", district="南竿鄉")],
        "北竿": [LandmarkEntry(city="馬祖", district="北竿鄉")],
        "莒光": [LandmarkEntry(city="馬祖", district="莒光鄉")],
        "東引": [LandmarkEntry(city="馬祖", district="東引鄉")],
    }

    # ============================================================
    # Landmark details with coordinates and disambiguation support
    # For landmarks that appear in multiple cities/counties, or need
    # precise coordinates for radius search.
    # ============================================================
    LANDMARK_DETAILS: Dict[str, List[LandmarkEntry]] = {
        # 台北市主要地標 (with coordinates)
        "台北101": [
            LandmarkEntry(city="台北", district="信義區", lat=25.0339, lng=121.5645, category="sightseeing"),
        ],
        "中正紀念堂": [
            LandmarkEntry(city="台北", district="中正區", lat=25.0358, lng=121.5155, category="sightseeing"),
        ],
        "總統府": [
            LandmarkEntry(city="台北", district="中正區", lat=25.0409, lng=121.5128, category="sightseeing"),
        ],
        "西門町": [
            LandmarkEntry(city="台北", district="萬華區", lat=25.0424, lng=121.5071, category="sightseeing"),
        ],
        "龍山寺": [
            LandmarkEntry(city="台北", district="萬華區", lat=25.0375, lng=121.4999, category="sightseeing"),
            LandmarkEntry(city="彰化", district="鹿港鎮", lat=None, lng=None, category="sightseeing"),
        ],
        "北投溫泉": [
            LandmarkEntry(city="台北", district="北投區", lat=25.1370, lng=121.5084, category="sightseeing"),
        ],
        "陽明山": [
            LandmarkEntry(city="台北", district="士林區", lat=25.1473, lng=121.5253, category="nature"),
        ],
        "故宮博物院": [
            LandmarkEntry(city="台北", district="士林區", lat=25.1015, lng=121.5442, category="sightseeing"),
        ],
        "士林夜市": [
            LandmarkEntry(city="台北", district="士林區", lat=25.0802, lng=121.5325, category="food"),
        ],
        "大安森林公園": [
            LandmarkEntry(city="台北", district="大安區", lat=25.0337, lng=121.5439, category="nature"),
        ],
        "國父紀念館": [
            LandmarkEntry(city="台北", district="信義區", lat=25.0370, lng=121.5570, category="sightseeing"),
        ],
        "松山機場": [
            LandmarkEntry(city="台北", district="松山區", lat=25.0727, lng=121.5573, category="transport"),
        ],
        "台北車站": [
            LandmarkEntry(city="台北", district="中正區", lat=25.0478, lng=121.5172, category="transport"),
        ],
        "國立臺灣博物館": [
            LandmarkEntry(city="台北", district="中正區", lat=25.0428, lng=121.5150, category="sightseeing"),
        ],
        "二二八和平公園": [
            LandmarkEntry(city="台北", district="中正區", lat=25.0413, lng=121.5152, category="nature"),
        ],

        # 新北市主要地標
        "淡水老街": [
            LandmarkEntry(city="新北", district="淡水區", lat=25.1675, lng=121.4433, category="sightseeing"),
        ],
        "九份老街": [
            LandmarkEntry(city="新北", district="瑞芳區", lat=25.1134, lng=121.8538, category="sightseeing"),
        ],
        "野柳地質公園": [
            LandmarkEntry(city="新北", district="萬里區", lat=25.1831, lng=121.6813, category="nature"),
        ],
        "平溪": [
            LandmarkEntry(city="新北", district="平溪區", lat=25.0000, lng=121.7167, category="sightseeing"),
        ],
        "鶯歌陶瓷老街": [
            LandmarkEntry(city="新北", district="鶯歌區", lat=24.9445, lng=121.3201, category="sightseeing"),
        ],

        # 桃園市主要地標
        "桃園機場": [
            LandmarkEntry(city="桃園", district="大園區", lat=25.0777, lng=121.2328, category="transport"),
        ],
        "拉拉山": [
            LandmarkEntry(city="桃園", district="復興區", lat=24.7517, lng=121.4063, category="nature"),
        ],

        # 台中市主要地標
        "台中車站": [
            LandmarkEntry(city="台中", district="中區", lat=24.1379, lng=120.6838, category="transport"),
        ],
        "逢甲商圈": [
            LandmarkEntry(city="台中", district="西屯區", lat=24.1685, lng=120.6380, category="food"),
        ],
        "高美濕地": [
            LandmarkEntry(city="台中", district="清水區", lat=24.2345, lng=120.4930, category="nature"),
        ],
        "大甲鎮瀾宮": [
            LandmarkEntry(city="台中", district="大甲區", lat=24.2640, lng=120.6698, category="sightseeing"),
        ],

        # 台南市主要地標
        "安平古堡": [
            LandmarkEntry(city="台南", district="安平區", lat=22.9906, lng=120.1579, category="sightseeing"),
        ],
        "赤崁樓": [
            LandmarkEntry(city="台南", district="中西區", lat=22.9938, lng=120.2042, category="sightseeing"),
        ],
        "花園夜市": [
            LandmarkEntry(city="台南", district="東區", lat=22.9891, lng=120.2226, category="food"),
        ],

        # 高雄市主要地標
        "駁二藝術特區": [
            LandmarkEntry(city="高雄", district="鹽埕區", lat=22.6202, lng=120.2879, category="sightseeing"),
        ],
        "蓮池潭": [
            LandmarkEntry(city="高雄", district="左營區", lat=22.6903, lng=120.3045, category="sightseeing"),
        ],
        "愛河": [
            LandmarkEntry(city="高雄", district="前金區", lat=22.6259, lng=120.2957, category="nature"),
        ],
        "夢時代": [
            LandmarkEntry(city="高雄", district="前鎮區", lat=22.5972, lng=120.3101, category="shopping"),
        ],
        "旗津": [
            LandmarkEntry(city="高雄", district="旗津區", lat=22.5935, lng=120.2706, category="nature"),
        ],

        # 屏東縣主要地標
        "墾丁": [
            LandmarkEntry(city="屏東", district="恆春鎮", lat=21.9424, lng=120.7991, category="nature"),
        ],
        "墾丁國家公園": [
            LandmarkEntry(city="屏東", district="恆春鎮", lat=21.9424, lng=120.7991, category="nature"),
        ],

        # 宜蘭縣主要地標
        "蘇澳冷泉": [
            LandmarkEntry(city="宜蘭", district="蘇澳鎮", lat=24.5826, lng=121.8538, category="nature"),
        ],
        "羅東夜市": [
            LandmarkEntry(city="宜蘭", district="羅東鎮", lat=24.5679, lng=121.7546, category="food"),
        ],

        # 花蓮縣主要地標
        "太魯閣": [
            LandmarkEntry(city="花蓮", district="秀林鄉", lat=24.2009, lng=121.5731, category="nature"),
        ],
        "七星潭": [
            LandmarkEntry(city="花蓮", district="新城鄉", lat=23.9864, lng=121.6266, category="nature"),
        ],

        # 台東縣主要地標
        "三仙台": [
            LandmarkEntry(city="台東", district="成功鎮", lat=23.1324, lng=121.4207, category="nature"),
        ],
        "知本溫泉": [
            LandmarkEntry(city="台東", district="台東市", lat=22.7196, lng=121.1341, category="sightseeing"),
        ],

        # 新竹縣/市
        "新竹車站": [
            LandmarkEntry(city="新竹", district="東區", lat=24.8026, lng=120.9690, category="transport"),
        ],
        "南寮漁港": [
            LandmarkEntry(city="新竹", district="北區", lat=24.8524, lng=120.9232, category="sightseeing"),
        ],
    }

    # ============================================================
    # Region -> multiple cities/counties (not single city)
    # ============================================================
    REGION_MAPPINGS: Dict[str, List[str]] = {
        "北部": ["台北", "新北", "基隆", "桃園", "新竹", "新竹縣"],
        "中部": ["苗栗", "台中", "彰化", "南投", "雲林"],
        "南部": ["嘉義", "嘉義縣", "台南", "高雄", "屏東"],
        "東部": ["宜蘭", "花蓮", "台東"],
        "離島": ["澎湖", "金門", "連江"],
    }

    # ============================================================
    # City -> districts mapping
    # ============================================================
    CITY_DISTRICTS: Dict[str, List[str]] = {
        "台北": [
            "中正區", "大安區", "信義區", "士林區", "北投區", "內湖區", 
            "南港區", "文山區", "萬華區", "中山區", "松山區", "大同區"
        ],
        "新北": [
            "淡水區", "板橋區", "新莊區", "中和區", "永和區", "土城區", 
            "樹林區", "三峽區", "鶯歌區", "三重區", "蘆洲區", "五股區", 
            "泰山區", "林口區", "深坑區", "石碇區", "坪林區", "烏來區", 
            "萬里區", "金山區", "三芝區", "石門區", "八里區", "雙溪區", 
            "貢寮區", "瑞芳區", "平溪區", "雙溪區", "新店區"
        ],
        "台中": [
            "中區", "東區", "南區", "西區", "北區", "北屯區", "西屯區", 
            "南屯區", "太平區", "大里區", "霧峰區", "烏日區", "豐原區", 
            "后里區", "石岡區", "東勢區", "和平區", "新社區", "潭子區", 
            "大雅區", "神岡區", "大肚區", "沙鹿區", "龍井區", "梧棲區", 
            "清水區", "大甲區", "外埔區", "大安區"
        ],
        "台南": [
            "中西區", "東區", "南區", "北區", "安平區", "安南區", "永康區", 
            "歸仁區", "新化區", "左鎮區", "玉井區", "楠西區", "南化區", 
            "仁德區", "關廟區", "龍崎區", "官田區", "麻豆區", "佳里區", 
            "西港區", "七股區", "將軍區", "學甲區", "北門區", "新營區", 
            "後壁區", "白河區", "東山區", "六甲區", "下營區", "柳營區", 
            "鹽水區", "善化區", "大內區", "山上區", "新市區", "安定區"
        ],
        "高雄": [
            "新興區", "前金區", "苓雅區", "鹽埕區", "鼓山區", "旗津區", 
            "前鎮區", "三民區", "楠梓區", "小港區", "左營區", "仁武區", 
            "大社區", "岡山區", "路竹區", "阿蓮區", "田寮區", "燕巢區", 
            "橋頭區", "梓官區", "彌陀區", "永安區", "湖內區", "鳳山區", 
            "大寮區", "林園區", "鳥松區", "大樹區", "旗山區", "美濃區", 
            "六龜區", "內門區", "杉林區", "甲仙區", "桃源區", "那瑪夏區", 
            "茂林區", "茄萣區"
        ],
        "桃園": [
            "桃園區", "中壢區", "大溪區", "楊梅區", "蘆竹區", "大園區", 
            "龜山區", "八德區", "龍潭區", "平鎮區", "新屋區", "觀音區", 
            "復興區"
        ],
        "新竹": [
            "東區", "北區", "香山區"
        ],
        "嘉義": [
            "東區", "西區"
        ],
        "基隆": [
            "仁愛區", "信義區", "中正區", "中山區", "安樂區", "暖暖區", "七堵區"
        ],
        "苗栗": [
            "苗栗市", "頭份市", "竹南鎮", "後龍鎮", "通霄鎮", "苑裡鎮", 
            "卓蘭鎮", "造橋鄉", "西湖鄉", "頭屋鄉", "公館鄉", "銅鑼鄉", 
            "三義鄉", "大湖鄉", "泰安鄉"
        ],
        "彰化": [
            "彰化市", "員林市", "鹿港鎮", "和美鎮", "北斗鎮", "溪湖鎮", 
            "田中鎮", "二林鎮", "社頭鄉", "二水鄉", "田尾鄉", "埤頭鄉", 
            "芳苑鄉", "大城鄉", "竹塘鄉", "溪州鄉", "福興鄉", "秀水鄉", 
            "花壇鄉", "芬園鄉", "埔心鄉", "埔鹽鄉", "永靖鄉", "伸港鄉", 
            "線西鄉"
        ],
        "南投": [
            "南投市", "埔里鎮", "草屯鎮", "竹山鎮", "集集鎮", "名間鄉", 
            "鹿谷鄉", "中寮鄉", "魚池鄉", "國姓鄉", "水里鄉", "信義鄉", 
            "仁愛鄉"
        ],
        "雲林": [
            "斗六市", "斗南鎮", "虎尾鎮", "西螺鎮", "土庫鎮", "北港鎮", 
            "古坑鄉", "大埤鄉", "莿桐鄉", "林內鄉", "二崙鄉", "崙背鄉", 
            "麥寮鄉", "東勢鄉", "褒忠鄉", "台西鄉", "元長鄉", "四湖鄉", 
            "口湖鄉", "水林鄉"
        ],
        "屏東": [
            "屏東市", "潮州鎮", "東港鎮", "恆春鎮", "萬丹鄉", "長治鄉", 
            "麟洛鄉", "九如鄉", "里港鄉", "鹽埔鄉", "高樹鄉", "萬巒鄉", 
            "內埔鄉", "竹田鄉", "新埤鄉", "枋寮鄉", "新園鄉", "崁頂鄉", 
            "林邊鄉", "南州鄉", "佳冬鄉", "琉球鄉", "車城鄉", "滿州鄉", 
            "枋山鄉", "春日鄉", "獅子鄉", "牡丹鄉", "三地門鄉", "霧台鄉", 
            "瑪家鄉", "泰武鄉", "來義鄉", "獅子鄉"
        ],
        "宜蘭": [
            "宜蘭市", "羅東鎮", "蘇澳鎮", "頭城鎮", "礁溪鄉", "壯圍鄉", 
            "員山鄉", "冬山鄉", "五結鄉", "三星鄉", "大同鄉", "南澳鄉"
        ],
        "花蓮": [
            "花蓮市", "鳳林鎮", "玉里鎮", "新城鄉", "吉安鄉", "壽豐鄉", 
            "光復鄉", "瑞穗鄉", "富里鄉", "秀林鄉", "萬榮鄉", "卓溪鄉"
        ],
        "台東": [
            "台東市", "成功鎮", "關山鎮", "長濱鄉", "海端鄉", "池上鄉", 
            "東河鄉", "鹿野鄉", "延平鄉", "金峰鄉", "達仁鄉", "大武鄉", 
            "太麻里鄉", "金峰鄉", "綠島鄉", "蘭嶼鄉"
        ],
        "澎湖": [
            "馬公市", "湖西鄉", "白沙鄉", "西嶼鄉", "望安鄉", "七美鄉"
        ],
        "金門": [
            "金城鎮", "金湖鎮", "金沙鎮", "金寧鄉", "烈嶼鄉", "烏坵鄉"
        ],
        "連江": [
            "南竿鄉", "北竿鄉", "莒光鄉", "東引鄉"
        ],
    }
    
    # ============================================================
    # Region fallback mappings
    # ============================================================
    REGION_FALLBACKS: Dict[str, str] = {
        "南部": "高雄",
        "南台灣": "高雄",
        "北部": "台北",
        "北台灣": "台北",
        "中部": "台中",
        "中台灣": "台中",
        "東部": "花蓮",
        "東台灣": "花蓮",
        "離島": "澎湖",
        "外島": "澎湖",
    }
    
    # City short name -> normalized full name
    CITY_NORMALIZATION: Dict[str, str] = {
        "台北": "臺北市",
        "臺北": "臺北市",
        "新北": "新北市",
        "台中": "臺中市",
        "臺中": "臺中市",
        "台南": "臺南市",
        "臺南": "臺南市",
        "高雄": "高雄市",
        "桃園": "桃園市",
        "新竹": "新竹市",
        "新竹縣": "新竹縣",
        "嘉義": "嘉義市",
        "嘉義縣": "嘉義縣",
        "基隆": "基隆市",
        "苗栗": "苗栗縣",
        "彰化": "彰化縣",
        "南投": "南投縣",
        "雲林": "雲林縣",
        "屏東": "屏東縣",
        "宜蘭": "宜蘭縣",
        "花蓮": "花蓮縣",
        "台東": "臺東縣",
        "臺東": "臺東縣",
        "澎湖": "澎湖縣",
        "金門": "金門縣",
        "馬祖": "連江縣",
        "連江": "連江縣",
    }

    # English city name -> Chinese short name (for English query matching)
    EN_CITY_NAMES: Dict[str, str] = {
        "Taitung": "台東", "Taipei": "台北", "Taichung": "台中",
        "Tainan": "台南", "Kaohsiung": "高雄", "Keelung": "基隆",
        "Hsinchu": "新竹", "Taoyuan": "桃園", "Miaoli": "苗栗",
        "Changhua": "彰化", "Nantou": "南投", "Yunlin": "雲林",
        "Chiayi": "嘉義", "Pingtung": "屏東", "Yilan": "宜蘭",
        "Hualien": "花蓮", "Penghu": "澎湖", "Kinmen": "金門",
        "Lienchiang": "連江",
    }
    
    def __init__(self):
        pass
    
    @lru_cache(maxsize=512)
    def resolve(self, query: str) -> Optional[GeoContext]:
        """Resolve geographic context from a natural language query.

        Uses a candidate-scoring mechanism instead of first-match-wins:
        1. Collect all candidates from landmarks, city+district, city-only, region.
        2. Score each candidate by priority, confidence, and match length.
        3. Sort and return the best candidate; flag ambiguous when multiple
           candidates have similar scores.
        4. Fill lat/lng from LANDMARK_DETAILS when available.

        Priority (higher = better):
        - Landmark with coordinates: 100
        - Landmark without coordinates: 90
        - City + district: 95
        - Single district (context-dependent): 60
        - Single city explicitly mentioned in query: 92
        - Region fallback: 20

        Args:
            query: User query string

        Returns:
            GeoContext with normalized city/district, confidence, and evidence.
        """
        if not query:
            return None

        q = query.strip()
        candidates: List[Tuple[GeoContext, int, str]] = []  # (ctx, priority, matched_text)

        # ---- 1. Landmark candidates (LANDMARK_DETAILS first, then LANDMARKS) ----
        landmark_candidates: List[Tuple[GeoContext, int, str]] = []
        for landmark_name, entries in self.LANDMARK_DETAILS.items():
            if landmark_name in q:
                # Skip if query contains the full district name (landmark_name+"區"),
                # to avoid short landmark names (e.g. "大安", "信義") falsely matching
                # as substrings of longer district names (e.g. "大安區", "信義區")
                # and stealing priority from the district-only match.
                if landmark_name + "區" in q:
                    continue
                for entry in entries:
                    norm_city = self.CITY_NORMALIZATION.get(entry.city, entry.city)
                    candidates.append((
                        GeoContext(
                            city=norm_city,
                            district=entry.district,
                            landmark=landmark_name,
                            lat=entry.lat,
                            lng=entry.lng,
                            neighborhood=f"{landmark_name}周邊",
                            source="landmark",
                            matched_text=landmark_name,
                        ),
                        100,
                        landmark_name,
                    ))

        for landmark_name, entries in self.LANDMARKS.items():
            if landmark_name in q:
                # Skip if already covered by LANDMARK_DETAILS
                if any(c[2] == landmark_name for c in landmark_candidates):
                    continue
                # Skip if query contains the full district name (landmark_name+"區")
                if landmark_name + "區" in q:
                    continue
                for entry in entries:
                    norm_city = self.CITY_NORMALIZATION.get(entry.city, entry.city)
                    candidates.append((
                        GeoContext(
                            city=norm_city,
                            district=entry.district,
                            landmark=landmark_name,
                            neighborhood=f"{landmark_name}周邊",
                            source="landmark",
                            matched_text=landmark_name,
                        ),
                        90,
                        landmark_name,
                    ))

        # ---- 2. City + district candidates ----
        for city_short, districts in self.CITY_DISTRICTS.items():
            if city_short in q:
                norm_city = self.CITY_NORMALIZATION.get(city_short, city_short)
                for d in districts:
                    if d in q:
                        candidates.append((
                            GeoContext(
                                city=norm_city,
                                district=d,
                                source="city_district",
                                matched_text=f"{city_short}{d}",
                        ),
                        95,
                        f"{city_short}{d}",
                    ))

        # ---- 3. City-only candidates ----
        city_only_candidates = []
        for city_short in self.CITY_DISTRICTS:
            norm_city = self.CITY_NORMALIZATION.get(city_short, city_short)
            if city_short in q or norm_city in q:
                city_only_candidates.append((
                    GeoContext(
                        city=norm_city,
                        district=None,
                        source="city_only",
                        matched_text=norm_city if norm_city in q else city_short,
                    ),
                    92,
                    city_short,
                ))
        candidates.extend(city_only_candidates)

        # ---- 3b. English city name candidates ----
        for en_city, zh_city in self.EN_CITY_NAMES.items():
            if en_city in q:
                norm_city = self.CITY_NORMALIZATION.get(zh_city, zh_city)
                city_only_candidates.append((
                    GeoContext(
                        city=norm_city,
                        district=None,
                        source="city_only_en",
                        matched_text=en_city,
                    ),
                    92,
                    en_city,
                ))
        candidates.extend(city_only_candidates)

        # ---- 4. Region candidates (multiple cities) ----
        for region_kw, cities in self.REGION_MAPPINGS.items():
            if region_kw in q:
                norm_cities = tuple(
                    self.CITY_NORMALIZATION.get(c, c) for c in cities
                )
                candidates.append((
                    GeoContext(
                        city=None,
                        district=None,
                        region=region_kw,
                        candidate_cities=norm_cities,
                        source="region",
                        matched_text=region_kw,
                    ),
                    20,
                    region_kw,
                ))

        # ---- 5. District-only fallback: infer city from district name ----
        # Handles queries like "北投散步" where only a district is mentioned
        # without a city name (e.g. no "台北").
        if not candidates:
            for city_short, districts in self.CITY_DISTRICTS.items():
                for d in districts:
                    # Match full district name ("北投區") or short form ("北投", len>=2)
                    # Avoid single-char matches like "北" in "臺北市".
                    short = d.rstrip("區")
                    if d in q or (len(short) >= 2 and short in q):
                        norm_city = self.CITY_NORMALIZATION.get(city_short, city_short)
                        candidates.append((
                            GeoContext(
                                city=norm_city,
                                district=d,
                                source="district_only",
                                matched_text=d if d in q else short,
                            ),
                            40,
                            d,
                        ))
                        break

        if not candidates:
            return None

        # ---- Disambiguation for landmarks with multiple entries ----
        # Group by landmark name; if multiple cities, check query context
        landmark_groups: Dict[str, List[Tuple[GeoContext, int, str]]] = {}
        for ctx, prio, matched in candidates:
            if ctx.source == "landmark" and ctx.landmark:
                landmark_groups.setdefault(ctx.landmark, []).append((ctx, prio, matched))

        final_candidates: List[Tuple[GeoContext, int, str]] = []
        ambiguous_landmarks: set = set()

        for lm_name, group in landmark_groups.items():
            if len(group) == 1:
                final_candidates.append(group[0])
            else:
                # Multiple cities for same landmark: check if query mentions a city
                ctx_cities = {g[0].city for g in group}
                matched_city = None
                for c in ctx_cities:
                    if c and c in q:
                        matched_city = c
                        break
                if matched_city:
                    # Pick the entry matching the mentioned city
                    for g in group:
                        if g[0].city == matched_city:
                            final_candidates.append(g)
                            break
                else:
                    # Ambiguous: keep all as alternatives
                    ambiguous_landmarks.add(lm_name)
                    best = max(group, key=lambda x: x[1])
                    final_candidates.append(best)

        # Add non-landmark candidates
        for ctx, prio, matched in candidates:
            if ctx.source != "landmark":
                final_candidates.append((ctx, prio, matched))

        if not final_candidates:
            return None

        # ---- Sort by priority, then match position in query (earlier = more specific), then match length ----
        final_candidates.sort(
            key=lambda x: (
                x[1],  # priority (higher = better)
                -q.find(x[2]) if q.find(x[2]) >= 0 else 999,  # earlier position = higher priority (negated for reverse)
                len(x[2]),  # longer match = more specific
            ),
            reverse=True,
        )

        best_ctx, best_prio, best_matched = final_candidates[0]

        # ---- Confidence scoring ----
        # Base confidence from priority
        conf_map = {100: 0.95, 90: 0.85, 85: 0.80, 60: 0.60, 50: 0.50, 20: 0.30}
        confidence = conf_map.get(best_prio, 0.50)

        # Boost if exact district match in query
        if best_ctx.district and best_ctx.district in q:
            confidence = min(0.99, confidence + 0.10)

        # Boost if city explicitly mentioned
        if best_ctx.city and best_ctx.city in q:
            confidence = min(0.99, confidence + 0.05)

        # Reduce if ambiguous landmark
        if best_ctx.landmark in ambiguous_landmarks:
            confidence = max(0.20, confidence - 0.30)
            best_ctx = GeoContext(
                **{**best_ctx.__dict__, "ambiguous": True}
            )

        # Build alternatives list
        alternatives: Tuple[str, ...] = ()
        if best_ctx.landmark in ambiguous_landmarks:
            alternatives = tuple(
                f"{g[0].city} {g[0].district}" for g in final_candidates
                if g[0].source == "landmark" and g[0].landmark == best_ctx.landmark
            )

        return GeoContext(
            city=best_ctx.city,
            district=best_ctx.district,
            neighborhood=best_ctx.neighborhood,
            landmark=best_ctx.landmark,
            lat=best_ctx.lat,
            lng=best_ctx.lng,
            region=best_ctx.region,
            candidate_cities=best_ctx.candidate_cities,
            source=best_ctx.source,
            confidence=confidence,
            matched_text=best_ctx.matched_text,
            ambiguous=best_ctx.ambiguous,
            alternatives=alternatives,
        )
    
    def normalize_city(self, city: str) -> str:
        """Normalize city name to standard short form for CITY_DISTRICTS lookups (e.g., 台北 -> 台北, 臺北市 -> 台北)."""
        if not city:
            return city
        # 先嘗試直接映射
        normalized = self.CITY_NORMALIZATION.get(city)
        if not normalized:
            # 嘗試去掉「市/縣」後再映射
            short = city.replace("市", "").replace("縣", "")
            normalized = self.CITY_NORMALIZATION.get(short)
        if not normalized:
            return city
        # 統一成「台」字短名，與 CITY_DISTRICTS key 一致
        return normalized.replace[LandmarkEntry(city="臺", district="台")].replace("市", "").replace("縣", "")

    def get_districts(self, city: str) -> List[str]:
        """Get all districts for a city (returns a copy to prevent external mutation)."""
        city = self.normalize_city(city)
        districts = self.CITY_DISTRICTS.get(city)
        return list(districts) if districts else []

    def is_coastal_city(self, city: str) -> bool:
        """Check if city has coastline (supports short or full names)."""
        city = self.normalize_city(city)
        coastal = {
            "基隆", "新北", "桃園", "新竹", "苗栗", "台中",
            "彰化", "雲林", "嘉義", "台南", "高雄", "屏東",
            "宜蘭", "花蓮", "台東", "澎湖", "金門", "馬祖",
            "台北",  # 台北市有淡水河口海岸線
        }
        return city in coastal


# Global singleton instance
resolver = LocationResolver()


# ============================================================
# Backward compatibility exports
# ============================================================
def extract_city_from_query(query: str) -> Optional[str]:
    """Legacy function - use resolver.resolve() instead."""
    ctx = resolver.resolve(query)
    return ctx.city if ctx else None


def extract_district_from_query(query: str) -> Optional[str]:
    """Legacy function - use resolver.resolve() instead."""
    ctx = resolver.resolve(query)
    return ctx.district if ctx else None
