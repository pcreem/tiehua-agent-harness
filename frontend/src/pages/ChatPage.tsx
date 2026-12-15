import { useState, useEffect, useRef, useCallback } from "react";
import { MapPin, Sun, Route, Loader2, X, AlertCircle, Activity } from "lucide-react";
import { Attraction, ChatMessage, Restaurant, Hotel } from "@/types";
import { useChatStream } from "@/hooks/useChatStream";
import { useUIStore } from "@/stores";
import { t } from "@/lib/i18n";
import MapView from "@/components/MapView";

type Language = "zh-TW" | "en" | "ja";

const MODE_LABELS: Record<Language, Record<string, string>> = {
  "zh-TW": { driving: "開車", walking: "步行", cycling: "騎車" },
  en: { driving: "Driving", walking: "Walking", cycling: "Cycling" },
  ja: { driving: "車で", walking: "歩いて", cycling: "自転車で" },
};

const ROLE_OPTIONS: Array<{ value: string; labelKey: string }> = [
  { value: "local_guide", labelKey: "local_guide" },
  { value: "professional_cs", labelKey: "professional_cs" },
  { value: "cultural_expert", labelKey: "cultural_expert" },
];

const ROLE_DESCRIPTION_KEYS: Record<string, string> = {
  local_guide: "role_local_guide_desc",
  professional_cs: "role_professional_cs_desc",
  cultural_expert: "role_cultural_expert_desc",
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
  const [info, setInfo] = useState<{ weather?: any; transport?: any; attractions?: any[]; restaurants?: any[]; hotels?: any[] }>({});
  const [role, setRole] = useState(() => {
    const urlParams = new URLSearchParams(window.location.search);
    return urlParams.get("role") || "local_guide";
  });
  const language = useUIStore((state) => state.language as Language);
  const [notice, setNotice] = useState<{ kind: "fallback" | "empty"; message: string } | null>(null);
  const renderedToolTypes = useRef<Set<string>>(new Set());

  // 使用者詢問的景點數量（從查詢中解析，預設 4）
  const [requestedAttractionCount, setRequestedAttractionCount] = useState(4);

  // 執行流程圖狀態
  const [executionPath, setExecutionPath] = useState<string[]>([]);
  const [nodeStatus, setNodeStatus] = useState<Map<string, { status: "pending" | "completed" | "failed"; attempt: number }>>(new Map());
  const [currentNode, setCurrentNode] = useState<string | null>(null);

  // 即時流程細節（由上到下展現完整流程，完成後保留）
  const [intentResult, setIntentResult] = useState<{ intent: string | null; city: string | null; language: string | null } | null>(null);
  const [safetyResult, setSafetyResult] = useState<{ inputBlocked: boolean; violations: any[]; outputBlocked: boolean } | null>(null);
  const [classificationResult, setClassificationResult] = useState<{ error_type: string | null; message: string | null; severity: string | null; retryable: boolean | null } | null>(null);
  const [feedbackResult, setFeedbackResult] = useState<Array<{ source: string; code: string; message: string; severity: string; actionable: boolean; metadata: any; timestamp: string }>>([]);

  // 評估結果與最終狀態（完成後保留顯示）
  const [evaluationResult, setEvaluationResult] = useState<{
    status: "passed" | "failed" | "fallback" | null;
    score: number | null;
    items: Array<{ name: string; passed: boolean; score: number | null; reason: string }>;
  } | null>(null);
  const [toolExecutions, setToolExecutions] = useState<Array<{ name: string; args: any; success: boolean; result: any }>>([]);

  // 重試決策與 fallback 資訊
  const [retryDecisionResult, setRetryDecisionResult] = useState<{
    decision: string | null;
    attempt: number | null;
    node: string | null;
    reason: string | null;
  }>({ decision: null, attempt: null, node: null, reason: null });

  // 點選的節點（用於顯示詳細資訊）
  const [selectedNode, setSelectedNode] = useState<string | null>(null);

  const { send: sendStream, abort, isStreaming } = useChatStream({
    onStatus: (stage) => setAgentStage(stage),
    onNodeStart: (node, attempt) => {
      setCurrentNode(node);
      setNodeStatus((prev) => {
        const next = new Map(prev);
        next.set(node, { status: "pending", attempt: attempt || 0 });
        return next;
      });
      setExecutionPath((prev) => (prev.includes(node) ? prev : [...prev, node]));
    },
    onNodeComplete: (node, attempt, data) => {
      setNodeStatus((prev) => {
        const next = new Map(prev);
        const cur = next.get(node);
        next.set(node, { status: "completed", attempt: attempt || (cur?.attempt || 0) });
        return next;
      });
      setCurrentNode(null);
      // 節點完成後即時更新詳情資料（從後端 node_completed 事件取得）
      if (node === "language_detection") {
        setIntentResult((prev) => {
          const current = prev || { intent: null, city: null, language: null };
          return {
            ...current,
            language: (data?.language ?? current.language ?? "zh-TW") as string,
          };
        });
      }
      if (node === "intent_classification") {
        setIntentResult((prev) => {
          const current = prev || { intent: null, city: null, language: null };
          return {
            ...current,
            intent: (data?.user_intent ?? current.intent ?? null) as string | null,
            city: (data?.city ?? current.city ?? null) as string | null,
            language: (data?.language ?? current.language ?? null) as string | null,
          };
        });
      }
      if (node === "safety_input_check" || node === "safety_output_check") {
        setSafetyResult((prev) => ({
          inputBlocked: data?.inputBlocked ?? prev?.inputBlocked ?? false,
          violations: data?.violations ?? prev?.violations ?? [],
          outputBlocked: data?.outputBlocked ?? prev?.outputBlocked ?? false,
        }));
      }
      if (node === "evaluation" && data?.evaluation) {
        const ev = data.evaluation;
        setEvaluationResult({
          status: (ev.status || "failed") as "passed" | "failed" | "fallback",
          score: ev.score ?? null,
          items: Array.isArray(ev.items)
            ? ev.items.map((it: any) => ({
                name: it.name || it.criterion || "",
                passed: Boolean(it.passed),
                score: it.score ?? null,
                reason: it.reason || it.message || "",
              }))
            : [],
        });
        // 保存評估失敗原因供 fallback 節點顯示
        const failedItems = Array.isArray(ev.items)
          ? ev.items.filter((it: any) => !it.passed)
          : [];
        if (failedItems.length > 0) {
          setRetryDecisionResult((prev) => ({
            ...prev,
            reason: failedItems.map((it: any) => it.reason || it.name).join("；"),
          }));
        }
      }
      if (node === "error_classification" && data?.errors) {
        const errors = Array.isArray(data.errors) ? data.errors : [];
        if (errors.length > 0) {
          const first = errors[0];
          setClassificationResult({
            error_type: first.error_type || first.code || null,
            message: first.message || null,
            severity: first.severity || null,
            retryable: first.retryable ?? null,
          });
        }
      }
      if (node === "feedback_builder" && data?.feedback) {
        const feedbacks = Array.isArray(data.feedback) ? data.feedback : [];
        setFeedbackResult(feedbacks.map((fb: any) => ({
          source: fb.source || "",
          code: fb.code || "",
          message: fb.message || "",
          severity: fb.severity || "",
          actionable: fb.actionable ?? true,
          metadata: fb.metadata || {},
          timestamp: fb.timestamp || "",
        })));
      }
    },
    onRetryDecision: (decision: string, attempt?: number, node?: string, data?: any) => {
      // 從後端數據中解析決策原因
      const decisionReason = data?.reason || data?.feedback || null;
      setRetryDecisionResult({
        decision: decision || null,
        attempt: attempt || null,
        node: node || null,
        reason: decisionReason,
      });
      if (decision === "retry") {
        setNodeStatus((prev) => {
          const next = new Map(prev);
          next.set(node || currentNode || "", { status: "pending", attempt: attempt || 0 });
          return next;
        });
        setCurrentNode(node || null);
      }
    },
    onToolStart: (name) => {
      setToolExecutions((prev) => {
        const exists = prev.find((t) => t.name === name);
        if (exists) return prev;
        return [...prev, { name, args: {}, success: false, result: null }];
      });
    },
    onToolEnd: (name, result) => {
      const success = result?.success !== false;
      setToolExecutions((prev) =>
        prev.map((t) =>
          t.name === name ? { ...t, success, result } : t
        )
      );
    },
    onEvaluation: (data) => {
      setEvaluationResult({
        status: (data.status || "failed") as "passed" | "failed" | "fallback",
        score: data.score ?? null,
        items: Array.isArray(data.items)
          ? data.items.map((it: any) => ({
              name: it.name || it.criterion || "",
              passed: Boolean(it.passed),
              score: it.score ?? null,
              reason: it.reason || it.message || "",
            }))
          : [],
      });
    },
    onFinal: (answer, convId, structuredData, status) => {
      setConversationId(convId);
      setAgentStage(null);
      setNotice(null);
      // 提取結構化資料到右側欄
      if (structuredData?.weather) setInfo((prev) => ({ ...prev, weather: structuredData.weather }));
      if (structuredData?.transport) setInfo((prev) => ({ ...prev, transport: structuredData.transport }));
      // 擷取意圖與安全結果，供左側欄節點詳情顯示
      setIntentResult({
        intent: structuredData?.user_intent || null,
        city: structuredData?.weather?.city || null,
        language: structuredData?.language || null,
      });
      setSafetyResult({
        inputBlocked: structuredData?.safety_violations?.some((v: any) => v.phase === "input") || false,
        violations: structuredData?.safety_violations || [],
        outputBlocked: structuredData?.safety_violations?.some((v: any) => v.phase === "output") || false,
      });
      if (status === "fallback") {
        setNotice({
          kind: "fallback",
          message: t(language, "chat_fallback_msg"),
        });
      } else if (!answer || !answer.trim()) {
        setNotice({
          kind: "empty",
          message: t(language, "chat_empty_msg"),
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
      window.history.replaceState(null, "", window.location.pathname);
    }
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [initialQuery]);

  // 訊息更新後自動捲動到底部
  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, safetyBlocked]);

  // 工具結果副作用：在 render 之後更新 info
  useEffect(() => {
    const latestAssistant = [...messages].reverse().find((m) => m.role === "assistant");
    if (!latestAssistant) return;
    const toolResults = latestAssistant.tool_results || [];
    const newInfo: { weather?: any; transport?: any; attractions?: any[]; restaurants?: any[]; hotels?: any[] } = {};
    for (const tr of toolResults) {
      const rd = tr.result || {};
      if (tr.name === "search_attractions" && rd.results) {
        newInfo.attractions = rd.results;
      }
      if (tr.name === "search_restaurants" && rd.results) {
        newInfo.restaurants = rd.results;
      }
      if (tr.name === "search_hotels" && rd.results) {
        newInfo.hotels = rd.results;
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
    setNotice(null);
    setEvaluationResult(null);
    setToolExecutions([]);
    setExecutionPath([]);
    setNodeStatus(new Map());
    setCurrentNode(null);
    setIntentResult(null);
    setSafetyResult(null);
    renderedToolTypes.current.clear();
    const countMatch = query.match(/(\d+)\s*個/);
    const parsedCount = countMatch ? parseInt(countMatch[1], 10) : 5;
    setRequestedAttractionCount(parsedCount > 0 ? parsedCount : 4);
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
    if (input) {
      handleSendQuery(input);
    }
  }, [input, handleSendQuery]);

  const renderToolResult = (tr: any) => {
    const rd = tr.result || {};
    // 同類型工具結果只渲染一次，避免重複卡片（例如 search_attractions 被多次呼叫）
    if (renderedToolTypes.current.has(tr.name)) {
      return null;
    }
    renderedToolTypes.current.add(tr.name);
    if (tr.name === "search_attractions" && rd.results) {
      return (
        <div key={tr.name} className="mt-3 p-3 bg-[#F7F8F5] rounded-xl border border-[#DCE3DD]">
          <div className="flex items-center gap-2 mb-2">
            <MapPin className="w-4 h-4 text-[#0ea5e9]" />
            <span className="text-sm font-semibold text-[#27332F]">景點推薦</span>
          </div>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
          {rd.results.slice(0, requestedAttractionCount).map((a: Attraction) => (
            <div
              key={a.id}
              className="p-2 bg-white rounded border border-[#DCE3DD] cursor-pointer hover:bg-[#E9F0E9] transition-colors"
            >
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
    if (tr.name === "search_restaurants" && rd.results) {
      return (
        <div key={tr.name} className="mt-3 p-3 bg-[#F7F8F5] rounded-xl border border-[#DCE3DD]">
          <div className="flex items-center gap-2 mb-2">
            <MapPin className="w-4 h-4 text-[#0ea5e9]" />
            <span className="text-sm font-semibold text-[#27332F]">{rd.count} 間餐廳</span>
          </div>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
          {rd.results.map((r: Restaurant) => (
            <div
              key={r.id}
              className="p-2 bg-white rounded border border-[#DCE3DD] cursor-pointer hover:bg-[#E9F0E9] transition-colors"
            >
              <div className="flex items-center gap-2">
                <div>
                  <div className="text-sm font-bold text-[#27332F] truncate max-w-[120px]">{r.name}</div>
                  {r.district && <div className="text-xs text-[#6B7280]">{r.district}</div>}
                  {r.category && <div className="text-xs text-[#6B7280]">{r.category}</div>}
                  {r.tel && <div className="text-xs text-[#6B7280]">電話 {r.tel}</div>}
                </div>
              </div>
            </div>
          ))}
          </div>
        </div>
      );
    }
    if (tr.name === "search_hotels" && rd.results) {
      return (
        <div key={tr.name} className="mt-3 p-3 bg-[#F7F8F5] rounded-xl border border-[#DCE3DD]">
          <div className="flex items-center gap-2 mb-2">
            <Sun className="w-4 h-4 text-[#0ea5e9]" />
            <span className="text-sm font-semibold text-[#27332F]">{rd.count} 間飯店</span>
          </div>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
          {rd.results.map((h: Hotel) => (
            <div
              key={h.id}
              className="p-2 bg-white rounded border border-[#DCE3DD] cursor-pointer hover:bg-[#E9F0E9] transition-colors"
            >
              <div className="flex items-center gap-2">
                <div>
                  <div className="text-sm font-bold text-[#27332F] truncate max-w-[120px]">{h.name}</div>
                  {h.district && <div className="text-xs text-[#6B7280]">{h.district}</div>}
                  {h.price_range && <div className="text-xs text-[#6B7280]">價位 {h.price_range}</div>}
                  {h.tel && <div className="text-xs text-[#6B7280]">電話 {h.tel}</div>}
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
            <span className="text-sm font-semibold text-[#0c4a6e]">{t(language, "chat_transport")}</span>
          </div>
          <div className="text-sm text-[#27332F]">
            {rd.origin} → {rd.destination}：{rd.distance_km} 公里，約 {rd.duration_min} 分鐘（{MODE_LABELS[language][String(rd.mode || "driving")]}）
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

  // 節點標籤映射
  const getNodeLabel = (node: string) => {
    const m: Record<string, string> = {
      language_detection: t(language, "node_language_detection"),
      intent_classification: t(language, "node_intent_classification"),
      safety_input_check: t(language, "node_safety_input_check"),
      agent_execution: t(language, "node_agent_execution"),
      safety_output_check: t(language, "node_safety_output_check"),
      evaluation: t(language, "node_evaluation"),
      error_classification: t(language, "node_error_classification"),
      feedback_builder: t(language, "node_feedback_builder"),
      retry_decision: t(language, "node_retry_decision"),
      human_review: t(language, "node_human_review"),
      fallback: t(language, "node_fallback"),
      finalize: t(language, "node_finalize"),
    };
    return m[node] || node;
  };

  // 節點詳情內容
  const getNodeDetail = (node: string) => {
    switch (node) {
      case "language_detection":
        return intentResult ? (
          <div className="mt-2 pt-2 border-t border-[#DCE3DD]">
            <div className="flex justify-between items-center">
              <span className="text-[#6B7280] text-[10px]">偵測語言</span>
              <span className="font-medium text-[10px]">{intentResult.language}</span>
            </div>
          </div>
        ) : null;
      case "intent_classification":
        return intentResult ? (
          <div className="mt-2 pt-2 border-t border-[#DCE3DD]">
            <div className="flex justify-between items-center">
              <span className="text-[#6B7280] text-[10px]">意圖</span>
              <span className="font-medium text-[10px] truncate max-w-[120px]">{intentResult.intent}</span>
            </div>
            <div className="flex justify-between items-center">
              <span className="text-[#6B7280] text-[10px]">城市</span>
              <span className="font-medium text-[10px]">{intentResult.city || "—"}</span>
            </div>
            <div className="flex justify-between items-center">
              <span className="text-[#6B7280] text-[10px]">語言</span>
              <span className="font-medium text-[10px]">{intentResult.language}</span>
            </div>
          </div>
        ) : null;
      case "safety_input_check":
        return safetyResult ? (
          <div className="mt-2 pt-2 border-t border-[#DCE3DD]">
            <div className="flex justify-between items-center">
              <span className="text-[#6B7280] text-[10px]">輸入安全</span>
              <span className={`font-medium text-[10px] ${safetyResult.inputBlocked ? "text-[#dc2626]" : "text-[#166534]"}`}>
                {safetyResult.inputBlocked ? "攔截" : "通過"}
              </span>
            </div>
            {safetyResult.violations.length > 0 && (
              <div className="mt-1">
                <span className="text-[10px] text-[#dc2626] block mb-1">違規：</span>
                {safetyResult.violations.map((v, i) => (
                  <div key={i} className="text-[10px] text-[#7f1d1d] truncate">{v.message || v.type}</div>
                ))}
              </div>
            )}
          </div>
        ) : null;
      case "agent_execution":
        return toolExecutions.length > 0 ? (
          <div className="mt-2 pt-2 border-t border-[#DCE3DD]">
            <span className="text-[#6B7280] text-[10px] block mb-1">工具呼叫：</span>
            {toolExecutions.map((t, i) => (
              <div key={i} className="flex justify-between items-center p-1 bg-[#F7F8F5] rounded">
                <span className="text-[10px] font-medium text-[#1E40AF] truncate">{t.name}</span>
                <span className={`text-[10px] font-medium ${t.success ? "text-[#166534]" : "text-[#dc2626]"}`}>
                  {t.success ? "成功" : "失敗"}
                </span>
              </div>
            ))}
          </div>
        ) : null;
      case "evaluation":
        return evaluationResult ? (
          <div className="mt-2 pt-2 border-t border-[#DCE3DD]">
            <div className="flex justify-between items-center mb-2">
              <span className="text-[#6B7280] text-[10px]">最終狀態</span>
              <span className={`font-medium text-[10px] ${evaluationResult.status === "passed" ? "text-[#166534]" : evaluationResult.status === "fallback" ? "text-[#92400e]" : "text-[#dc2626]"}`}>
                {evaluationResult.status}
              </span>
            </div>
            {evaluationResult.score !== null && (
              <div className="flex justify-between items-center mb-2">
                <span className="text-[#6B7280] text-[10px]">評分</span>
                <span className="font-medium text-[10px]">{evaluationResult.score}</span>
              </div>
            )}
            <div className="space-y-1">
              {evaluationResult.items.map((it, i) => (
                <div key={i} className="flex justify-between items-center p-1.5 rounded bg-[#F7F8F5]">
                  <div className="flex-1 min-w-0">
                    <span className="text-[10px] text-[#6B7280] truncate">{it.name}</span>
                    {it.reason && (
                      <div className="text-[9px] text-[#4B5563] mt-0.5">{it.reason}</div>
                    )}
                  </div>
                  <span className={`text-[10px] font-medium ${it.passed ? "text-[#166534]" : "text-[#dc2626]"}`}>
                    {it.passed ? "通過" : "失敗"}
                  </span>
                  {it.score !== null && (
                    <span className="text-[10px] text-[#6B7280] ml-1">{it.score}</span>
                  )}
                </div>
              ))}
            </div>
          </div>
        ) : null;
      case "retry_decision":
        return (
          <div className="mt-2 pt-2 border-t border-[#DCE3DD]">
            <div className="flex justify-between items-center">
              <span className="text-[#6B7280] text-[10px]">決策</span>
              <span className={`font-medium text-[10px] ${retryDecisionResult.decision === "retry" ? "text-[#92400e]" : retryDecisionResult.decision === "fallback" ? "text-[#dc2626]" : "text-[#166534]"}`}>
                {retryDecisionResult.decision || currentNode}
              </span>
            </div>
            {retryDecisionResult.attempt !== null && retryDecisionResult.attempt !== undefined && (
              <div className="flex justify-between items-center">
                <span className="text-[#6B7280] text-[10px]">嘗試次數</span>
                <span className="font-medium text-[10px]">{retryDecisionResult.attempt}</span>
              </div>
            )}
            {retryDecisionResult.node && (
              <div className="flex justify-between items-center">
                <span className="text-[#6B7280] text-[10px]">節點</span>
                <span className="font-medium text-[10px] truncate">{getNodeLabel(retryDecisionResult.node)}</span>
              </div>
            )}
            {retryDecisionResult.reason && (
              <div className="flex justify-between items-center mt-1">
                <span className="text-[#6B7280] text-[10px]">原因</span>
                <span className="font-medium text-[10px] truncate max-w-[140px]">{retryDecisionResult.reason}</span>
              </div>
            )}
            {retryDecisionResult.decision === "retry" && (
              <div className="flex justify-between items-center mt-1">
                <span className="text-[#6B7280] text-[10px]">行動</span>
                <span className="font-medium text-[10px] text-[#166534]">重新執行代理人</span>
              </div>
            )}
            {retryDecisionResult.decision === "fallback" && (
              <div className="flex justify-between items-center mt-1">
                <span className="text-[#6B7280] text-[10px]">行動</span>
                <span className="font-medium text-[10px] text-[#dc2626]">進入備援降級</span>
              </div>
            )}
            {retryDecisionResult.decision === "stop" && (
              <div className="flex justify-between items-center mt-1">
                <span className="text-[#6B7280] text-[10px]">行動</span>
                <span className="font-medium text-[10px] text-[#dc2626]">停止執行</span>
              </div>
            )}
          </div>
        );
      case "fallback":
        return (
          <div className="mt-2 pt-2 border-t border-[#DCE3DD]">
            <div className="flex justify-between items-center">
              <span className="text-[#6B7280] text-[10px]">模式</span>
              <span className="font-medium text-[10px] text-[#92400e]">備援降級</span>
            </div>
            {retryDecisionResult.reason && (
              <div className="flex justify-between items-center mt-1">
                <span className="text-[#6B7280] text-[10px]">觸發原因</span>
                <span className="font-medium text-[10px] truncate max-w-[140px]">{retryDecisionResult.reason}</span>
              </div>
            )}
            {retryDecisionResult.attempt !== null && retryDecisionResult.attempt !== undefined && (
              <div className="flex justify-between items-center">
                <span className="text-[#6B7280] text-[10px]">重試次數</span>
                <span className="font-medium text-[10px]">{retryDecisionResult.attempt}</span>
              </div>
            )}
            {evaluationResult?.score !== null && evaluationResult && (
              <div className="flex justify-between items-center mt-1">
                <span className="text-[#6B7280] text-[10px]">評估分數</span>
                <span className="font-medium text-[10px] text-[#dc2626]">{evaluationResult.score}</span>
              </div>
            )}
          </div>
        );
      case "finalize":
        return (
          <div className="mt-2 pt-2 border-t border-[#DCE3DD]">
            <div className="flex justify-between items-center">
              <span className="text-[#6B7280] text-[10px]">最終狀態</span>
              <span className="font-medium text-[10px]">{evaluationResult?.status || "—"}</span>
            </div>
          </div>
        );
      case "safety_output_check":
        return safetyResult ? (
          <div className="mt-2 pt-2 border-t border-[#DCE3DD]">
            <div className="flex justify-between items-center">
              <span className="text-[#6B7280] text-[10px]">輸出安全</span>
              <span className={`font-medium text-[10px] ${safetyResult.outputBlocked ? "text-[#dc2626]" : "text-[#166534]"}`}>
                {safetyResult.outputBlocked ? "攔截" : "通過"}
              </span>
            </div>
          </div>
        ) : null;
      case "error_classification":
        return classificationResult ? (
          <div className="mt-2 pt-2 border-t border-[#DCE3DD]">
            <div className="flex justify-between items-center">
              <span className="text-[#6B7280] text-[10px]">錯誤分類</span>
              <span className={`font-medium text-[10px] ${classificationResult.severity === "critical" ? "text-[#dc2626]" : classificationResult.severity === "error" ? "text-[#92400e]" : "text-[#166534]"}`}>
                {classificationResult.error_type || "未知錯誤"}
              </span>
            </div>
            {classificationResult.message && (
              <div className="flex justify-between items-center mt-1">
                <span className="text-[#6B7280] text-[10px]">訊息</span>
                <span className="font-medium text-[10px] truncate max-w-[140px]">{classificationResult.message}</span>
              </div>
            )}
            <div className="flex justify-between items-center mt-1">
              <span className="text-[#6B7280] text-[10px]">嚴重度</span>
              <span className="font-medium text-[10px]">{classificationResult.severity || "—"}</span>
            </div>
            <div className="flex justify-between items-center mt-1">
              <span className="text-[#6B7280] text-[10px]">可重試</span>
              <span className={`font-medium text-[10px] ${classificationResult.retryable ? "text-[#166534]" : "text-[#dc2626]"}`}>
                {classificationResult.retryable ? "是" : "否"}
              </span>
            </div>
          </div>
        ) : (
          <div className="mt-2 pt-2 border-t border-[#DCE3DD]">
            <div className="flex justify-between items-center">
              <span className="text-[#6B7280] text-[10px]">錯誤分類</span>
              <span className="font-medium text-[10px] text-[#92400e]">已分類</span>
            </div>
          </div>
        );
      case "feedback_builder": {
        const feedbacks = feedbackResult.length > 0 ? feedbackResult : (evaluationResult?.items.filter((it) => !it.passed) || []);
        return (
          <div className="mt-2 pt-2 border-t border-[#DCE3DD]">
            <div className="flex justify-between items-center">
              <span className="text-[#6B7280] text-[10px]">回饋建構</span>
              <span className="font-medium text-[10px] text-[#166534]">已產生</span>
            </div>
            {feedbacks.length > 0 && (
              <div className="space-y-1 mt-1">
                <span className="text-[#6B7280] text-[10px] block mb-1">回饋項目：</span>
                {feedbacks.map((fb: any, i) => (
                  <div key={i} className="flex justify-between items-center p-1 rounded bg-[#F7F8F5]">
                    <div className="flex-1 min-w-0">
                      <span className="text-[10px] text-[#6B7280] truncate max-w-[80px]">{fb.code || fb.name}</span>
                      <div className="text-[9px] text-[#4B5563] mt-0.5">{fb.message}</div>
                    </div>
                    <span className={`text-[10px] font-medium ${fb.severity === "critical" ? "text-[#dc2626]" : fb.severity === "error" ? "text-[#92400e]" : "text-[#166534]"}`}>
                      {fb.severity || "—"}
                    </span>
                    {fb.actionable !== undefined && (
                      <span className={`text-[10px] font-medium ${fb.actionable ? "text-[#166534]" : "text-[#dc2626]"}`}>
                        {fb.actionable ? "可處理" : "不可處理"}
                      </span>
                    )}
                  </div>
                ))}
              </div>
            )}
            {!feedbacks.length && (
              <div className="text-[10px] text-[#166534] mt-1">所有評估項目通過</div>
            )}
          </div>
        );
      }
      case "human_review":
        return (
          <div className="mt-2 pt-2 border-t border-[#DCE3DD]">
            <div className="flex justify-between items-center">
              <span className="text-[#6B7280] text-[10px]">人工審核</span>
              <span className="font-medium text-[10px] text-[#92400e]">等待中</span>
            </div>
          </div>
        );
      default:
        return null;
    }
  };

  return (
    <div className="flex flex-col flex-1 min-h-0">
      {/* AI 執行狀態橫幅 */}
      {agentStage && (
        <div className="px-4 sm:px-6 lg:px-8 pt-2">
          <div className="flex items-center gap-2 bg-[#E9F0E9] text-[#183F35] px-3 py-2 rounded-lg text-sm font-medium max-w-md mx-auto mb-4">
            <Loader2 className="w-4 h-4 animate-spin" />
            <span>AI 正在{agentStage}</span>
          </div>
        </div>
      )}

      {/* 三欄版面：左側流程監控 | 中間聊天區 | 右側即時資訊 */}
      <div className="flex-1 flex overflow-hidden">
        {/* 左側：執行流程監控（垂直佈局，完成後保留顯示） */}
        <aside className="w-80 border-r border-[#DCE3DD] bg-[#F7F8F5] flex-shrink-0 hidden lg:flex flex-col">
          <div className="p-4 border-b border-[#DCE3DD]">
            <h3 className="font-semibold text-[#27332F] text-sm">{t(language, "flow_panel_title")}</h3>
            <p className="text-xs text-[#6B7280] mt-1">{t(language, "flow_panel_desc")}</p>
          </div>
          <div className="flex-1 overflow-y-auto p-3 space-y-4">
            {/* 節點時間軸（垂直） */}
            <div className="space-y-2">
              <div className="flex items-center gap-2 mb-1">
                <Activity className="w-3 h-3 text-[#0ea5e9]" />
                <span className="text-xs font-medium text-[#27332F]">{t(language, "flow_path")}</span>
              </div>
              {executionPath.length === 0 ? (
                <div className="text-xs text-[#9CA3AF] text-center py-4">{t(language, "flow_no_path")}</div>
              ) : (
                <div className="space-y-2">
                  {executionPath.map((node, i) => {
                    const status = nodeStatus.get(node)?.status || "pending";
                    const attempt = nodeStatus.get(node)?.attempt || 0;
                    const isCurrent = currentNode === node && status === "pending";
                    const isExpanded = selectedNode === node;
                    const label = getNodeLabel(node);
                    return (
                      <div key={node} className="space-y-1">
                        <div
                          onClick={() => setSelectedNode(selectedNode === node ? null : node)}
                          className="flex items-center gap-2 px-2 py-2 rounded-lg border transition-colors cursor-pointer hover:bg-[#E9F0E9]"
                          style={{
                            backgroundColor: status === "completed" ? "#DCFCE7" : isCurrent ? "#DBEAFE" : "#E9F0E9",
                            borderColor: status === "completed" ? "#86EFAC" : isCurrent ? "#3B82F6" : "#DCE3DD",
                            color: status === "completed" ? "#166534" : isCurrent ? "#1E40AF" : "#27332F",
                          }}
                        >
                          <div className="w-6 h-6 rounded-full flex items-center justify-center text-xs font-bold"
                            style={{
                              backgroundColor: status === "completed" ? "#166534" : isCurrent ? "#3B82F6" : "#DCE3DD",
                              color: status === "completed" || isCurrent ? "#ffffff" : "#6B7280",
                            }}
                          >
                            {i + 1}
                          </div>
                          <div className="flex-1 min-w-0">
                            <div className="flex items-center justify-between">
                              <span className="text-xs font-medium text-[#27332F] truncate">{label}</span>
                              <span className="text-[10px] font-medium px-1.5 py-0.5 rounded"
                                style={{
                                  backgroundColor: status === "completed" ? "#DCFCE7/10" : isCurrent ? "#DBEAFE/10" : "#E9F0E9",
                                  color: status === "completed" ? "#166534" : isCurrent ? "#3B82F6" : "#6B7280",
                                }}
                              >
                                {status === "completed"
                                  ? t(language, "status_completed")
                                  : isCurrent
                                  ? t(language, "status_current")
                                  : t(language, "status_pending")}
                              </span>
                              {isExpanded && (
                                <span className="text-[10px] text-[#0ea5e9]">▲</span>
                              )}
                            </div>
                            {attempt > 0 && (
                              <div className="text-[10px] text-[#6B7280] mt-0.5">
                                第 {attempt} 次嘗試
                              </div>
                            )}
                          </div>
                          {i < executionPath.length - 1 && (
                            <div className="w-px h-3 bg-[#DCE3DD] mx-1" />
                          )}
                        </div>

                        {/* 節點詳情（在節點下方展開） */}
                        {isExpanded && (
                          <div className="ml-8 space-y-1.5 pt-1 border-l-2 border-[#DCE3DD]">
                            <div className="flex justify-between items-center pb-1 border-b border-[#DCE3DD]/50">
                              <span className="text-[#6B7280] text-[10px]">狀態</span>
                              <span className="font-medium text-[10px]">{nodeStatus.get(node)?.status || "pending"}</span>
                            </div>
                            {nodeStatus.get(node)?.attempt && nodeStatus.get(node)!.attempt > 0 && (
                              <div className="flex justify-between items-center">
                                <span className="text-[#6B7280] text-[10px]">嘗試次數</span>
                                <span className="font-medium text-[10px]">{nodeStatus.get(node)!.attempt}</span>
                              </div>
                            )}
                            {getNodeDetail(node)}
                          </div>
                        )}
                      </div>
                    );
                  })}
                </div>
              )}
              {currentNode && executionPath.length > 0 && (
                <div className="mt-1 text-xs text-[#0ea5e9] font-medium">
                  目前節點：{currentNode}
                </div>
              )}
            </div>
          </div>
        </aside>

        {/* 中間：聊天訊息區域 */}
        <main className="flex-1 flex flex-col min-w-0">
          <div className="flex-1 overflow-y-auto p-4 sm:p-6 lg:p-8 scroll-smooth min-h-[60vh]" ref={scrollRef}>
            {messages.length === 0 && !isStreaming && !safetyBlocked && (
              <div className="flex flex-col items-center justify-center h-full text-[#6B7280]">
                <MapPin className="w-12 h-12 mb-4 opacity-50" />
                <p className="text-lg">歡迎使用台灣旅遊 {t(language, "nav_chat")}</p>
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
                    : "bg-[#F7F8F5] text-[#27332F]"
                }`}
                >
                  {msg.role === "assistant" && msg.status !== "streaming" && (
                    <div className="flex items-center gap-2 mb-1">
                      {msg.status === "failed" ? (
                        <>
                          <span className="w-2 h-2 rounded-full bg-[#dc2626]" />
                          <span className="text-xs font-medium text-[#dc2626]">{t(language, "nav_chat")} 失敗</span>
                        </>
                      ) : (
                        <>
                          <span className="w-2 h-2 rounded-full bg-[#22c55e]" />
                          <span className="text-xs font-medium text-[#6B7280]">{t(language, "nav_chat")}</span>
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
          </div>

          {renderSafetyBlock()}
          {pageError && (
            <div className="flex justify-center">
              <div className="bg-[#FEE2E2] border border-[#FCA5A5] text-[#dc2626] px-4 py-3 rounded-lg text-sm max-w-md mx-auto">
                {pageError}
                <button
                  onClick={() => setPageError(null)}
                  className="ml-2 text-xs underline hover:text-[#991b1b]"
                >
                  {t(language, "chat_close")}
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
                  {t(language, "chat_retry")}
                </button>
              </div>
            </div>
          )}
          <div ref={bottomRef} />

          {/* 控制面板：角色 */}
          <div className="border-t border-[#DCE3DD] bg-[#F7F8F5] p-3 sm:p-4">
            <div className="flex flex-wrap items-center gap-3 text-xs sm:text-sm">
              <span className="text-[#6B7280] font-medium">{t(language, "chat_role_label")}</span>
              <select
                value={role}
                onChange={(e) => setRole(e.target.value)}
                className="px-2 py-1.5 rounded border border-[#DCE3DD] bg-white text-sm"
              >
                {ROLE_OPTIONS.map((o) => (
                  <option key={o.value} value={o.value}>
                    {t(language, o.labelKey)}
                  </option>
                ))}
              </select>
              <span className="text-xs text-[#6B7280] ml-2">
                {t(language, ROLE_DESCRIPTION_KEYS[role])}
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
                placeholder={t(language, "chat_placeholder")}
                className="flex-1 px-4 py-3 rounded-xl border border-[#DCE3DD] focus:ring-2 focus:ring-[#0ea5e9] focus:border-transparent outline-none disabled:opacity-50"
                disabled={isStreaming}
              />
              <button
                type="submit"
                disabled={!input.trim() || isStreaming}
                className="btn-primary disabled:opacity-50"
              >
                {isStreaming ? t(language, "chat_sending") : t(language, "chat_send")}
              </button>
              {isStreaming && (
                <button
                  type="button"
                  onClick={handleAbort}
                  className="px-4 py-3 rounded-xl border border-[#DCE3DD] bg-[#FEE2E2] text-[#dc2626] hover:bg-[#FECACA]"
                >
                  <X className="w-4 h-4 mr-2" /> {t(language, "chat_stop")}
                </button>
              )}
            </form>
          </div>
        </main>

        {/* 右側：即時資訊 */}
        <aside className="w-80 border-l border-[#DCE3DD] bg-[#F7F8F5] flex-shrink-0 hidden lg:flex flex-col">
          <div className="p-4 border-b border-[#DCE3DD]">
            <h3 className="font-semibold text-[#27332F] text-sm">{t(language, "chat_info_title")}</h3>
          </div>
          <div className="flex-1 overflow-y-auto p-4 space-y-4">
            {info.weather && (
              <div className="p-3 bg-[#FEF3C7] rounded-xl border border-[#FDE047]">
                <div className="flex items-center gap-2 mb-2">
                  <Sun className="w-4 h-4 text-[#d97706]" />
                  <span className="text-sm font-semibold text-[#92400e]">{t(language, "chat_weather")}</span>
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
                  <span className="text-sm font-semibold text-[#0c4a6e]">{t(language, "chat_transport")}</span>
                </div>
                <div className="text-sm text-[#27332F]">
                  {info.transport.origin} → {info.transport.destination}
                </div>
                <div className="text-xs text-[#6B7280] mt-1">
                  約 {info.transport.duration_min} 分鐘（{MODE_LABELS[language][String(info.transport.mode || "driving")]}）
                </div>
              </div>
            )}
            {info.attractions && info.attractions.length > 0 && (
              <div className="p-3 bg-[#F7F8F5] rounded-xl border border-[#DCE3DD]">
                <div className="flex items-center gap-2 mb-2">
                  <MapPin className="w-4 h-4 text-[#0ea5e9]" />
                  <span className="text-sm font-semibold text-[#27332F]">{t(language, "chat_attractions")}</span>
                </div>
                <div className="space-y-2">
                  {info.attractions.slice(0, requestedAttractionCount).map((a) => (
                    <div key={a.id} className="text-sm text-[#27332F] truncate">{a.name}</div>
                  ))}
                </div>
                {info.attractions.some((a) => a.latitude && a.longitude) && (
                  <div className="mt-3">
                    <MapView
                      attractions={info
                        .attractions.filter((a) => a.latitude && a.longitude)
                        .slice(0, requestedAttractionCount)}
                      height="200px"
                    />
                  </div>
                )}
              </div>
            )}
            {!info.weather && !info.transport && !info.attractions && (
              <div className="text-xs text-[#9CA3AF] text-center py-8">{t(language, "chat_info_empty")}</div>
            )}
          </div>
        </aside>
      </div>
    </div>
  );
}
