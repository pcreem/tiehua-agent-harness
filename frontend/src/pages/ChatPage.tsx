import { useState, useEffect, useRef, useCallback } from "react";
import { MapPin, Sun, Route, Loader2, X, MessageCircle, AlertCircle } from "lucide-react";
import { Attraction, ChatMessage } from "@/types";
import { useChatStream } from "@/hooks/useChatStream";

const MODE_LABELS: Record<string, string> = {
  driving: "開車",
  walking: "步行",
  cycling: "騎車",
};

const ROLE_OPTIONS: Array<{ value: string; label: string }> = [
  { value: "local_guide", label: "在地導遊" },
  { value: "professional_cs", label: "專業客服" },
  { value: "cultural_expert", label: "文化專家" },
];

const ROLE_DESCRIPTIONS: Record<string, string> = {
  local_guide: "在地朋友視角，語氣親切口語，適合一般旅遊建議。",
  professional_cs: "專業客服視角，條列式結構化，標註資料來源。",
  cultural_expert: "文化專家視角，說明景點背後的文化意義與故事。",
};

const LANGUAGE_OPTIONS: Array<{ value: string; label: string }> = [
  { value: "zh-TW", label: "繁體中文" },
  { value: "en", label: "English" },
  { value: "ja", label: "日本語" },
];

const LANGUAGE_DESCRIPTIONS: Record<string, string> = {
  "zh-TW": "使用繁體中文回答。",
  en: "Answer in English.",
  ja: "日本語で回答します。",
};

