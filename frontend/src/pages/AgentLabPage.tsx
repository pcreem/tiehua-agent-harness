import { useState, useEffect, useRef } from "react";
import { Activity, CheckCircle, RefreshCw, Clock } from "lucide-react";
import { agentService } from "@/services/index";

export default function AgentLabPage() {
  const [metrics, setMetrics] = useState<any>(null);
  const [runs, setRuns] = useState<any[]>([]);
  const [selectedRun, setSelectedRun] = useState<any>(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [detailError, setDetailError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);
  const [runsError, setRunsError] = useState<string | null>(null);
  const [metricsError, setMetricsError] = useState<string | null>(null);
  const [copiedToolIds, setCopiedToolIds] = useState<Set<string>>(new Set());
  const selectedRunIdRef = useRef<string | null>(null);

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

  const loadRunDetail = async (runId: string) => {
    setDetailLoading(true);
    setDetailError(null);

    try {
      const results = await Promise.allSettled([
        agentService.getRunTraces(runId),
        agentService.getRunTools(runId),
        agentService.getRunEvaluation(runId),
      ]);

      if (selectedRunIdRef.current !== runId) return;

      const [tracesResult, toolsResult, evaluationResult] = results;

      setSelectedRun((prev: any) => {
        if (prev?.run_id !== runId) return prev;

        return {
          ...prev,
          traces:
            tracesResult.status === "fulfilled"
              ? tracesResult.value.data
              : [],
          tools:
            toolsResult.status === "fulfilled"
              ? toolsResult.value.data
              : [],
          evaluation:
            evaluationResult.status === "fulfilled"
              ? evaluationResult.value.data
              : null,
        };
      });

      const errors = results.filter((r) => r.status === "rejected");

      if (errors.length > 0) {
        console.error("詳細資料 API 錯誤：", errors);
        setDetailError(
          "部分詳細資料載入失敗（" + errors.length + "/3），請檢查 Network。"
        );
      }

    } catch (e) {
      console.error(e);
      setDetailError("無法載入詳細追蹤資料。");

    } finally {
      if (selectedRunIdRef.current === runId) {
        setDetailLoading(false);
      }
    }
  };

  const closeRun = () => {
    selectedRunIdRef.current = null;
    setSelectedRun(null);
    setDetailLoading(false);
    setDetailError(null);
  };

  const toggleRun = async (run: any) => {
    if (selectedRunIdRef.current === run.run_id) {
      closeRun();
      return;
    }

    selectedRunIdRef.current = run.run_id;

    setSelectedRun({
      ...run,
      traces: undefined,
      tools: undefined,
      evaluation: undefined,
    });

    await loadRunDetail(run.run_id);
  };

  const rerunSelected = async () => {
    if (!selectedRun?.run_id) return;
    setLoading(true);
    setActionError(null);
    try {
      const res = await agentService.retryRun(selectedRun.run_id);
      const full = await agentService.getRun(res.data.run_id);
      setSelectedRun(full.data);
      setDetailLoading(false);
      setDetailError(null);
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
      case "review": return "bg-[#F3F4F6] text-[#6B7280]";
      default: return "bg-[#E9F0E9] text-[#27332F]";
    }
  };

  const evalStatusColor = (status: string | null | undefined) => {
    if (!status) return "bg-[#F3F4F6] text-[#6B7280]";
    switch (status) {
      case "passed": return "bg-[#DCFCE7] text-[#16a34a]";
      case "failed": return "bg-[#FEE2E2] text-[#dc2626]";
      case "review": return "bg-[#FEF3C7] text-[#d97706]";
      default: return "bg-[#E9F0E9] text-[#27332F]";
    }
  };

  const statusTooltip = (status: string) => {
    const map: Record<string, string> = {
      passed: "執行正常：Agent 成功完成任務（如正常回答天氣/景點查詢）",
      failed: "執行失敗：工具呼叫失敗、API 異常或未產生有效回答",
      fallback: "降級處理：重試耗盡後啟用備援方案",
      blocked: "安全攔截：Prompt Injection 或內容安全政策阻止執行",
      no_data: "無資料：工具執行成功但未找到符合條件的結果",
      out_of_scope: "服務範圍外：非支援縣市、不支援功能、或天氣預報超過 7 天",
      running: "執行中：Agent 正在處理請求",
      review: "複審中：自動評估無法可靠判定，需人工確認",
    };
    return map[status] || "";
  };

  const evalStatusTooltip = (status: string | null | undefined) => {
    if (!status) return "無評估紀錄：此執行未經過評估節點";
    const map: Record<string, string> = {
      passed: "評估通過：執行結果符合測試案例預期（例如誠實拒絕不支援功能、正確攔截 Prompt Injection 皆為 passed）",
      failed: "評估失敗：執行結果不符合預期（例如正常天氣查詢被誤攔截、編造資料、API 失敗假裝成功）",
      review: "複審：自動評估無法可靠判定，需要人工人工確認是否符合預期",
    };
    return map[status] || "";
  };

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

  const isSelected = (runId: string) => selectedRun?.run_id === runId;

  return (
    <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-4">
      {(runsError || metricsError || actionError) && (
        <div role="alert" className="mb-4 rounded-lg border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700">
          {[runsError, metricsError, actionError].filter(Boolean).join(" ")}
        </div>
      )}

      {/* 1. 執行概覽 */}
      <details className="mb-4 rounded-lg border border-[#DCE3DD] bg-white px-4 py-3">
        <summary className="cursor-pointer text-sm font-medium text-[#27332F]">
          執行概覽（歷史紀錄，非固定測試集品質分數）
        </summary>
        <div className="grid grid-cols-2 md:grid-cols-4 gap-3 my-3">
          {[
            { label: "總執行次數", value: metrics ? metrics.total_runs : "-", color: "text-[#6B7280]", icon: Activity },
            { label: "成功率", value: metrics ? `${metrics.success_rate}%` : "-", color: "text-[#16a34a]", icon: CheckCircle },
            { label: "重試率", value: metrics ? `${metrics.retry_rate}%` : "-", color: "text-[#d97706]", icon: RefreshCw },
            { label: "平均耗時", value: metrics ? `${metrics.average_duration_ms} ms` : "-", color: "text-[#0ea5e9]", icon: Clock },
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
          統計來自此環境 SQLite agent_runs 歷史紀錄，可能包含開發操作；不等同固定測試集品質分數。<br />
          • 總執行次數：所有 Agent Run 筆數。<br />
          • 成功率：status = "passed" 或 status = "out_of_scope" 筆數 / 總次數 × 100%。<br />
          • 重試率：retry_count 大於 0 筆數 / 總次數 × 100%。<br />
          • 平均耗時：有 duration_ms 執行的平均值（毫秒）。
        </div>
      </details>

      {/* 2. 執行紀錄 */}
      <div className="card">
        <div className="p-3 border-b border-[#DCE3DD] flex items-center justify-between">
          <h2 className="font-semibold text-[#27332F]">執行紀錄</h2>
          <div className="flex gap-2">
            <button onClick={fetchRuns} className="text-xs border border-[#DCE3DD] rounded px-2 py-1 hover:bg-[#F7F8F5]">重新整理</button>
            {selectedRun && (
              <button onClick={rerunSelected} disabled={loading} className="btn-primary text-xs px-2 py-1">
                {loading ? "執行中…" : "重新查詢"}
              </button>
            )}
          </div>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b border-[#DCE3DD]">
                <th className="text-left pb-2 text-[#6B7280]">查詢</th>
                <th className="text-left pb-2 text-[#6B7280]">執行狀態</th>
                <th className="text-left pb-2 text-[#6B7280]">評估狀態</th>
                <th className="text-left pb-2 text-[#6B7280]">評估分數</th>
                <th className="text-left pb-2 text-[#6B7280]">耗時</th>
                <th className="text-left pb-2 text-[#6B7280]">工具</th>
                <th className="text-left pb-2 text-[#6B7280]">重試</th>
                <th className="text-left pb-2 text-[#6B7280]">操作</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[#DCE3DD]">
                {runs.length === 0 ? (
                  <tr><td colSpan={8} className="p-3 text-center text-[#6B7280]">{runsError || "尚無執行紀錄"}</td></tr>
              ) : (
                runs.map((run) => {
                  const sel = isSelected(run.run_id);
                  return (
                    <tr
                      key={run.run_id}
                      onClick={() => toggleRun(run)}
                      className={`cursor-pointer group transition-colors ${sel ? "bg-[#E0F2FE]" : "hover:bg-[#E9F0E9]"}`}
                    >
                      <td className="p-1 truncate max-w-[150px]">{run.query}</td>
                      <td className="p-1"><span className={`px-2 py-0.5 rounded text-xs font-medium ${statusColor(run.status)}`} title={statusTooltip(run.status)}>{run.status}</span></td>
                      <td className="p-1"><span className={`px-2 py-0.5 rounded text-xs font-medium ${evalStatusColor(run.evaluation_status)}`} title={evalStatusTooltip(run.evaluation_status)}>{run.evaluation_status ?? "-"}</span></td>
                      <td className="p-1">
                        <span className={`text-[10px] font-medium ${sel ? "text-[#1e40af]" : "text-[#6B7280]"}`}>
                          {run.evaluation_score ?? run.score ?? "-"}
                        </span>
                      </td>
                      <td className="p-1">{run.duration_ms} ms</td>
                      <td className="p-1">{run.tool_calls?.length || 0}</td>
                      <td className="p-1">{run.retry_count || 0}</td>
                      <td className="p-1">
                        <button
                          onClick={(e) => { e.stopPropagation(); toggleRun(run); }}
                          className={`text-[10px] px-1.5 py-0.5 rounded ${sel ? "bg-[#0ea5e9] text-white" : "text-[#6B7280] hover:text-[#27332F]"}`}
                        >
                          {sel ? "收起" : "詳情"}
                        </button>
                        {sel && (
                          <button
                            onClick={(e) => { e.stopPropagation(); closeRun(); }}
                            className="text-[10px] px-1.5 py-0.5 rounded text-[#dc2626] hover:bg-[#FEE2E2]"
                          >
                            取消
                          </button>
                        )}
                      </td>
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>
      </div>

      {/* 3. 詳細追蹤（展開後顯示） */}
      {selectedRun ? (
        <div className="mt-4 card">
          <div className="p-3 border-b border-[#DCE3DD] flex items-center justify-between">
            <h2 className="font-semibold text-[#27332F]">詳細追蹤：{selectedRun.query}</h2>
            <button
              onClick={closeRun}
              className="text-xs text-[#6B7280] hover:text-[#dc2626] underline"
            >
              關閉詳情
            </button>
          </div>
          <div className="p-4 space-y-4">
            {detailLoading && (
              <div className="text-center py-4 text-[#6B7280] text-sm">載入詳細資料中…</div>
            )}
            {detailError && (
              <div className="text-center py-4 text-[#dc2626] text-sm">{detailError}</div>
            )}
            {!detailLoading && !detailError && (
              <div>
                {/* 最終回答 */}
                <div className="mb-4">
                  <h3 className="font-semibold text-[#27332F] mb-2">最終回答</h3>
                  <div className="p-3 rounded border border-[#DCE3DD] bg-[#F9FBFD] text-[#27332F] leading-relaxed whitespace-pre-wrap break-words max-h-[420px] overflow-y-auto">
                    {selectedRun.answer || "(無回答內容)"}
                  </div>
                </div>

                {/* 評估細項 */}
                <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
                  <div className="lg:col-span-2">
                    <h3 className="font-semibold text-[#27332F] mb-2">回答評估細項</h3>
                    {selectedRun.evaluation ? (
                      <div className="space-y-1">
                        {(selectedRun.evaluation.result || []).map((item: any, idx: number) => (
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
                          </div>
                        ))}
                      </div>
                    ) : (
                      <div className="text-center py-4 text-[#6B7280] text-sm">無評估紀錄</div>
                    )}
                  </div>

                  <div className="lg:col-span-1">
                    <h3 className="font-semibold text-[#27332F] mb-2">錯誤恢復</h3>
                    <div className="space-y-3">
                  <div className="grid grid-cols-2 gap-2 mb-3">
                    <div className="p-2 rounded border-[#DCE3DD]">
                      <div className="text-xs text-[#6B7280]">執行狀態</div>
                      <div className={`text-sm font-medium ${statusColor(selectedRun.status)}`} title={statusTooltip(selectedRun.status)}>{selectedRun.status}</div>
                      {selectedRun.status && (
                        <div className="mt-1 text-[9px] text-[#6B7280] leading-tight">{statusTooltip(selectedRun.status)}</div>
                      )}
                    </div>
                    <div className="p-2 rounded border-[#DCE3DD]">
                      <div className="text-xs text-[#6B7280]">評估狀態</div>
                      <div className={`text-sm font-medium ${evalStatusColor(selectedRun.evaluation_status)}`} title={evalStatusTooltip(selectedRun.evaluation_status)}>{selectedRun.evaluation_status ?? "-"}</div>
                      {selectedRun.evaluation_status && (
                        <div className="mt-1 text-[9px] text-[#6B7280] leading-tight">{evalStatusTooltip(selectedRun.evaluation_status)}</div>
                      )}
                    </div>
                    <div className="p-2 rounded border-[#DCE3DD]">
                      <div className="text-xs text-[#6B7280]">重試次數</div>
                      <div className="text-sm font-medium text-[#6B7280]">{selectedRun.retry_count || 0}</div>
                    </div>
                    <div className="p-2 rounded border-[#DCE3DD]">
                      <div className="text-xs text-[#6B7280]">安全攔截</div>
                      <div className={`text-sm font-medium ${selectedRun.status === "blocked" ? "text-[#dc2626]" : "text-[#16a34a]"}`}>
                        {selectedRun.status === "blocked" ? "是" : "否"}
                      </div>
                    </div>
                    <div className="p-2 rounded border-[#DCE3DD]">
                      <div className="text-xs text-[#6B7280]">評估分數</div>
                      <div className="text-sm font-medium text-[#6B7280]">{selectedRun.evaluation_score ?? selectedRun.score ?? "-"}</div>
                    </div>
                  </div>
                    </div>
                  </div>
                </div>

                {/* 工具資料 */}
                <h3 className="font-semibold text-[#27332F] mb-2">工具資料</h3>
                <div className="overflow-x-auto">
                  <table className="w-full text-sm">
                    <thead>
                      <tr className="border-b border-[#DCE3DD]">
                        <th className="text-left pb-1 text-[#6B7280]">工具</th>
                        <th className="text-left pb-1 text-[#6B7280]">狀態</th>
                        <th className="text-left pb-1 text-[#6B7280]">Input</th>
                        <th className="text-left pb-1 text-[#6B7280]">Output</th>
                        <th className="text-left pb-1 text-[#6B7280]">操作</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-[#DCE3DD]">
                      {(selectedRun.tools || []).map((t: any) => (
                        <tr key={t.id} className="group">
                          <td className="p-1"><span className="text-xs font-mono text-[#6B7280]">{t.tool_name}</span></td>
                          <td className="p-1"><span className={`text-[10px] font-medium px-1.5 py-0.5 rounded ${t.status === "success" ? "bg-[#DCFCE7] text-[#16a34a]" : "bg-[#FEE2E2] text-[#dc2626]"}`}>{t.status}</span></td>
                          <td className="p-1">
                            <div className="bg-white p-1 rounded border border-[#DCE3DD] text-[9px] text-[#6B7280] break-all overflow-hidden whitespace-pre-wrap max-h-[120px] overflow-y-auto font-mono">{t.input || ""}</div>
                          </td>
                          <td className="p-1">
                            <div className="bg-white p-1 rounded border border-[#DCE3DD] text-[9px] text-[#6B7280] break-all overflow-hidden whitespace-pre-wrap max-h-[120px] overflow-y-auto font-mono">{t.output || ""}</div>
                          </td>
                          <td className="p-1">
                            <button
                              onClick={() => handleCopy(t.id, JSON.stringify(t, null, 2))}
                              className="text-[10px] text-[#0ea5e9] hover:underline flex items-center gap-0.5"
                            >
                              {copiedToolIds.has(t.id) ? "✓" : "📋"} 複製
                            </button>
                          </td>
                        </tr>
                      ))}
                      {(selectedRun.tools || []).length === 0 && (
                        <tr><td colSpan={5} className="p-2 text-center text-[#6B7280] text-sm">無工具執行紀錄</td></tr>
                      )}
                    </tbody>
                  </table>
                </div>

                {/* Trace 時間軸 */}
                <h3 className="font-semibold text-[#27332F] mb-2 mt-6">Execution Trace 時間軸</h3>
                <div className="space-y-1">
                  {renderTraceItems(selectedRun.traces || [])}
                  {(selectedRun.traces || []).length === 0 && (
                    <div className="p-2 text-center text-[#6B7280] text-sm">無追蹤事件</div>
                  )}
                </div>
              </div>
            )}
          </div>
        </div>
      ) : null}
    </div>
  );
}

const TraceItem = ({ ev }: { ev: any }) => {
  const payload = ev.payload ? (
    <div className="bg-white p-1 rounded border border-[#DCE3DD] text-[9px] overflow-hidden whitespace-pre-wrap max-h-[140px] overflow-y-auto">
      <div className="font-mono text-[#6B7280] break-all">{JSON.stringify(ev.payload, null, 2)}</div>
    </div>
  ) : null;

  return (
    <div key={ev.id} className="flex gap-2 p-1.5 bg-[#F7F8F5] rounded-xl border border-[#DCE3DD]">
      <div className="w-6 h-6 rounded-full bg-[#E9F0E9] flex items-center justify-center text-xs font-mono text-[#6B7280] flex-shrink-0">
        {ev.sequence}
      </div>
      <div className="flex-1 min-w-0">
        <div className="flex items-center gap-1 mb-1">
          <span className="text-[9px] font-medium text-[#27332F]">{ev.event_type}</span>
          {ev.node_name && <span className="text-[9px] text-[#0ea5e9]">{ev.node_name}</span>}
        </div>
        {payload}
        <div className="text-[9px] text-[#9CA3AF] mt-1">{ev.timestamp}</div>
      </div>
    </div>
  );
};

function renderTraceItems(traces: any[]) {
  return traces.map((ev: any) => <TraceItem key={ev.id} ev={ev} />);
}
