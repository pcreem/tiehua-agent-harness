import { useState, useEffect, useCallback } from "react";
import { List, Trash2, Clock, MapPin } from "lucide-react";
import { useItineraryStore } from "@/stores";
import { Attraction } from "@/types";
import { transportService, itineraryService } from "@/services/index";
import { AttractionMap } from "@/features/maps";

export default function ItineraryPage() {
  const { itinerary, removeFromItinerary, reorderItinerary, clearItinerary, addToItinerary, isInItinerary } = useItineraryStore();
  const [dragIndex, setDragIndex] = useState<number | null>(null);
  const [routeSegments, setRouteSegments] = useState<Array<{ from: string; to: string; duration_min: number; distance_km: number }>>([]);
  const [routeLoading, setRouteLoading] = useState(false);
  const [sessionId, setSessionId] = useState<string>("");

  useEffect(() => {
    const sid = localStorage.getItem("taiwan-tourism-session") || crypto.randomUUID();
    localStorage.setItem("taiwan-tourism-session", sid);
    setSessionId(sid);
    fetchItineraries();
  }, []);

  const fetchItineraries = useCallback(async () => {
    if (!sessionId) return;
    try {
      const res = await itineraryService.list({ session_id: sessionId });
      const data = res.data || [];
      data.forEach((itin: any) => {
        (itin.items || []).forEach((item: any) => {
          const attraction: Attraction = {
            id: item.attraction_id,
            name: item.attraction_id,
            city: "",
            district: "",
            category: "",
            tags: [],
          };
          if (!isInItinerary(item.attraction_id)) {
            addToItinerary(attraction);
          }
        });
      });
    } catch (e) {
      console.error("fetch itineraries failed", e);
    }
  }, [sessionId, isInItinerary, addToItinerary]);

  useEffect(() => {
    computeRoute();
  }, [itinerary]);

  const computeRoute = useCallback(async () => {
    if (itinerary.length < 2) {
      setRouteSegments([]);
      return;
    }
    setRouteLoading(true);
    const segments: Array<{ from: string; to: string; duration_min: number; distance_km: number }> = [];
    try {
      for (let i = 0; i < itinerary.length - 1; i++) {
        const from = itinerary[i];
        const to = itinerary[i + 1];
        const res = await transportService.get({
          origin: from.name,
          destination: to.name,
          mode: "driving",
          language: "zh-TW",
        });
        const data = res.data;
        segments.push({
          from: from.name,
          to: to.name,
          duration_min: data.duration_min ?? 0,
          distance_km: data.distance_km ?? 0,
        });
      }
      setRouteSegments(segments);
    } catch (e) {
      console.error("route compute failed", e);
    } finally {
      setRouteLoading(false);
    }
  }, [itinerary]);

  if (itinerary.length === 0) {
    return (
      <div className="max-w-2xl mx-auto px-4 py-12 text-center">
        <div className="w-16 h-16 rounded-full bg-[#E9F0E9] flex items-center justify-center mx-auto mb-4">
          <List className="w-8 h-8 text-[#9CA3AF] mx-auto" />
        </div>
        <h2 className="text-xl font-bold text-[#27332F] mb-2">尚未有行程景點</h2>
        <p className="text-[#6B7280] mb-6">從「景點探索」或「AI 助理」頁面將景點加入行程。</p>
        <button className="btn-primary" onClick={() => window.location.href = "/explore"}>
          去探索景點
        </button>
      </div>
    );
  }

  const totalItems = itinerary.length;
  const totalDuration = routeSegments.reduce((sum, s) => sum + s.duration_min, 0);
  const totalDistance = routeSegments.reduce((sum, s) => sum + s.distance_km, 0);

  return (
    <div className="max-w-5xl mx-auto px-4 sm:px-6 lg:px-8 py-6">
      <div className="flex items-center justify-between mb-6">
        <div>
          <h1 className="text-2xl font-bold text-[#27332F]">我的行程</h1>
          <p className="text-[#6B7280]">{totalItems} 個景點 • 可調整順序</p>
        </div>
        <button
          onClick={clearItinerary}
          className="text-sm text-[#6B7280] hover:text-[#27332F] underline"
        >
          清空行程
        </button>
      </div>

      <div className="grid lg:grid-cols-12 gap-6">
        {/* 左側：行程列表（可拖曳排序） */}
        <div className="lg:col-span-7 space-y-3">
          {itinerary.map((item: any, index: number) => (
            <div
              key={item.id}
              className="card flex items-center justify-between group p-3"
              draggable={true}
              data-index={index}
              onDragStart={(_e: React.DragEvent) => setDragIndex(index)}
              onDragOver={(_e: React.DragEvent) => _e.preventDefault()}
              onDragEnd={() => setDragIndex(null)}
              onDrop={(_e: React.DragEvent) => {
                const target = _e.currentTarget as HTMLElement;
                const hoverIndex = target.dataset.index ? Number(target.dataset.index) : 0;
                if (dragIndex !== null && dragIndex !== hoverIndex) {
                  const newOrder = [...itinerary];
                  const [removed] = newOrder.splice(dragIndex, 1);
                  newOrder.splice(hoverIndex, 0, removed);
                  reorderItinerary(newOrder.map((i: any) => i.id || ""));
                }
                setDragIndex(null);
              }}
            >
              <div className="flex items-center gap-3 cursor-grab active:cursor-grabbing flex-1 min-w-0">
                <div className="w-8 h-8 rounded bg-[#E9F0E9] flex items-center justify-center text-[#6B7280] font-bold">
                  {index + 1}
                </div>
                <div className="flex-1 min-w-0">
                  <div className="font-semibold text-[#27332F] truncate">{item.name}</div>
                  <div className="text-xs text-[#6B7280]">{item.city} {item.district || ""}</div>
                  {item.visit_duration && (
                    <div className="text-xs text-[#0ea5e9] font-medium mt-0.5">
                      <Clock className="w-3 h-3 mr-1" /> 建議停留：{item.visit_duration}
                    </div>
                  )}
                  {index < itinerary.length - 1 && routeSegments[index] && (
                    <div className="text-xs text-[#6B7280] mt-1 flex items-center gap-1">
                      <MapPin className="w-3 h-3" />
                      至 {routeSegments[index].to} 約 {routeSegments[index].duration_min} 分鐘（{routeSegments[index].distance_km} 公里）
                    </div>
                  )}
                </div>
                <button
                  onClick={() => removeFromItinerary(item.id || "")}
                  className="p-2 text-[#6B7280] hover:text-[#dc2626] transition-colors"
                >
                  <Trash2 className="w-4 h-4" />
                </button>
              </div>
            </div>
          ))}
          {routeLoading && (
            <div className="text-center py-4 text-[#6B7280] text-sm">計算路線時間中…</div>
          )}
        </div>

        {/* 右側：地圖與摘要 */}
        <div className="lg:col-span-5 flex flex-col gap-4">
          <div className="card h-[400px]">
            <div className="p-3 border-b border-[#DCE3DD]">
              <h3 className="font-semibold text-[#27332F] text-sm">行程路線圖</h3>
            </div>
            <div className="h-[320px]">
              <AttractionMap
                attractions={itinerary as Attraction[]}
                route={itinerary as Attraction[]}
                height="100%"
                className="w-full h-full"
              />
            </div>
          </div>

          <div className="card p-4">
            <h3 className="font-semibold text-[#27332F] mb-3">行程摘要</h3>
            <div className="text-sm text-[#6B7280] space-y-2">
              <div className="flex justify-between">
                <span>景點數量：</span>
                <span className="font-medium">{totalItems}</span>
              </div>
              <div className="flex justify-between">
                <span>預估總交通時間：</span>
                <span className="font-medium">{totalDuration} 分鐘</span>
              </div>
              <div className="flex justify-between">
                <span>預估總交通距離：</span>
                <span className="font-medium">{totalDistance.toFixed(1)} 公里</span>
              </div>
              <div className="flex justify-between text-xs text-[#9CA3AF] mt-2">
                <span>提示：</span>
                <span>交通時間為 OSRM 估算（駕車模式），不包含即時路況。</span>
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