export default function ChatPage() {
  const [input, setInput] = useState("");
  const [conversationId, setConversationId] = useState<string | undefined>(undefined);
  const scrollRef = useRef<HTMLDivElement | null>(null);
  const bottomRef = useRef<HTMLDivElement | null>(null);
  const initialQueryHandled = useRef(false);
  const [agentStage, setAgentStage] = useState<string | null>(null);
  const [safetyBlocked, setSafetyBlocked] = useState<{ violations: any[]; answer: string } | null>(null);
  const [pageError, setPageError] = useState<string | null>(null);
  const [info, setInfo] = useState<{ weather?: any; transport?: any; attractions?: any[] }>({});
  const [role, setRole] = useState("local_guide");
  const [language, setLanguage] = useState("zh-TW");
  const [lastQuery, setLastQuery] = useState<string>("");
  const [notice, setNotice] = useState<{ kind: "fallback" | "empty"; message: string } | null>(null);

  const { send: sendStream, abort, isStreaming } = useChatStream({
    onStatus: (stage) => setAgentStage(stage),
    onFinal: (answer, convId, structuredData, status) => {
      setConversationId(convId);
      setAgentStage(null);
      setNotice(null);
      // 提取結構化資料到右側欄
      if (structuredData?.weather) setInfo((prev) => ({ ...prev, weather: structuredData.weather }));
      if (structuredData?.transport) setInfo((prev) => ({ ...prev, transport: structuredData.transport }));
      if (structuredData?.attraction_ids) {
        // attraction_ids 是 ID 列表，景點卡片由 tool_results 呈現
      }
      if (status === "fallback") {
        setNotice({
          kind: "fallback",
          message: "系統以備援模式回覆：答案可能未完全遵守您選擇的角色或語系，建議重新發送。",
        });
      } else if (!answer || !answer.trim()) {
        setNotice({
          kind: "empty",
          message: "未能取得回答，請重新發送或換個方式提問。",
        });
      }
    },
    onError: (err) => {
      setAgentStage(null);
      setPageError(err);
    },
    onSafetyBlock: (violations) => {
      setSafetyBlocked({ violations, answer: "" });
      setAgentStage(null);
    },
  });

  const [messages, setMessages] = useState<ChatMessage[]>([]);

  const urlParams = new URLSearchParams(window.location.search);
  const initialQuery = urlParams.get("q") || "";

  // 初始查詢：只處理一次（避免 StrictMode 重複觸發）
  useEffect(() => {
    if (initialQuery && !initialQueryHandled.current) {
      initialQueryHandled.current = true;
      setInput(initialQuery);
      handleSendQuery(initialQuery);
      // 清除 URL 參數，避免重新整理後重複觸發
      window.history.replaceState(null, "", window.location.pathname);
    }
    // 捲動到底部
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [initialQuery]);

  // 訊息更新後自動捲動到底部
  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, safetyBlocked]);

  // 工具結果副作用：在 render 之後更新 info（避免 render 期間呼叫 setState）
  useEffect(() => {
    const latestAssistant = [...messages].reverse().find((m) => m.role === "assistant");
    if (!latestAssistant) return;
    const toolResults = latestAssistant.tool_results || [];
    const newInfo: { weather?: any; transport?: any; attractions?: any[] } = {};
    for (const tr of toolResults) {
      const rd = tr.result || {};
      if (tr.name === "search_attractions" && rd.results) {
        newInfo.attractions = rd.results;
      }
      if (tr.name === "get_transport_info" && rd.success) {
        newInfo.transport = rd;
      }
      if (tr.name === "get_weather" && rd.success) {
        newInfo.weather = rd;
      }
    }
    setInfo((prev) => ({ ...prev, ...newInfo }));
  }, [messages]);

  const handleSend = useCallback((e: React.FormEvent) => {
    e.preventDefault();
    if (!input.trim() || isStreaming) return;
    handleSendQuery(input);
  }, [input, isStreaming]);

  const handleSendQuery = useCallback(async (query: string) => {
    setLastQuery(query);
    setNotice(null);
    await sendStream(query, conversationId, (msg) => {
      setMessages((prev) => {
        const existing = prev.find((m) => m.id === msg.id);
        if (existing) {
          return prev.map((m) => (m.id === msg.id ? msg : m));
        }
        return [...prev, msg];
      });
    }, role, language);
  }, [conversationId, sendStream, role, language]);

  const handleAbort = useCallback(() => {
    abort();
    setAgentStage(null);
  }, [abort]);

  const handleRetry = useCallback(() => {
    setNotice(null);
    if (lastQuery) {
      handleSendQuery(lastQuery);
    }
  }, [lastQuery, handleSendQuery]);

  const renderToolResult = (tr: any) => {
    const rd = tr.result || {};
    if (tr.name === "search_attractions" && rd.results) {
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
                    <div className="text-sm font-bold text-[#27332F] truncate max-w-[120px]">{a.name}</div>
                    {a.district && <div className="text-xs text-[#6B7280]">{a.district}</div>}
                  </div>
                </div>
              </div>
            ))}
          </div>
        </div>
      );
    }
    if (tr.name === "get_transport_info") {
      if (!rd.success) return null;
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

  // 安全攔截提示卡
  const renderSafetyBlock = () => {
    if (!safetyBlocked) return null;
    return (
      <div className="mt-3 p-4 bg-[#FEE2E2] border border-[#FCA5A5] rounded-xl text-sm">
        <div className="flex items-start gap-3">
          <AlertCircle className="w-5 h-5 text-[#dc2626] mt-0.5" />
          <div>
            <div className="font-semibold text-[#991b1b]">內容已被安全防護攔截</div>
            <p className="text-[#7f1d1d] mt-1 text-xs">
              偵測到 {safetyBlocked.violations.length} 個安全風險，已採用 fail-closed 原則不回覆。
            </p>
            <ul className="text-xs text-[#7f1d1d] mt-2 space-y-1">
              {safetyBlocked.violations.map((v, i) => (
                <li key={i}>{v.message || v.type}</li>
              ))}
            </ul>
          </div>
        </div>
      </div>
    );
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
            {messages.length === 0 && !isStreaming && !safetyBlocked && (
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
                      {msg.status === "failed" ? (
                        <>
                          <span className="w-2 h-2 rounded-full bg-[#dc2626]" />
                          <span className="text-xs font-medium text-[#dc2626]">AI 助理 失敗</span>
                        </>
                      ) : (
                        <>
                          <span className="w-2 h-2 rounded-full bg-[#22c55e]" />
                          <span className="text-xs font-medium text-[#6B7280]">AI 助理</span>
                        </>
                      )}
                    </div>
                  )}
                  <div className="prose prose-sm max-w-none whitespace-pre-wrap break-words">
                    {msg.status === "failed" && msg.structuredData?.error ? (
                      <div className="text-[#dc2626] font-medium">{msg.structuredData.error}</div>
                    ) : (
                      msg.content
                    )}
                  </div>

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
            {renderSafetyBlock()}
            {pageError && (
              <div className="flex justify-center">
                <div className="bg-[#FEE2E2] border border-[#FCA5A5] text-[#dc2626] px-4 py-3 rounded-lg text-sm max-w-md mx-auto">
                  {pageError}
                  <button
                    onClick={() => setPageError(null)}
                    className="ml-2 text-xs underline hover:text-[#991b1b]"
                  >
                    關閉
                  </button>
                </div>
              </div>
              )}
              {notice && (
                <div className="flex justify-center">
                  <div className="bg-[#FEF3C7] border border-[#FDE047] text-[#92400e] px-4 py-3 rounded-lg text-sm max-w-md mx-auto">
                    {notice.message}
                    <button
                      onClick={handleRetry}
                      className="ml-2 text-xs underline font-medium hover:text-[#b45309]"
                    >
                      重新發送
                    </button>
                  </div>
                </div>
              )}
              <div ref={bottomRef} />
          </div>

          {/* 控制面板：角色 / 語系 */}
          <div className="border-t border-[#DCE3DD] bg-[#F7F8F5] p-3 sm:p-4">
            <div className="flex flex-wrap items-center gap-3 text-xs sm:text-sm">
              <span className="text-[#6B7280] font-medium">角色：</span>
              <select
                value={role}
                onChange={(e) => setRole(e.target.value)}
                className="px-2 py-1.5 rounded border border-[#DCE3DD] bg-white text-sm"
              >
                {ROLE_OPTIONS.map((o) => (
                  <option key={o.value} value={o.value}>
                    {o.label}
                  </option>
                ))}
              </select>
              <span className="text-xs text-[#6B7280] ml-2">
                {ROLE_DESCRIPTIONS[role]}
              </span>
              <span className="text-[#6B7280] font-medium">語系：</span>
              <select
                value={language}
                onChange={(e) => setLanguage(e.target.value)}
                className="px-2 py-1.5 rounded border border-[#DCE3DD] bg-white text-sm"
              >
                {LANGUAGE_OPTIONS.map((o) => (
                  <option key={o.value} value={o.value}>
                    {o.label}
                  </option>
                ))}
              </select>
              <span className="text-xs text-[#6B7280] ml-2">
                {LANGUAGE_DESCRIPTIONS[language]}
              </span>
            </div>
          </div>

          {/* 輸入區 */}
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
              >
                {isStreaming ? "處理中…" : "發送"}
              </button>
              {isStreaming && (
                <button
                  type="button"
                  onClick={handleAbort}
                  className="px-4 py-3 rounded-xl border border-[#DCE3DD] bg-[#FEE2E2] text-[#dc2626] hover:bg-[#FECACA]"
                >
                  <X className="w-4 h-4 mr-2" /> 停止
                </button>
              )}
            </form>
          </div>
        </div>

        {/* 右側：即時資訊 */}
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
