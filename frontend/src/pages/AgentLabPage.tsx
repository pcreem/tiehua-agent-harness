import { useState, useEffect, useCallback } from "react";
import { Activity, CheckCircle, RefreshCw, Clock, Terminal, LayoutList, BarChart3, RotateCw } from "lucide-react";
import { agentService } from "@/services/index";

const TABS = [
  { key: "overview", label: "執行紀錄", icon: BarChart3 },
  { key: "trace", label: "流程追蹤", icon: Terminal },
  { key: "tools", label: "工具資料", icon: LayoutList },
  { key: "evaluator", label: "回答評估", icon: CheckCircle },
  { key: "retry", label: "重新執行", icon: RotateCw },
];

export default function AgentLabPage() {
  const [metrics, setMetrics] = useState<any>(null);
  const [runs, setRuns] = useState<any[]>([]);
  const [selectedRun, setSelectedRun] = useState<any>(null);
  const [activeTab, setActiveTab] = useState("overview");
  const [loading, setLoading] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);
  const [runsError, setRunsError] = useState<string | null>(null);
  const [metricsError, setMetricsError] = useState<string | null>(null);
  const [copiedToolIds, setCopiedToolIds] = useState<Set<string>>(new Set());
  const [traces, setTraces] = useState<any[]>([]);
  const [tools, setTools] = useState<any[]>([]);
  const [evaluation, setEvaluation] = useState<any>(null);
  const [tracesLoading, setTracesLoading] = useState(false);
  const [toolsLoading, setToolsLoading] = useState(false);
  const [evalLoading, setEvalLoading] = useState(false);

  useEffect(() => {
    fetchMetrics();
    fetchRuns();
  }, []);

  const fetchMetrics = async () => {
    try {
      const res = await agentService.getMetrics();
      setMetrics(res.data);
      setMetricsError(null);
    } catch (e) {
      console.error(e);
      setMetricsError("無法載入執行統計，請確認後端服務正常。");
    }
  };

  const fetchRuns = async () => {
    try {
      const res = await agentService.getRuns({ limit: 20 });
      setRuns(res.data?.items || []);
      setRunsError(null);
    } catch (e) {
      console.error(e);
      setRunsError("無法載入執行紀錄，請確認後端服務正常。");
    }
  };

  const loadRunDetail = useCallback(async (runId: string) => {
    setTracesLoading(true);
    setToolsLoading(true);
    setEvalLoading(true);
    try {
      const [tRes, tlRes, eRes] = await Promise.all([
        agentService.getRunTraces(runId),
        agentService.getRunTools(runId),
        agentService.getRunEvaluation(runId),
      ]);
      setTraces(tRes.data || []);
      setTools(tlRes.data || []);
      setEvaluation(eRes.data || null);
    } catch (e) {
      console.error(e);
    } finally {
      setTracesLoading(false);
      setToolsLoading(false);
      setEvalLoading(false);
    }
  }, []);

  useEffect(() => {
    if (selectedRun?.run_id) {
      loadRunDetail(selectedRun.run_id);
    } else {
      setTraces([]);
      setTools([]);
      setEvaluation(null);
    }
  }, [selectedRun, loadRunDetail]);

  const rerunSelected = async () => {
    if (!selectedRun?.run_id) return;
    setLoading(true);
    setActionError(null);
    try {
      const res = await agentService.retryRun(selectedRun.run_id);
      const full = await agentService.getRun(res.data.run_id);
      setSelectedRun(full.data);
      await Promise.all([fetchRuns(), fetchMetrics()]);
    } catch (e) {
      console.error(e);
      setActionError("重新執行失敗，請確認後端服務正常後再試一次。");
    } finally {
      setLoading(false);
    }
  };

  const handleCopy = (toolId: string, text: string) => {
    navigator.clipboard.writeText(text);
    setCopiedToolIds((prev) => new Set([...prev, toolId]));
    setTimeout(() => {
      setCopiedToolIds((prev) => {
        const next = new Set(prev);
        next.delete(toolId);
        return next;
      });
    }, 1500);
  };

  const statusColor = (status: string) => {
    switch (status) {
      case "passed": return "bg-[#DCFCE7] text-[#16a34a]";
      case "failed": return "bg-[#FEE2E2] text-[#dc2626]";
      case "fallback": return "bg-[#FEF3C7] text-[#d97706]";
      case "running": return "bg-[#DBEAFE] text-[#1e40af]";
      default: return "bg-[#E9F0E9] text-[#27332F]";
    }
  };

  // 評估項目通過條件說明
  const evalCriterionDesc = (name: string) => {
    const descMap: Record<string, string> = {
      tool_called: "必要工具是否已呼叫（例如天氣、景點、住宿等查詢工具）。未呼叫必要工具會失敗。",
      tool_success: "工具執行是否成功（工具回傳 success=true）。工具執行失敗會失敗。",
      parameter_accuracy: "工具傳入的參數是否準確（城市名稱、價格範圍等必須與使用者查詢一致）。",
      answer_completeness: "回答是否完整（內容不為空、不是簡短無實質的回覆）。",
      groundedness: "回答內容是否基於工具回傳的真實資料，未編造資訊。",
      requirement_matching: "回答是否滿足使用者的具體需求（如室內、雨天、情侶、2-3小時等條件）。",
      rain_suitability: "若查詢涉及雨天，景點推薦是否適合室內參觀，未建議戶外景點。",
    };
    return descMap[name] || "";
  };

  return (
    <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-4">

      {(runsError || metricsError || actionError) && (
        <div role="alert" className="mb-4 rounded-lg border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700">
          {[runsError, metricsError, actionError].filter(Boolean).join(" ")}
        </div>
      )}

      <details className="mb-4 rounded-lg border border-[#DCE3DD] bg-white px-4 py-3">
        <summary className="cursor-pointer text-sm font-medium text-[#27332F]">
          查看執行統計（此環境歷史紀錄，非固定測試集指標）
        </summary>
        <div className="grid grid-cols-2 md:grid-cols-4 gap-3 my-3">
          {[
            { label: "總執行次數", value: metrics ? metrics.total_runs : "—", color: "text-[#6B7280]", icon: Activity },
            { label: "成功率", value: metrics ? `${metrics.success_rate}%` : "—", color: "text-[#16a34a]", icon: CheckCircle },
            { label: "重試率", value: metrics ? `${metrics.retry_rate}%` : "—", color: "text-[#d97706]", icon: RefreshCw },
            { label: "平均耗時", value: metrics ? `${metrics.average_duration_ms} ms` : "—", color: "text-[#0ea5e9]", icon: Clock },
          ].map((m) => (
            <div key={m.label} className="card p-3">
              <div className="flex items-center justify-between mb-1">
                <span className="text-sm text-[#6B7280]">{m.label}</span>
                <span className={`w-4 h-4 ${m.color}`}><m.icon className="w-4 h-4" /></span>
              </div>
              <div className="text-xl font-bold text-[#27332F]">{m.value}</div>
            </div>
          ))}
        </div>
        <div className="text-xs text-[#6B7280] mt-3">
          統計來自此環境 SQLite `agent_runs` 歷史紀錄，可能包含開發操作；不等同固定測試集品質分數。<br />
          • 總執行次數：所有 Agent Run 筆數。<br />
          • 成功率：`status = "passed"` 筆數 &#247; 總次數 &#215; 100%。<br />
          • 重試率：`retry_count &gt; 0` 筆數 &#247; 總次數 &#215; 100%。<br />
          • 平均耗時：有 `duration_ms` 執行的平均值（毫秒）。
        </div>
      </details>

      <div className="flex gap-1 mb-4 border-b border-[#DCE3DD]">
        {TABS.map((t) => (
          <button
            key={t.key}
            onClick={() => setActiveTab(t.key)}
            className={`px-3 py-1.5 text-sm font-medium border-b-2 transition-colors ${
              activeTab === t.key
                ? "border-[#0ea5e9] text-[#0ea5e9] bg-[#E0F2FE]"
                : "text-[#6B7280] hover:text-[#27332F] hover:bg-[#F7F8F5]"
            }`}
          >
            <t.icon className="w-3.5 h-3.5 mr-1" /> {t.label}
          </button>
        ))}
      </div>

      <div className="space-y-4">
        {activeTab === "overview" && (
          <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
            <div className="lg:col-span-2 card">
              <h3 className="font-semibold text-[#27332F] mb-2">執行紀錄</h3>
              <div className="overflow-x-auto">
                <table className="w-full text-sm">
                  <thead>
                    <tr className="border-b border-[#DCE3DD]">
                      <th className="text-left pb-1 text-[#6B7280]">查詢</th>
                      <th className="text-left pb-1 text-[#6B7280]">狀態</th>
                      <th className="text-left pb-1 text-[#6B7280]">耗時</th>
                      <th className="text-left pb-1 text-[#6B7280]">工具</th>
                      <th className="text-left pb-1 text-[#6B7280]">重試</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[#DCE3DD]">
                    {runs.length === 0 ? (
                      <tr><td colSpan={5} className="p-3 text-center text-[#6B7280]">{runsError || "尚無執行紀錄"}</td></tr>
                    ) : (
                      runs.map((run) => (
                        <tr key={run.run_id} onClick={() => setSelectedRun(run)} className="hover:bg-[#E9F0E9] cursor-pointer group">
                          <td className="p-1 truncate max-w-[160px]">{run.query}</td>
                          <td className="p-1"><span className={`px-2 py-0.5 rounded text-xs font-medium ${statusColor(run.status)}`}>{run.status}</span></td>
                          <td className="p-1">{run.duration_ms} ms</td>
                          <td className="p-1">{run.tool_calls?.length || 0}</td>
                          <td className="p-1">{run.retry_count || 0}</td>
                        </tr>
                      ))
                    )}
                  </tbody>
                </table>
              </div>
            </div>
            <div className="lg:col-span-1 card p-3">
              <h3 className="font-semibold text-[#27332F] mb-2">快速操作</h3>
              <div className="space-y-2">
                <button onClick={fetchRuns} className="btn-primary w-full">重新整理</button>
                <button onClick={fetchMetrics} className="text-xs text-[#6B7280] hover:text-[#27332F] underline w-full justify-start">重新載入指標</button>
              </div>
              {selectedRun && (
                <div className="mt-3 p-3 bg-[#E9F0E9] rounded-lg">
                  <div className="text-xs text-[#6B7280] mb-1">已選取執行</div>
                  <div className="text-sm font-medium text-[#27332F] truncate">{selectedRun.query}</div>
                  <button
                    onClick={() => setActiveTab("trace")}
                    className="mt-2 text-xs text-[#0ea5e9] hover:underline"
                  >
                    查看追蹤詳情 →
                  </button>
                </div>
              )}
            </div>
          </div>
        )}

        {activeTab === "trace" && (
          <div className="card p-3">
            <h3 className="font-semibold text-[#27332F] mb-2">Execution Trace 時間軸</h3>
            {!selectedRun ? (
              <div className="text-center py-6 text-[#6B7280] text-sm">請從 Overview 選取執行紀錄</div>
            ) : tracesLoading ? (
              <div className="text-center py-6 text-[#6B7280] text-sm">載入追蹤中…</div>
            ) : traces.length === 0 ? (
              <div className="text-center py-6 text-[#6B7280] text-sm">無追蹤事件</div>
            ) : (
              <div className="space-y-2">
                {traces.map((ev: any) => (
                  <div key={ev.id} className="flex gap-2 p-2 bg-[#F7F8F5] rounded-xl border border-[#DCE3DD]">
                    <div className="w-7 h-7 rounded-full bg-[#E9F0E9] flex items-center justify-center text-xs font-mono text-[#6B7280] flex-shrink-0">
                      {ev.sequence}
                    </div>
                    <div className="flex-1 min-w-0">
                      <div className="flex items-center gap-1 mb-1">
                        <span className="text-xs font-medium text-[#27332F]">{ev.event_type}</span>
                        {ev.node_name && <span className="text-xs text-[#0ea5e9]">{ev.node_name}</span>}
                      </div>
                      {ev.payload && (
                        <div className="bg-white p-1.5 rounded border border-[#DCE3DD] text-[10px] overflow-hidden whitespace-pre-wrap max-h-[160px] overflow-y-auto">
                          <div className="font-mono text-[#6B7280] break-all">{JSON.stringify(ev.payload, null, 2)}</div>
                        </div>
                      )}
                      <div className="text-xs text-[#9CA3AF] mt-1">{ev.timestamp}</div>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        )}

        {activeTab === "tools" && (
          <div className="card p-3">
            <h3 className="font-semibold text-[#27332F] mb-2">Tool Inspector</h3>
            {!selectedRun ? (
              <div className="text-center py-6 text-[#6B7280] text-sm">請從 Overview 選取執行紀錄</div>
            ) : toolsLoading ? (
              <div className="text-center py-6 text-[#6B7280] text-sm">載入工具紀錄中…</div>
            ) : tools.length === 0 ? (
              <div className="text-center py-6 text-[#6B7280] text-sm">無工具執行紀錄</div>
            ) : (
              <div className="space-y-2">
                {tools.map((t: any) => (
                  <div key={t.id} className="p-2 rounded-xl border border-[#DCE3DD] bg-[#F7F8F5]">
                    <div className="flex justify-between items-start mb-1">
                      <span className="font-semibold text-[#27332F] text-sm">{t.tool_name}</span>
                      <span className={`text-[10px] font-medium px-1.5 py-0.5 rounded ${t.status === "success" ? "bg-[#DCFCE7] text-[#16a34a]" : "bg-[#FEE2E2] text-[#dc2626]"}`}>{t.status}</span>
                    </div>
                    <div className="grid grid-cols-2 gap-1 text-xs mb-1">
                      <div className="bg-white p-1.5 rounded border border-[#DCE3DD]">
                        <div className="text-[#6B7280] text-[9px] mb-0.5">Input</div>
                        <div className="font-mono text-[9px] text-[#6B7280] break-all overflow-hidden whitespace-pre-wrap max-h-[140px] overflow-y-auto">{t.input || ""}</div>
                      </div>
                      <div className="bg-white p-1.5 rounded border border-[#DCE3DD]">
                        <div className="text-[#6B7280] text-[9px] mb-0.5">Output</div>
                        <div className="font-mono text-[9px] text-[#6B7280] break-all overflow-hidden whitespace-pre-wrap max-h-[140px] overflow-y-auto">{t.output || ""}</div>
                      </div>
                    </div>
                    <button
                    onClick={() => handleCopy(t.id, JSON.stringify(t, null, 2))}
                    className="text-[10px] text-[#0ea5e9] hover:underline flex items-center gap-0.5"
                  >
                    {copiedToolIds.has(t.id) ? "✓" : "📋"} 複製 JSON
                  </button>
                </div>
                ))}
              </div>
            )}
          </div>
        )}

        {activeTab === "evaluator" && (
          <div className="card p-3">
            <h3 className="font-semibold text-[#27332F] mb-2">Evaluator 細項</h3>
            {!selectedRun ? (
              <div className="text-center py-6 text-[#6B7280] text-sm">請從 Overview 選取執行紀錄</div>
            ) : evalLoading ? (
              <div className="text-center py-6 text-[#6B7280] text-sm">載入評估中…</div>
            ) : !evaluation ? (
              <div className="text-center py-6 text-[#6B7280] text-sm">無評估紀錄</div>
            ) : (
              <div className="space-y-2">
                <div className="flex justify-between items-center mb-3 p-2 bg-[#E9F0E9] rounded-xl">
                  <div>
                    <div className="text-xs text-[#6B7280]">整體狀態</div>
                    <div className={`font-medium ${statusColor(evaluation.status)}`}>{evaluation.status}</div>
                  </div>
                  <div className="text-right">
                    {evaluation.score != null && (
                      <div className="text-xl font-bold text-[#27332F]">{evaluation.score}</div>
                    )}
                    {evaluation.retry_recommended && (
                      <span className="text-[10px] bg-[#FEF3C7] text-[#d97706] px-1.5 py-0.5 rounded">建議重試</span>
                    )}
                  </div>
                </div>
                <div className="space-y-1">
                  {(evaluation.result || []).map((item: any, idx: number) => (
                    <div key={idx} className="p-2 rounded-xl border border-[#DCE3DD] flex items-center justify-between">
                      <div className="flex-1 min-w-0">
                        <div className="flex items-center gap-2 mb-0.5">
                          <div className="font-medium text-[#27332F] text-sm">{item.name}</div>
                          {item.passed ? (
                            <span className="text-[10px] bg-[#DCFCE7] text-[#166534] px-1.5 py-0.5 rounded">通過</span>
                          ) : (
                            <span className="text-[10px] bg-[#FEE2E2] text-[#dc2626] px-1.5 py-0.5 rounded">失敗</span>
                          )}
                        </div>
                        {item.reason && (
                          <div className="mt-0.5 flex items-center gap-1">
                            <span className="text-[9px] text-[#dc2626] font-medium">失敗原因：</span>
                            <span className="text-[9px] text-[#7f1d1d] truncate">{item.reason}</span>
                          </div>
                        )}
                        {evalCriterionDesc(item.name) && (
                          <div className="mt-0.5 flex items-center gap-1">
                            <span className="text-[9px] text-[#6B7280] font-medium">評估標準：</span>
                            <span className="text-[9px] text-[#4B5563] truncate">{evalCriterionDesc(item.name)}</span>
                          </div>
                        )}
                      </div>
                      <div className={`w-5 h-5 rounded-full flex items-center justify-center ${item.passed ? "bg-[#DCFCE7] text-[#16a34a]" : "bg-[#FEE2E2] text-[#dc2626]"}`}>
                        {item.passed ? "✓" : "✗"}
                      </div>
                      {item.score != null && (
                        <span className="text-xs font-mono text-[#6B7280]">{item.score}</span>
                      )}
                    </div>
                  ))}
                </div>
              </div>
            )}
          </div>
        )}

        {activeTab === "retry" && (
          <div className="card p-3">
            <h3 className="font-semibold text-[#27332F] mb-2">重新執行查詢</h3>
            {selectedRun ? (
              <div className="space-y-3">
                <div className="p-2 rounded-xl border border-[#DCE3DD] bg-[#F7F8F5]">
                  <div className="text-xs text-[#6B7280] mb-1">當前執行查詢</div>
                  <div className="font-medium text-[#27332F]">{selectedRun.query}</div>
                  <div className="text-xs text-[#6B7280] mt-1">原執行中的重試次數：{selectedRun.retry_count || 0}</div>
                </div>
                <button
                  onClick={rerunSelected}
                  disabled={loading}
                  className="btn-primary w-full"
                >
                  {loading ? "執行中…" : "以相同查詢建立新執行"}
                </button>
                <div className="text-xs text-[#9CA3AF]">
                  用相同查詢建立新執行紀錄，不會延續原執行狀態或重試流程。
                </div>
              </div>
            ) : (
              <div className="text-center py-6 text-[#6B7280] text-sm">請從 Overview 選取執行紀錄</div>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
