import { useState, useEffect } from "react";
import { useParams, Link } from "react-router-dom";
import { MapPin, Clock } from "lucide-react";
import { attractionService } from "@/services/index";
import { Attraction } from "@/types";
import { useFavoritesStore, useItineraryStore } from "@/stores";
import { AttractionMap } from "@/features/maps";

export default function AttractionDetailPage() {
  const { id } = useParams<{ id: string }>();
  const [attraction, setAttraction] = useState<Attraction | null>(null);
  const [loading, setLoading] = useState(true);
  const { addFavorite, removeFavorite, isFavorited } = useFavoritesStore();
  const { addToItinerary, removeFromItinerary, isInItinerary } = useItineraryStore();

  useEffect(() => {
    if (!id) return;
    attractionService.getDetail(id).then((r) => {
      const data = r.data.attraction || r.data;
      setAttraction(data);
      setLoading(false);
    }).catch(() => setLoading(false));
  }, [id]);

  if (loading) {
    return (
      <div className="max-w-4xl mx-auto px-4 py-12 text-center text-[#6B7280]">
        載入景點詳情中…
      </div>
    );
  }

  if (!attraction) {
    return (
      <div className="max-w-4xl mx-auto px-4 py-12 text-center">
        <h2 className="text-xl font-bold text-[#27332F]">景點不存在</h2>
        <Link to="/explore" className="btn-primary mt-4">返回景點列表</Link>
      </div>
    );
  }

  const hasCoords = attraction.latitude != null && attraction.longitude != null;

  return (
    <div className="max-w-6xl mx-auto px-4 sm:px-6 lg:px-8 py-6">
      <nav className="mb-6">
        <Link to="/explore" className="text-sm text-[#6B7280] hover:underline">← 返回景點列表</Link>
      </nav>

      <div className="grid lg:grid-cols-2 gap-6">
        <div className="lg:col-span-1">
          <div className="h-80 overflow-hidden rounded-xl bg-[#E9F0E9] relative mb-4">
            {attraction.images?.[0]?.url ? (
              <img src={attraction.images[0].url} alt={attraction.name} className="w-full h-full object-cover" />
            ) : (
              <div className="w-full h-full flex items-center justify-center text-[#D1D5DB]">
                <MapPin className="w-12 h-12" />
              </div>
            )}
          </div>

          <div className="space-y-3">
            <button
              onClick={() => {
                isFavorited(attraction.id || "") ? removeFavorite(attraction.id || "") : addFavorite(attraction);
              }}
              className={`w-full py-3 rounded-lg flex items-center justify-center gap-2 font-medium transition-colors ${
                isFavorited(attraction.id || "") ? "bg-[#183F35] text-white" : "bg-[#F7F8F5] text-[#27332F] border border-[#DCE3DD]"
              }`}
            >
              {isFavorited(attraction.id || "") ? "❌" : "⭐"} {isFavorited(attraction.id || "") ? "移除收藏" : "加入收藏"}
            </button>
            <button
              onClick={() => {
                isInItinerary(attraction.id || "") ? removeFromItinerary(attraction.id || "") : addToItinerary(attraction);
              }}
              className="w-full py-3 rounded-lg flex items-center justify-center gap-2 font-medium bg-white text-[#27332F] border border-[#DCE3DD] hover:bg-[#E9F0E9] transition-colors"
            >
              {isInItinerary(attraction.id || "") ? "❌" : "📅"} {isInItinerary(attraction.id || "") ? "移出行程" : "加入行程"}
            </button>
          </div>
        </div>

        <div className="lg:col-span-1">
          <h1 className="text-3xl font-bold text-[#27332F] mb-2">{attraction.name}</h1>
          <div className="flex items-center gap-2 text-sm text-[#6B7280] mb-4">
            <MapPin className="w-4 h-4" />
            <span>{attraction.city} {attraction.district || ""}</span>
            {attraction.category && (
              <span className="px-2 py-0.5 rounded text-xs font-medium bg-[#E9F0E9] text-[#0ea5e9]">
                {attraction.category}
              </span>
            )}
          </div>

          {attraction.description && (
            <div className="mb-6">
              <h3 className="font-semibold text-[#27332F] mb-2">簡介</h3>
              <p className="text-[#6B7280] leading-relaxed">{attraction.description}</p>
            </div>
          )}

          <div className="space-y-3 mb-6">
            {attraction.address && (
              <div className="flex items-start gap-3">
                <div className="w-6 h-6 rounded-full bg-[#E9F0E9] flex items-center justify-center text-xs text-[#0ea5e9] shrink-0">
                  📍
                </div>
                <div>
                  <div className="font-medium text-[#27332F]">地址</div>
                  <div className="text-sm text-[#6B7280]">{attraction.address}</div>
                </div>
              </div>
            )}
            {attraction.phones && attraction.phones.length > 0 && (
              <div className="flex items-start gap-3">
                <div className="w-6 h-6 rounded-full bg-[#E9F0E9] flex items-center justify-center text-xs text-[#0ea5e9] shrink-0">
                  📞
                </div>
                <div>
                  <div className="font-medium text-[#27332F]">電話</div>
                  <div className="text-sm text-[#6B7280]">{attraction.phones.join(", ")}</div>
                </div>
              </div>
            )}
            {attraction.visit_duration && (
              <div className="flex items-start gap-3">
                <div className="w-6 h-6 rounded-full bg-[#E9F0E9] flex items-center justify-center text-xs text-[#0ea5e9] shrink-0">
                  <Clock className="w-4 h-4" />
                </div>
                <div>
                  <div className="font-medium text-[#27332F]">建議停留</div>
                  <div className="text-sm text-[#6B7280]">{attraction.visit_duration}</div>
                </div>
              </div>
            )}
            {attraction.is_free === true && (
              <div className="flex items-start gap-3">
                <div className="w-6 h-6 rounded-full bg-[#E9F0E9] flex items-center justify-center text-xs text-[#0ea5e9] shrink-0">
                  💰
                </div>
                <div>
                  <div className="font-medium text-[#27332F]">費用</div>
                  <div className="text-sm text-[#6B7280]">免費</div>
                </div>
              </div>
            )}
          </div>

          {hasCoords && (
            <div className="h-80 rounded-xl border border-[#DCE3DD] mb-4">
              <AttractionMap
                attractions={[attraction]}
                height="100%"
              />
            </div>
          )}

          {attraction.website_url && (
            <a href={attraction.website_url} target="_blank" rel="noopener noreferrer" className="text-sm text-[#0ea5e9] hover:underline flex items-center gap-1">
              🌐 官方網站
            </a>
          )}
        </div>
      </div>
    </div>
  );
}
