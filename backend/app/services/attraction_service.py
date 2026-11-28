"""Attraction service (spec Section 5).

General tourism queries do NOT go through the Agent. They are served directly
from the standardized processed dataset.
"""


from app.integrations.tourism_data import load_processed_attractions
from app.schemas.attraction import (
    Attraction,
    AttractionSearchRequest,
    AttractionSearchResponse,
    FilterOptionsResponse,
)
from app.schemas.common import Coordinates, Pagination

# English / variant city names -> standard Chinese city (matches dataset values)
CITY_NAME_MAP = {
    "台北": "臺北市", "臺北": "臺北市", "taipei": "臺北市",
    "新北": "新北市", "新北市": "新北市", "newtaipei": "新北市",
    "桃園": "桃園市", "桃園市": "桃園市", "taoyuan": "桃園市",
    "台中": "臺中市", "臺中": "臺中市", "臺中市": "臺中市", "taichung": "臺中市",
    "台南": "臺南市", "臺南": "臺南市", "臺南市": "臺南市", "tainan": "臺南市",
    "高雄": "高雄市", "高雄市": "高雄市", "kaohsiung": "高雄市",
    "基隆": "基隆市", "基隆市": "基隆市", "keelung": "基隆市",
    "新竹": "新竹市", "新竹市": "新竹市", "hsinchu": "新竹市",
    "新竹縣": "新竹縣", "hsinchucounty": "新竹縣",
    "苗栗": "苗栗縣", "苗栗縣": "苗栗縣", "miaoli": "苗栗縣",
    "彰化": "彰化縣", "彰化縣": "彰化縣", "changhua": "彰化縣",
    "南投": "南投縣", "南投縣": "南投縣", "nantou": "南投縣",
    "雲林": "雲林縣", "雲林縣": "雲林縣", "yunlin": "雲林縣",
    "嘉義": "嘉義市", "嘉義市": "嘉義市", "chiayi": "嘉義市",
    "嘉義縣": "嘉義縣", "chiayicounty": "嘉義縣",
    "屏東": "屏東縣", "屏東縣": "屏東縣", "pingtung": "屏東縣",
    "宜蘭": "宜蘭縣", "宜蘭縣": "宜蘭縣", "yilan": "宜蘭縣",
    "花蓮": "花蓮縣", "花蓮縣": "花蓮縣", "hualien": "花蓮縣",
    "台東": "臺東縣", "臺東": "臺東縣", "臺東縣": "臺東縣", "taitung": "臺東縣",
    "澎湖": "澎湖縣", "澎湖縣": "澎湖縣", "penghu": "澎湖縣",
    "金門": "金門縣", "金門縣": "金門縣", "kinmen": "金門縣",
    "連江": "連江縣", "連江縣": "連江縣", "lienchiang": "連江縣",
}


class AttractionService:
    def __init__(self):
        self._cache: list[Attraction] | None = None

    def _load(self) -> list[Attraction]:
        if self._cache is None:
            raw = load_processed_attractions()
            self._cache = [self._normalize(a) for a in raw]
        return self._cache

    @staticmethod
    def _first_image(images) -> str | None:
        if not images:
            return None
        first = images[0]
        if isinstance(first, dict):
            return first.get("url") or first.get("image_url") or str(first)
        return str(first)

    @staticmethod
    def _normalize_city(city: str) -> str:
        key = city.strip().replace("台", "臺").lower()
        return CITY_NAME_MAP.get(key, city.strip())

    @staticmethod
    def _normalize(a: dict) -> Attraction:
        lat = a.get("latitude")
        lon = a.get("longitude")
        return Attraction(
            id=str(a.get("id", "")),
            name=a.get("name", ""),
            description=a.get("description"),
            city=a.get("city"),
            district=a.get("district"),
            category=a.get("category"),
            address=a.get("address"),
            coordinates=Coordinates(
                latitude=float(lat) if lat is not None else None,
                longitude=float(lon) if lon is not None else None,
            ),
            phone=a.get("phones", [None])[0] if a.get("phones") else None,
            website=a.get("website_url"),
            image_url=AttractionService._first_image(a.get("images")),
            source=a.get("source", ""),
            source_updated_at=a.get("last_updated"),
        )

    def search(self, req: AttractionSearchRequest) -> AttractionSearchResponse:
        items = self._load()

        if req.city:
            norm_city = self._normalize_city(req.city)
            items = [
                a
                for a in items
                if a.city
                and (
                    a.city == norm_city
                    or norm_city in a.city
                    or a.city in norm_city
                )
            ]
        if req.district:
            items = [a for a in items if a.district and req.district.lower() in a.district.lower()]
        if req.category:
            items = [a for a in items if a.category and req.category.lower() == a.category.lower()]
        if req.keyword:
            kw = req.keyword.lower()
            items = [
                a
                for a in items
                if kw in (a.name or "").lower()
                or kw in (a.description or "").lower()
                or kw in (a.city or "").lower()
                or kw in (a.district or "").lower()
            ]
        if req.has_coordinates is True:
            items = [a for a in items if a.coordinates.latitude is not None and a.coordinates.longitude is not None]
        elif req.has_coordinates is False:
            items = [a for a in items if a.coordinates.latitude is None or a.coordinates.longitude is None]

        total = len(items)
        page = items[req.offset : req.offset + req.limit]

        return AttractionSearchResponse(
            items=page,
            pagination=Pagination(total=total, limit=req.limit, offset=req.offset),
        )

    def get_by_id(self, attraction_id: str) -> Attraction | None:
        for a in self._load():
            if a.id == attraction_id:
                return a
        return None

    def filter_options(self) -> FilterOptionsResponse:
        items = self._load()
        cities = sorted({a.city for a in items if a.city})
        categories = sorted({a.category for a in items if a.category})
        districts = sorted({a.district for a in items if a.district})
        return FilterOptionsResponse(cities=cities, categories=categories, districts=districts)
