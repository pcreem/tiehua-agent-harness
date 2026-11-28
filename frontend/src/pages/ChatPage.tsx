import { useState, useEffect, useRef, useCallback } from "react";
import { MapPin, Sun, Route, Plus, Loader2, X, MessageCircle } from "lucide-react";
import { useFavoritesStore, useItineraryStore } from "@/stores";
import { Attraction, ChatMessage } from "@/types";
import { useChatStream } from "@/hooks/useChatStream";

const MODE_LABELS: Record<string, string> = {
  driving: "開車",
  walking: "步行",
  cycling: "騎車",
};

export default function ChatPage() {
  const [input, setInput] = useState("");
  const [conversationId, setConversationId] = useState<string | undefined>(undefined);
  const scrollRef = useRef<HTMLDivElement | null>(null);
  const [agentStage, setAgentStage] = useState<string | null>(null);
  const [info, setInfo] = useState<{ weather?: any; transport?: any; attractions?: any[] }>({});

  const { addFavorite, removeFavorite, isFavorited } = useFavoritesStore();
  const { addToItinerary, removeFromItinerary, isInItinerary } = useItineraryStore();

  const { send: sendStream, abort, isStreaming, error } = useChatStream({
    onStatus: (stage) => setAgentStage(stage),
    onFinal: (_answer, convId) => {
      setConversationId(convId);
      setAgentStage(null);
    },
    onError: (_err) => {
      setAgentStage(null);
    },
  });

  const [messages, setMessages] = useState<ChatMessage[]>([]);

  const urlParams = new URLSearchParams(window.location.search);
  const initialQuery = urlParams.get("q") || "";

  useEffect(() => {
    if (initialQuery) {
      setInput(initialQuery);
      handleSendQuery(initialQuery);
      history.replaceState(null, "", window.location.pathname);
    }
    scrollRef.current?.scrollIntoView({ behavior: "smooth" });
  }, []);

  useEffect(() => {
    scrollRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages]);

  const handleSend = useCallback((e: React.FormEvent) => {
    e.preventDefault();
    if (!input.trim() || isStreaming) return;
    handleSendQuery(input);
  }, [input, isStreaming]);

  const handleSendQuery = useCallback(async (query: string) => {
    await sendStream(query, conversationId, (msg) => {
      setMessages((prev) => {
        const existing = prev.find((m) => m.id === msg.id);
        if (existing) {
          return prev.map((m) => (m.id === msg.id ? msg : m));
        }
        return [...prev, msg];
      });
    });
  }, [conversationId, sendStream]);

  const handleAbort = useCallback(() => {
    abort();
    setAgentStage(null);
  }, [abort]);

  const renderToolResult = (tr: any) => {
    const rd = tr.result || {};
    if (tr.name === "search_attractions" && rd.results) {
      setInfo((prev) => ({ ...prev, attractions: rd.results }));
      return (
        <div key={tr.name} className="mt-3 p-3 bg-[#F7F8F5] rounded-xl border border-[#DCE3DD]">
          <div className="flex items-center gap-2 mb-2">
            <MapPin className="w-4 h-4 text-[#0ea5e9]" />
            <span className="text-sm font-semibold text-[#27332F]">{rd.results.length} 個景點</span>
          </div>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            {rd.results.slice(0, 4).map((a: Attraction) => (
              <div key={a.id} className="p-2 bg-white rounded border border-[#DCE3DD] cursor-pointer hover:bg-[#E9F0E9]">
                <div className="flex items-center gap-2">
                  {a.images?.[0]?.url && (
                    <img src={a.images[0].url} alt={a.name} className="w-12 h-12 rounded object-cover" />
                  )}
                  <div>
                    <div className="text-sm font-bold text-[#27332F] truncate">{a.name}</div>
                    {a.district && <div className="text-xs text-[#6B7280]">{a.district}</div>}
                  </div>
                </div>
                <div className="mt-1 flex items-center gap-1">
                  <button
                    onClick={(e) => {
                      e.stopPropagation();
                      isFavorited(a.id || "") ? removeFavorite(a.id || "") : addFavorite(a);
                    }}
                    className={`p-1 rounded hover:bg-[#E9F0E9] ${isFavorited(a.id || "") ? "text-[#eab308]" : "text-[#6B7280]"}`}
                  >
                    <Plus className="w-4 h-4" />
                  </button>
                  <button
                    onClick={(e) => {
                      e.stopPropagation();
                      isInItinerary(a.id || "") ? removeFromItinerary(a.id || "") : addToItinerary(a);
                    }}
                    className={`p-1 rounded hover:bg-[#E9F0E9] ${isInItinerary(a.id || "") ? "text-[#0ea5e9]" : "text-[#6B7280]"}`}
                  >
                    <Route className="w-4 h-4" />
                  </button>
                </div>
              </div>
            ))}
          </div>
        </div>
      );
    }
    if (tr.name === "get_transport_info") {
      if (!rd.success) return null;
      setInfo((prev) => ({ ...prev, transport: rd }));
      return (
        <div key={tr.name} className="mt-3 p-3 bg-[#E0F2FE] rounded-xl border border-[#BAE6FD]">
          <div className="flex items-center gap-2 mb-2">
            <Route className="w-4 h-4 text-[#0ea5e9]" />
            <span className="text-sm font-semibold text-[#0c4a6e]">交通路線</span>
          </div>
          <div className="text-sm text-[#27332F]">
            {rd.origin} → {rd.destination}：{rd.distance_km} 公里，約 {rd.duration_min} 分鐘（{MODE_LABELS[rd.mode || "driving"]}）
          </div>
          {rd.route_summary && <p className="text-xs text-[#6B7280] mt-1">{rd.route_summary}</p>}
        </div>
      );
    }
    if (tr.name === "get_weather") {
      if (!rd.success) return null;
      setInfo((prev) => ({ ...prev, weather: rd }));
      return (
        <div key={tr.name} className="mt-3 p-3 bg-[#FEF3C7] rounded-xl border border-[#FDE047]">
          <div className="flex items-center gap-2 mb-2">
            <Sun className="w-4 h-4 text-[#d97706]" />
            <span className="text-sm font-semibold text-[#92400e]">天氣資訊</span>
          </div>
          <div className="text-sm text-[#27332F]">
            {rd.city}：{rd.weather_description}，{rd.temperature}°C，降雨機率 {rd.precipitation_probability}%
          </div>
        </div>
      );
    }
    return null;
  };

  return (
    <div className="flex flex-col h-[calc(100vh-16rem)] max-h-[calc(100vh-16rem)]">
      {agentStage && (
        <div className="px-4 sm:px-6 lg:px-8 pt-2">
          <div className="flex items-center gap-2 bg-[#E9F0E9] text-[#183F35] px-3 py-2 rounded-lg text-sm font-medium max-w-md mx-auto mb-4">
            <Loader2 className="w-4 h-4 animate-spin" />
            <span>AI 正在{agentStage}</span>
          </div>
        </div>
      )}
      <div className="flex-1 flex overflow-hidden">
        {/* 左側：對話歷史 */}
        <aside className="w-80 border-r border-[#DCE3DD] bg-[#F7F8F5] flex-shrink-0 hidden lg:flex flex-col">
          <div className="p-4 border-b border-[#DCE3DD]">
            <h3 className="font-semibold text-[#27332F] text-sm">對話歷史</h3>
            <p className="text-xs text-[#6B7280] mt-1">最近對話紀錄</p>
          </div>
          <div className="flex-1 overflow-y-auto p-2 space-y-2">
            {messages.length > 0 ? (
              messages
                .filter((m) => m.role === "user")
                .map((m) => (
                  <div
                    key={m.id}
                    className="p-2 rounded-lg border cursor-pointer hover:bg-[#E9F0E9] text-sm truncate"
                    onClick={() => {}}
                  >
                    <MessageCircle className="w-3 h-3 mr-2 inline text-[#6B7280]" />
                    {m.content.length > 30 ? m.content.slice(0, 30) + "…" : m.content}
                  </div>
                ))
            ) : (
              <div className="text-xs text-[#9CA3AF] text-center py-8">尚無對話紀錄</div>
            )}
          </div>
        </aside>

        {/* 中間：聊天訊息 */}
        <div className="flex-1 flex flex-col min-w-0">
          <div className="flex-1 overflow-y-auto p-4 sm:p-6 lg:p-8 scroll-smooth" ref={scrollRef}>
            {messages.length === 0 && !isStreaming && (
              <div className="flex flex-col items-center justify-center h-full text-[#6B7280]">
                <MapPin className="w-12 h-12 mb-4 opacity-50" />
                <p className="text-lg">歡迎使用台灣旅遊 AI 助理</p>
                <p className="text-sm mt-2">試試問：「從中正紀念堂開車到北投要多久？有什麼景點推薦嗎？」</p>
              </div>
            )}
            {messages.map((msg) => (
              <div
                key={msg.id}
                className={msg.role === "user" ? "flex justify-end" : "flex justify-start"}
              >
                <div className={`max-w-[85%] px-4 py-3 rounded-2xl ${
                  msg.role === "user"
                    ? "bg-[#183F35] text-white"
                    : "bg-white border border-[#DCE3DD] text-[#27332F]"
                }`}>
                  {msg.role === "assistant" && msg.status === "streaming" && (
                    <div className="flex items-center gap-2 mb-1">
                      <Loader2 className="w-3 h-3 animate-spin" />
                      <span className="text-xs font-medium text-[#6B7280]">AI 助理 回應中…</span>
                    </div>
                  )}
                  {msg.role === "assistant" && msg.status !== "streaming" && (
                    <div className="flex items-center gap-2 mb-1">
                      <span className="w-2 h-2 rounded-full bg-[#22c55e]" />
                      <span className="text-xs font-medium text-[#6B7280]">AI 助理</span>
                    </div>
                  )}
                  <div className="prose prose-sm max-w-none whitespace-pre-wrap break-words">{msg.content}</div>

                  {msg.role === "assistant" && msg.structuredData?.toolCalls && msg.structuredData.toolCalls.length > 0 && (
                    <div className="mt-3 pt-3 border-t border-[#DCE3DD]">
                      {msg.structuredData.toolCalls.map((tc: any, ti: number) => (
                        <div key={ti} className="mt-2 p-3 bg-[#F7F8F5] rounded-xl border border-[#DCE3DD]">
                          <div className="flex items-center gap-2 mb-2">
                            <span className="text-xs font-medium text-[#6B7280]">{tc.name}</span>
                          </div>
                        </div>
                      ))}
                    </div>
                  )}

                  {msg.role === "assistant" && msg.tool_results && msg.tool_results.length > 0 && (
                    <div className="mt-3 pt-3 border-t border-[#DCE3DD]">
                      {msg.tool_results.map(renderToolResult)}
                    </div>
                  )}
                </div>
              </div>
            ))}
            {error && (
              <div className="flex justify-center">
                <div className="bg-[#FEE2E2] border border-[#FCA5A5] text-[#dc2626] px-4 py-3 rounded-lg text-sm max-w-md mx-auto">
                  {error}
                  <button
                    onClick={() => {}}
                    className="ml-2 text-xs underline hover:text-[#991b1b]"
                  >
                    關閉
                  </button>
                </div>
              </div>
            )}
          </div>

          <div className="border-t border-[#DCE3DD] bg-white p-4 sm:p-6">
            <form onSubmit={handleSend} className="flex gap-3 max-w-4xl mx-auto">
              <input
                type="text"
                value={input}
                onChange={(e) => setInput(e.target.value)}
                placeholder="輸入旅遊問題...（例如：台北有什麼推薦景點？）"
                className="flex-1 px-4 py-3 rounded-xl border border-[#DCE3DD] focus:ring-2 focus:ring-[#0ea5e9] focus:border-transparent outline-none disabled:opacity-50"
                disabled={isStreaming}
              />
              <button
                type="submit"
                disabled={!input.trim() || isStreaming}
                className="btn-primary disabled:opacity-50"
                onClick={handleAbort}
              >
                {isStreaming ? (<> <X className="w-4 h-4 mr-2" /> 停止 </>) : "發送"}
              </button>
            </form>
          </div>
        </div>

        {/* 右側：地圖/天氣/行程資訊 */}
        <aside className="w-80 border-l border-[#DCE3DD] bg-[#F7F8F5] flex-shrink-0 hidden lg:flex flex-col">
          <div className="p-4 border-b border-[#DCE3DD]">
            <h3 className="font-semibold text-[#27332F] text-sm">即時資訊</h3>
          </div>
          <div className="flex-1 overflow-y-auto p-4 space-y-4">
            {info.weather && (
              <div className="p-3 bg-[#FEF3C7] rounded-xl border border-[#FDE047]">
                <div className="flex items-center gap-2 mb-2">
                  <Sun className="w-4 h-4 text-[#d97706]" />
                  <span className="text-sm font-semibold text-[#92400e]">天氣</span>
                </div>
                <div className="text-sm text-[#27332F]">
                  {info.weather.city}：{info.weather.weather_description}，{info.weather.temperature}°C
                </div>
              </div>
            )}
            {info.transport && (
              <div className="p-3 bg-[#E0F2FE] rounded-xl border border-[#BAE6FD]">
                <div className="flex items-center gap-2 mb-2">
                  <Route className="w-4 h-4 text-[#0ea5e9]" />
                  <span className="text-sm font-semibold text-[#0c4a6e]">交通</span>
                </div>
                <div className="text-sm text-[#27332F]">
                  {info.transport.origin} → {info.transport.destination}
                </div>
                <div className="text-xs text-[#6B7280] mt-1">
                  約 {info.transport.duration_min} 分鐘（{MODE_LABELS[info.transport.mode || "driving"]}）
                </div>
              </div>
            )}
            {info.attractions && info.attractions.length > 0 && (
              <div className="p-3 bg-[#F7F8F5] rounded-xl border border-[#DCE3DD]">
                <div className="flex items-center gap-2 mb-2">
                  <MapPin className="w-4 h-4 text-[#0ea5e9]" />
                  <span className="text-sm font-semibold text-[#27332F]">推薦景點</span>
                </div>
                <div className="space-y-2">
                  {info.attractions.slice(0, 3).map((a) => (
                    <div key={a.id} className="text-sm text-[#27332F] truncate">{a.name}</div>
                  ))}
                </div>
              </div>
            )}
            {!info.weather && !info.transport && !info.attractions && (
              <div className="text-xs text-[#9CA3AF] text-center py-8">資訊將在對話中顯示</div>
            )}
          </div>
        </aside>
      </div>
    </div>
  );
}
