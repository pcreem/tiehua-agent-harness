"""Weather service (spec Section 6 / 7)."""

from app.integrations.open_meteo import OpenMeteoClient
from app.schemas.weather import WeatherData, WeatherRequest, WeatherResponse

# Chinese city name -> English name for Open-Meteo geocoding
CITY_NAME_MAP = {
    "台北": "Taipei", "臺北": "Taipei", "台北市": "Taipei", "臺北市": "Taipei",
    "新北": "New Taipei", "新北市": "New Taipei",
    "桃園": "Taoyuan", "桃園市": "Taoyuan",
    "台中": "Taichung", "臺中": "Taichung", "台中市": "Taichung", "臺中市": "Taichung",
    "台南": "Tainan", "臺南": "Tainan", "台南市": "Tainan", "臺南市": "Tainan",
    "高雄": "Kaohsiung", "高雄市": "Kaohsiung",
    "基隆": "Keelung", "基隆市": "Keelung",
    "新竹": "Hsinchu", "新竹市": "Hsinchu", "新竹縣": "Hsinchu County",
    "苗栗": "Miaoli", "苗栗縣": "Miaoli County",
    "彰化": "Changhua", "彰化縣": "Changhua County",
    "南投": "Nantou", "南投縣": "Nantou County",
    "雲林": "Yunlin", "雲林縣": "Yunlin County",
    "嘉義": "Chiayi", "嘉義市": "Chiayi", "嘉義縣": "Chiayi County",
    "屏東": "Pingtung", "屏東縣": "Pingtung County",
    "宜蘭": "Yilan", "宜蘭縣": "Yilan County",
    "花蓮": "Hualien", "花蓮縣": "Hualien County",
    "台東": "Taitung", "臺東": "Taitung", "台東縣": "Taitung County", "臺東縣": "Taitung County",
    "澎湖": "Penghu", "澎湖縣": "Penghu County",
    "金門": "Kinmen", "金門縣": "Kinmen County",
    "連江": "Lienchiang", "連江縣": "Lienchiang County",
}


class WeatherService:
    def __init__(self, client: OpenMeteoClient | None = None):
        self.client = client or OpenMeteoClient()

    async def get_weather(self, req: WeatherRequest) -> WeatherResponse:
        """Resolve a city to coordinates, then fetch weather."""
        city_key = req.city.strip().replace("台", "臺")
        geo_city = CITY_NAME_MAP.get(city_key)
        # Handle "City + District" inputs (e.g. "臺北市士林區") by matching the
        # longest known city prefix before delegating to Open-Meteo geocoding.
        if geo_city is None:
            for known_city in sorted(CITY_NAME_MAP.keys(), key=len, reverse=True):
                if city_key.startswith(known_city):
                    geo_city = CITY_NAME_MAP[known_city]
                    break
        if geo_city is None:
            geo_city = req.city
        geo = await self.client.geocode_city(geo_city, language=req.language)
        data: WeatherData = await self.client.get_weather(geo["latitude"], geo["longitude"])

        desc = "未知"
        if data.weather_code is not None:
            code = int(data.weather_code)
            desc = {
                0: "晴朗", 1: "晴朗", 2: "多雲", 3: "多雲", 45: "多雲", 48: "多雲",
                51: "雨", 53: "雨", 55: "雨", 56: "雨", 57: "雨",
                61: "雨", 63: "雨", 65: "雨", 66: "雨", 67: "雨",
                71: "雪", 73: "雪", 75: "雪", 77: "雪",
                80: "雨", 81: "雨", 82: "雨", 85: "雪", 86: "雪",
                95: "雷暴", 96: "雷暴", 99: "雷暴",
            }.get(code, "未知")

        daily_max = data.precipitation_probability if data.precipitation_probability is not None else 0.0

        return WeatherResponse(
            city=geo["city"],
            weather_description=desc,
            temperature=data.temperature if data.temperature is not None else 0.0,
            precipitation_probability=data.precipitation_probability if data.precipitation_probability is not None else 0.0,
            daily_precipitation_probability_max=daily_max,
            data_time=data.forecast_time or data.fetched_at,
            language=req.language,
            coordinates=data.coordinates if hasattr(data, "coordinates") else None,
        )
