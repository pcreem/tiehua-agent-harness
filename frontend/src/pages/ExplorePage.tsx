import { useState, useEffect, useCallback } from "react";
import { MapPin, Plus, Route } from "lucide-react";
import { attractionService } from "@/services/index";
import { Attraction, FilterOptionsResponse } from "@/types";
import { useFavoritesStore, useItineraryStore } from "@/stores";
import { Badge } from "@/components/ui";
import { AttractionMap } from "@/features/maps";

const REGION_CITIES: Record<string, string[]> = {
  north: ["臺北市", "新北市", "基隆市", "宜蘭縣", "桃園市", "新竹市", "新竹縣"],
  central: ["臺中市", "彰化縣", "南投縣", "雲林縣"],
  south: ["高雄市", "臺南市", "嘉義市", "嘉義縣", "屏東縣"],
  east: ["花蓮縣", "臺東縣"],
};

export default function ExplorePage() {
  const [city, setCity] = useState("");
  const [district, setDistrict] = useState("");
  const [category, setCategory] = useState("");
  const [keyword, setKeyword] = useState("");
  const [attractions, setAttractions] = useState<Attraction[]>([]);
  const [loading, setLoading] = useState(false);
  const [filters, setFilters] = useState<FilterOptionsResponse | null>(null);
  const [selectedAttraction, setSelectedAttraction] = useState<Attraction | null>(null);
  const { addFavorite, removeFavorite, isFavorited } = useFavoritesStore();
  const { addToItinerary, removeFromItinerary, isInItinerary } = useItineraryStore();

  const [initialized, setInitialized] = useState(false);

  useEffect(() => {
    attractionService.getFilters().then((r) => setFilters(r.data));
  }, []);

  // 從 URL query 同步初始篩選（支援 /explore?region=north&city=...）
  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const region = params.get("region");
    const urlCity = params.get("city") || "";
    const urlDistrict = params.get("district") || "";
    const urlCategory = params.get("category") || "";
    const urlKeyword = params.get("keyword") || "";

    if (region && REGION_CITIES[region] && !urlCity) {
      setCity(REGION_CITIES[region][0]);
    } else if (urlCity) {
      setCity(urlCity);
    }
    if (urlDistrict) setDistrict(urlDistrict);
    if (urlCategory) setCategory(urlCategory);
    if (urlKeyword) setKeyword(urlKeyword);
  }, []);

  // 將篩選條件寫入 URL（不刷新頁面）
  const syncUrl = useCallback(
    (c: string, d: string, cat: string, kw: string) => {
      const params = new URLSearchParams();
      if (c) params.set("city", c);
      if (d) params.set("district", d);
      if (cat) params.set("category", cat);
      if (kw) params.set("keyword", kw);
      const newSearch = params.toString();
      const newUrl = `${window.location.pathname}${newSearch ? "?" + newSearch : ""}`;
      window.history.replaceState(null, "", newUrl);
    },
    []
  );

  const search = async () => {
    setLoading(true);
    try {
      const res = await attractionService.search({
        city: city || undefined,
        district: district || undefined,
        category: category || undefined,
        keyword: keyword || undefined,
        language: "zh-TW",
        limit: 100,
      });
      let results = res.data.results || res.data.items || [];
      setAttractions(results);
      setSelectedAttraction(null);
      syncUrl(city, district, category, keyword);
    } catch (e) {
      console.error(e);
    } finally {
      setLoading(false);
    }
  };

  // 首次 mount 不自動搜尋（避免 city 為空字串導致空結果）；
  // 之後有任何篩選條件變動時再搜尋。
  useEffect(() => {
    if (!initialized) {
      setInitialized(true);
      return;
    }
    search();
  }, [city, district, category, keyword, initialized]);

  const handleAttractionClick = (a: Attraction) => {
    setSelectedAttraction(a);
  };

  const districts = filters?.districts || [];
  const cities = filters?.cities || [];
  const categories = filters?.categories || [];

  return (
    <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-6">
      <div className="flex flex-col lg:flex-row gap-6">
        <aside className="lg:w-[45%] flex-shrink-0">
          <div className="card sticky top-6 h-[calc(100vh-150px)] overflow-y-auto">
            <div className="p-4">
              <h3 className="font-semibold text-[#27332F] mb-4">篩選條件</h3>
              <div className="space-y-4">
                <div>
                  <label className="block text-sm font-medium text-[#6B7280] mb-2">縣市</label>
                  <select
                    value={city}
                    onChange={(e) => {
                      setCity(e.target.value);
                      setDistrict("");
                    }}
                    className="w-full px-3 py-2 border border-[#DCE3DD] rounded-lg text-sm focus:ring-2 focus:ring-[#0ea5e9] focus:border-transparent"
                  >
                    <option value="">全部縣市</option>
                    {cities.map((c) => (
                      <option key={c} value={c}>{c}</option>
                    ))}
                  </select>
                </div>
                <div>
                  <label className="block text-sm font-medium text-[#6B7280] mb-2">行政區</label>
                  <select
                    value={district}
                    onChange={(e) => setDistrict(e.target.value)}
                    className="w-full px-3 py-2 border border-[#DCE3DD] rounded-lg text-sm focus:ring-2 focus:ring-[#0ea5e9] focus:border-transparent"
                  >
                    <option value="">全部行政區</option>
                    {districts.map((d) => (
                      <option key={d} value={d}>{d}</option>
                    ))}
                  </select>
                </div>
                <div>
                  <label className="block text-sm font-medium text-[#6B7280] mb-2">類別</label>
                  <select
                    value={category}
                    onChange={(e) => setCategory(e.target.value)}
                    className="w-full px-3 py-2 border border-[#DCE3DD] rounded-lg text-sm focus:ring-2 focus:ring-[#0ea5e9] focus:border-transparent"
                  >
                    <option value="">全部類別</option>
                    {categories.map((c) => (
                      <option key={c} value={c}>{c}</option>
                    ))}
                  </select>
                </div>
                <div>
                  <label className="block text-sm font-medium text-[#6B7280] mb-2">關鍵字</label>
                  <input
                    type="text"
                    value={keyword}
                    onChange={(e) => setKeyword(e.target.value)}
                    placeholder="輸入景點名稱..."
                    className="w-full px-3 py-2 border border-[#DCE3DD] rounded-lg text-sm focus:ring-2 focus:ring-[#0ea5e9] focus:border-transparent"
                  />
                </div>
                <button
                  onClick={search}
                  className="btn-primary w-full"
                  disabled={loading}
                >
                  {loading ? "搜尋中..." : "搜尋景點"}
                </button>
              </div>
            </div>

            <div className="p-4 border-t border-[#DCE3DD]">
              <h3 className="font-semibold text-[#27332F] mb-4">搜尋結果</h3>
              <div className="space-y-3">
                {loading ? (
                  <div className="text-center py-10 text-[#6B7280]">搜尋中...</div>
                ) : attractions.length === 0 ? (
                  <div className="text-center py-10 text-[#6B7280]">
                    沒有找到符合條件的景點。請調整篩選條件再試一次。
                  </div>
                ) : (
                  <>
                    <div className="text-sm font-medium text-[#6B7280] mb-3">{attractions.length} 個景點</div>
                    {attractions.map((a) => (
                      <div
                        key={a.id}
                        onClick={() => handleAttractionClick(a)}
                        className={`p-3 rounded border cursor-pointer hover:bg-[#E9F0E9] transition-colors ${selectedAttraction?.id === a.id ? "border-[#0ea5e9] bg-[#E0F2FE]" : "border-transparent"}`}
                      >
                        <div className="h-24 overflow-hidden rounded-lg bg-[#E9F0E9] relative mb-2">
                          {a.images?.[0]?.url ? (
                            <img src={a.images[0].url} alt={a.name} className="w-full h-full object-cover" />
                          ) : (
                            <div className="w-full h-full flex items-center justify-center text-[#D1D5DB]">
                              <MapPin className="w-8 h-8" />
                            </div>
                          )}
                        </div>
                        <h3 className="font-semibold text-[#27332F] leading-tight">{a.name}</h3>
                        {a.district && (
                          <div className="text-xs text-[#6B7280] mb-1">{a.district}</div>
                        )}
                        <div className="flex flex-wrap gap-1 mb-3">
                          {a.tags?.slice(0, 3).map((tag: string) => (
                            <Badge key={tag}>{tag}</Badge>
                          ))}
                        </div>
                        <div className="flex items-center justify-between pt-2 border-t border-[#DCE3DD]">
                          <button
                            onClick={(e) => {
                              e.stopPropagation();
                              isFavorited(a.id || "") ? removeFavorite(a.id || "") : addFavorite(a);
                            }}
                            className={`p-1.5 rounded hover:bg-[#E9F0E9] transition-colors ${isFavorited(a.id || "") ? "text-[#eab308]" : "text-[#6B7280]"}`}
                          >
                            <Plus className="w-4 h-4" />
                          </button>
                          <button
                            onClick={(e) => {
                              e.stopPropagation();
                              isInItinerary(a.id || "") ? removeFromItinerary(a.id || "") : addToItinerary(a);
                            }}
                            className={`p-1.5 rounded hover:bg-[#E9F0E9] transition-colors ${isInItinerary(a.id || "") ? "text-[#0ea5e9]" : "text-[#6B7280]"}`}
                          >
                            <Route className="w-4 h-4" />
                          </button>
                        </div>
                      </div>
                    ))}
                  </>
                )}
              </div>
            </div>
          </div>
        </aside>

        <main className="flex-1">
          <div className="h-[calc(100vh-150px)]">
            <AttractionMap
              attractions={attractions}
              onAttractionClick={handleAttractionClick}
              height="100%"
              className="w-full h-full"
            />
          </div>
        </main>
      </div>
    </div>
  );
}
