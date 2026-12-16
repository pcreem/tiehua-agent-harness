import { useState, useEffect, useCallback } from "react";
import { Activity, AlertTriangle, CheckCircle, RefreshCw, Clock, Terminal, LayoutList, BarChart3, RotateCw } from "lucide-react";
import { agentService } from "@/services/index";

const TABS = [
  { key: "overview", label: "執行紀錄", icon: BarChart3 },
  { key: "trace", label: "流程追蹤", icon: Terminal },
  { key: "tools", label: "工具資料", icon: LayoutList },
  { key: "evaluator", label: "回答評估", icon: CheckCircle },
  { key: "retry", label: "重新執行", icon: RotateCw },
  { key: "recovery", label: "錯誤恢復", icon: AlertTriangle },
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
  const [recovery, setRecovery] = useState<any>(null);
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
      setRecovery(buildRecovery(tRes.data || [], eRes.data || null, selectedRun));
    } catch (e) {
      console.error(e);
    } finally {
      setTracesLoading(false);
      setToolsLoading(false);
      setEvalLoading(false);
    }
  }, [selectedRun]);

  useEffect(() => {
    if (selectedRun?.run_id) {
      loadRunDetail(selectedRun.run_id);
    } else {
      setTraces([]);
      setTools([]);
      setEvaluation(null);
      setRecovery(null);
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
      case "blocked": return "bg-[#F3F4F6] text-[#6B7280]";
      case "no_data": return "bg-[#F3F4F6] text-[#6B7280]";
      case "out_of_scope": return "bg-[#E3F2FD] text-[#1e40af]";
      case "running": return "bg-[#DBEAFE] text-[#1e40af]";
      default: return "bg-[#E9F0E9] text-[#27332F]";
    }
  };

  // 評估項目中文標籤（英文 key + 說明）
  const evalCriterionLabel = (name: string) => {
    const labelMap: Record<string, string> = {
      tool_called: "必要工具呼叫 (tool_called)",
      tool_success: "工具執行成功 (tool_success)",
      parameter_accuracy: "查詢參數正確 (parameter_accuracy)",
      answer_completeness: "回答完整性 (answer_completeness)",
      groundedness: "回答資料根據性 (groundedness)",
      requirement_matching: "回應切題度 (requirement_matching)",
    };
    return labelMap[name] || name;
  };

  // 評估項目通過條件說明
  const evalCriterionDesc = (name: string) => {
    const descMap: Record<string, string> = {
      tool_called: "必要工具是否已呼叫（天氣或景點查詢工具）。",
      tool_success: "工具執行是否成功（工具回傳 success=true）。",
      parameter_accuracy: "工具傳入的參數是否準確（城市名稱、行政區、類別等必須與使用者查詢一致）。",
      answer_completeness: "回答是否完整（內容不為空、不是簡短無實質的回覆）。",
      groundedness: "回答內容是否基於工具回傳的真實資料，未編造資訊。",
      requirement_matching: "回答是否滿足使用者的具體需求。",
    };
    return descMap[name] || "";
  };

  const parsePayload = (trace: any) => {
    if (!trace.payload) return null;
    if (typeof trace.payload === "object") return trace.payload;
    try {
      return JSON.parse(trace.payload);
    } catch {
      return { raw: trace.payload };
    }
  };

  const buildRecovery = (traces: any[], evaluation: any, run: any) => {
    const byNode = (name: string) => traces.find((t) => t.node_name === name);
    const safetyInput = byNode("safety_input_check");
    const safetyOutput = byNode("safety_output_check");
    const errorClass = byNode("error_classification");
    const feedback = byNode("feedback_builder");
    const retryDec = byNode("retry_decision");
    const humanReview = byNode("human_review");
    const fallback = byNode("fallback");

    const securityBlock =
      safetyInput || safetyOutput
        ? (Array.isArray(parsePayload(safetyInput)?.safety_violations) &&
            parsePayload(safetyInput).safety_violations.length > 0) ||
          (Array.isArray(parsePayload(safetyOutput)?.safety_violations) &&
            parsePayload(safetyOutput).safety_violations.length > 0)
        : run.status === "blocked";

    return {
      runStatus: run.status,
      retryCount: run.retry_count || 0,
      errorCode: run.error_code || null,
      evaluationStatus: run.evaluation_status || null,
      securityBlock,
      errorClassification: errorClass ? parsePayload(errorClass) : null,
      feedbackBuilder: feedback ? parsePayload(feedback) : null,
      retryDecision: retryDec ? parsePayload(retryDec) : null,
      fallback: fallback ? parsePayload(fallback) : null,
      humanReview: humanReview ? parsePayload(humanReview) : null,
      retryRecommended: evaluation?.retry_recommended || false,
      evaluationScore: evaluation?.score || null,
      evaluationStatusLabel: evaluation?.status || null,
      traceNodes: traces
        .filter(
          (t) =>
            ["safety_input_check", "safety_output_check", "error_classification", "feedback_builder", "retry_decision", "human_review", "fallback"].includes(
              t.node_name || ""
            )
        )
        .map((t) => ({ node: t.node_name, type: t.event_type, payload: parsePayload(t), timestamp: t.timestamp })),
    };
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
          • 成功率：`status = "passed"` 或 `status = "out_of_scope"` 筆數 &#247; 總次數 &#215; 100%。<br />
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
                      <th className="text-left pb-1 text-[#6B7280]">評估分數</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[#DCE3DD]">
                    {runs.length === 0 ? (
                      <tr><td colSpan={5} className="p-3 text-center text-[#6B7280]">{runsError || "尚無執行紀錄"}</td></tr>
                    ) : (
                      runs.map((run) => {
                        const isSelected = selectedRun?.run_id === run.run_id;
                        return (
                          <tr
                            key={run.run_id}
                            onClick={() => setSelectedRun(run)}
                            className={`cursor-pointer group transition-colors ${isSelected ? "bg-[#E0F2FE]" : "hover:bg-[#E9F0E9]"}`}
                          >
                            <td className="p-1 truncate max-w-[160px]">{run.query}</td>
                            <td className="p-1"><span className={`px-2 py-0.5 rounded text-xs font-medium ${statusColor(run.status)}`}>{run.status}</span></td>
                            <td className="p-1">{run.duration_ms} ms</td>
                            <td className="p-1">{run.tool_calls?.length || 0}</td>
                            <td className="p-1">{run.retry_count || 0}</td>
                            <td className="p-1">
                              <span className={`text-[10px] font-medium ${isSelected ? "text-[#1e40af]" : "text-[#6B7280]"}`}>
                                {run.evaluation_score ?? run.score ?? "—"}
                              </span>
                            </td>
                          </tr>
                        );
                      })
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
                          <div className="font-medium text-[#27332F] text-sm">{evalCriterionLabel(item.name)}</div>
                          {item.passed ? (
                            <span className="text-[10px] bg-[#DCFCE7] text-[#166534] px-1.5 py-0.5 rounded">通過</span>
                          ) : (
                            <span className="text-[10px] bg-[#FEE2E2] text-[#dc2626] px-1.5 py-0.5 rounded">失敗</span>
                          )}
                        </div>
                        {item.reason && (
                          <div className="mt-0.5 flex items-center gap-1">
                            <span className={`text-[9px] font-medium ${item.passed ? "text-[#166534]" : "text-[#dc2626]"}`}>
                              {item.passed ? "說明：" : "失敗原因："}
                            </span>
                            <span className={`text-[9px] truncate ${item.passed ? "text-[#4B5563]" : "text-[#7f1d1d]"}`}>
                              {item.reason}
                            </span>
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

        {activeTab === "recovery" && (
          <div className="card p-3">
            {!selectedRun ? (
              <div className="text-center py-6 text-[#6B7280] text-sm">請從 Overview 選取執行紀錄</div>
            ) : (
              <div className="space-y-4">
                <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
                  {[
                    { label: "執行狀態", value: recovery.runStatus, color: "text-[#6B7280]" },
                    { label: "重試次數", value: recovery.retryCount, color: "text-[#d97706]" },
                    { label: "安全攔截", value: recovery.securityBlock ? "是" : "否", color: recovery.securityBlock ? "text-[#dc2626]" : "text-[#16a34a]" },
                    { label: "錯誤代碼", value: recovery.errorCode || "—", color: "text-[#6B7280]" },
                  ].map((m) => (
                    <div key={m.label} className="card p-3">
                      <div className="text-xs text-[#6B7280]">{m.label}</div>
                      <div className={`font-medium text-[#27332F] ${m.color}`}>{m.value}</div>
                    </div>
                  ))}
                </div>

                <div className="space-y-3">
                  <h4 className="font-semibold text-[#27332F]">Structured Error Recovery（結構化錯誤恢復）</h4>
                  <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                    <div className="card p-3">
                      <h5 className="text-xs font-semibold text-[#6B7280] mb-2">錯誤分類</h5>
                      {recovery.errorClassification ? (
                        <pre className="text-[10px] text-[#6B7280] overflow-x-auto">{JSON.stringify(recovery.errorClassification, null, 2)}</pre>
                      ) : (
                        <div className="text-[10px] text-[#9CA3AF]">無錯誤分類紀錄</div>
                      )}
                    </div>
                    <div className="card p-3">
                      <h5 className="text-xs font-semibold text-[#6B7280] mb-2">回饋建構</h5>
                      {recovery.feedbackBuilder ? (
                        <pre className="text-[10px] text-[#6B7280] overflow-x-auto">{JSON.stringify(recovery.feedbackBuilder, null, 2)}</pre>
                      ) : (
                        <div className="text-[10px] text-[#9CA3AF]">無回饋建構紀錄</div>
                      )}
                    </div>
                    <div className="card p-3">
                      <h5 className="text-xs font-semibold text-[#6B7280] mb-2">重試決策</h5>
                      {recovery.retryDecision ? (
                        <pre className="text-[10px] text-[#6B7280] overflow-x-auto">{JSON.stringify(recovery.retryDecision, null, 2)}</pre>
                      ) : (
                        <div className="text-[10px] text-[#9CA3AF]">無重試決策紀錄</div>
                      )}
                    </div>
                    <div className="card p-3">
                      <h5 className="text-xs font-semibold text-[#6B7280] mb-2">回退 / 人工介入</h5>
                      <div className="space-y-2">
                        <div className="flex justify-between text-[10px]">
                          <span className="text-[#6B7280]">回退（Fallback）：</span>
                          <span className={`font-medium ${recovery.fallback ? "text-[#dc2626]" : "text-[#16a34a]"}`}>{recovery.fallback ? "是" : "否"}</span>
                        </div>
                        <div className="flex justify-between text-[10px]">
                          <span className="text-[#6B7280]">人工介入（Human Review）：</span>
                          <span className={`font-medium ${recovery.humanReview ? "text-[#d97706]" : "text-[#6B7280]"}`}>{recovery.humanReview ? "是" : "否"}</span>
                        </div>
                        <div className="flex justify-between text-[10px]">
                          <span className="text-[#6B7280]">評估建議重試：</span>
                          <span className={`font-medium ${recovery.retryRecommended ? "text-[#d97706]" : "text-[#6B7280]"}`}>{recovery.retryRecommended ? "是" : "否"}</span>
                        </div>
                      </div>
                    </div>
                  </div>
                </div>

                <div className="space-y-3">
                  <h4 className="font-semibold text-[#27332F]">State Integrity（狀態完整性）</h4>
                  <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
                    <div className="card p-3">
                      <h5 className="text-xs font-semibold text-[#6B7280] mb-2">終端狀態</h5>
                      <div className={`text-sm font-medium ${statusColor(recovery.runStatus)}`}>{recovery.runStatus}</div>
                      <div className="text-[10px] text-[#9CA3AF] mt-1">不被下游覆寫</div>
                    </div>
                    <div className="card p-3">
                      <h5 className="text-xs font-semibold text-[#6B7280] mb-2">安全攔截不重試</h5>
                      <div className={`text-sm font-medium ${recovery.securityBlock ? "text-[#dc2626]" : "text-[#16a34a]"}`}>
                        {recovery.securityBlock ? "攔截，不重試" : "正常"}
                      </div>
                      <div className="text-[10px] text-[#9CA3AF] mt-1">Security Block 不進入 Retry</div>
                    </div>
                    <div className="card p-3">
                      <h5 className="text-xs font-semibold text-[#6B7280] mb-2">評估結果</h5>
                      <div className={`text-sm font-medium ${recovery.evaluationStatusLabel === "passed" ? "text-[#16a34a]" : "text-[#6B7280]"}`}>
                        {recovery.evaluationStatusLabel || "—"}
                      </div>
                      <div className="text-[10px] text-[#9CA3AF] mt-1">分數：{recovery.evaluationScore ?? "—"}</div>
                    </div>
                  </div>

                  <div className="card p-3">
                    <h5 className="text-xs font-semibold text-[#6B7280] mb-2">追蹤節點（錯誤恢復相關）</h5>
                    {recovery.traceNodes.length === 0 ? (
                      <div className="text-[10px] text-[#9CA3AF]">無相關追蹤節點</div>
                    ) : (
                      <div className="space-y-1">
                        {recovery.traceNodes.map((n: any, i: number) => (
                          <div key={i} className="flex items-start gap-2 p-1.5 rounded border border-[#DCE3DD] bg-[#F7F8F5] text-[10px]">
                            <span className="w-auto min-w-[120px] text-[#6B7280] font-mono">{n.node}</span>
                            <span className="text-[#0ea5e9]">{n.type}</span>
                            <span className="ml-auto text-[#6B7280]">{new Date(n.timestamp).toLocaleString()}</span>
                          </div>
                        ))}
                      </div>
                    )}
                  </div>
                </div>

                {/* 最後決策：重新查詢 */}
                <div className="flex items-center justify-between pt-3 border-t border-[#DCE3DD]">
                  <div className="text-xs text-[#6B7280]">
                    若要以相同查詢重新嘗試，請點選下方按鈕建立新執行。
                  </div>
                  <button
                    onClick={rerunSelected}
                    disabled={loading}
                    className="btn-primary"
                  >
                    {loading ? "執行中…" : "重新查詢"}
                  </button>
                </div>
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
