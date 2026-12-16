# 系統架構

台北市觀光 AI Agent Harness 採 **雙層架構**，將 Agent 執行與 Harness 控制完全分離。LLM 負責推理，Tools 負責執行，Evaluator 負責驗證，Harness 負責控制與恢復。

本文件反映實際程式碼（`src/`），不描述尚未實作的功能。

## 1. 架構總覽

兩層：

| 層級 | 負責模組 | 主要職責 |
|------|---------|---------|
| **Harness Layer** | `src/harness/graph.py` | 語言偵測 → 意圖分類 → 輸入安全檢查 → 代理人執行 → 輸出安全檢查 → 評估 → 錯誤分類 → 回饋建構 → 重試/回退決定 → 人工審核 → 回退 → 最終完成。為唯一安全檢查與重試決策入口。 |
| **Agent Core Layer** | `src/agent_core/agent_core.py` | 意圖路由（僅偵測服務範圍邊界）→ **LLM Tool Calling 主導**（LLM 決定呼叫 `get_weather` / `search_attractions` 與參數）→ 基於工具回傳資料直接生成回答 → 最終狀態判定。不再規則式預先派工。 |

執行流程：

```text
User Query
    ↓
Harness
    ├── Language Detection
    ├── Intent Classification
    ├── Input Safety Check ─────┐
    │                           ├─ BLOCK → Finalize（不執行代理人）
    │                           └─ ALLOW → Agent Execution
    ├── Agent Execution
    │      └── Agent Core Layer
    │            ├── Intent Router（僅偵測 out-of-scope，不預先派工）
    │            ├── LLM Tool Calling 迴圈（決策 get_weather / search_attractions 與參數）
    │            └── 工具回傳資料直接給 LLM 生成繁體中文回答
    ├── Output Safety Check ───┐
    │                          ├─ BLOCK → Finalize（輸出被壓抑）
    │                          └─ ALLOW → Evaluation
    ├── Evaluation (deterministic)
    ├── Error Classification
    ├── Feedback Builder
    ├── Retry Decision
    │     ├── retry   → Agent Execution（帶回饋）
    │     ├── fallback → Fallback → Finalize（受控降級，不進重試迴圈）
    │     └── stop   → Human Review → Finalize
    └── Finalize（終端，狀態不被下游覆寫）
```

## 2. Harness Layer

實作於 `src/harness/graph.py`，以 LangGraph 狀態圖編排。

節點與職責：

| 節點 | 說明 |
|------|------|
| `language_detection` | 啟發式偵測語言（zh-TW / en / ja）。 |
| `intent_classification` | 關鍵字預篩選，輸出意圖與信心分。 |
| `safety_input_check` | 輸入安全檢查（Prompt Injection / PII / Content Filter / Bypass）。BLOCK 或檢查器例外時 fail-closed，代理人完全不執行。 |
| `agent_execution` | 呼叫 `AgentCore.run_with_state(state)` 執行代理人。 |
| `safety_output_check` | 輸出安全檢查；BLOCK 時壓抑不安全內容並替換為安全拒絕，不接受該輸出。 |
| `evaluation` | 決定性評估（`src/evaluation/deterministic.py`），可選 LLM Judge。 |
| `error_classification` | 將評估與工具錯誤分類為可重試 / 不可重試。 |
| `feedback_builder` | 建構結構化回饋，供下一次重試使用。 |
| `retry_decision` | 決策 RETRY / STOP / FALLBACK。`max_retries` 為初始嘗試後的重試次數，Harness 獨立強制上限。 |
| `human_review` | LangGraph `interrupt()`，真正暫停等待人工審核（需啟用）。 |
| `fallback` | 執行 fallback_fn 或產出受控降級結果，狀態標記為 `fallback`，不進入重試迴圈。 |
| `finalize` | 終端節點，終端狀態不會被下游覆寫。未經評估的終端狀態會補記錄最小評估結果。 |

### 狀態定義（`src/state.py`）

| 狀態 | 意義 | 是否重試 |
|------|------|---------|
| `success` | 找到符合條件的資料，且回答有資料支持 | — |
| `partial_success` | 找到相關資料，但部分條件無法確認 | — |
| `no_data` | 已完成合理搜尋，仍無符合條件的資料 | ❌ 不重試（終端） |
| `tool_error` | 資料庫連線失敗、SQL 錯誤、Timeout | ✅ 有限次重試 |
| `blocked` | 輸入/輸出觸發安全規則，或誠實拒超出服務範圍查詢（非台北市、餐廳、交通、多日行程） | ❌ 終端，不重試（正確行為，非失敗） |
| `failed` | 執行失敗 | — |

安全攔截（`blocked`）絕不進入重試迴圈；`no_data` 為終端狀態，避免無限重試。

## 3. Agent Core Layer

實作於 `src/agent_core/agent_core.py`，內部組件：

- `IntentRouter`：意圖分類與地理實體提取（`src/agent_core/intent_router.py`）。
- `ToolDispatcher`：規則式工具分派與呼叫配額（`src/agent_core/tool_dispatcher.py`）。
- `ToolExecutor`：工具執行（`src/agent_core/tool_executor.py`）。
- `ErrorHandler`：結構化錯誤分類（`src/agent_core/error_handler.py`）。
- `LanguageManager`：多語系標籤與翻譯（`src/agent_core/language_manager.py`）。

支援工具（共 2 個，僅限台北市服務範圍）：

- `get_weather`：台北市即時天氣與未來 7 天預報（Open-Meteo）。
- `search_attractions`：台北市景點搜尋，依行政區（單一或多區）、分類、排除分類（`exclude_category`）與關鍵字全文檢索（FTS5），完整回傳 `description`。

Agent Core 的系統提示詞限定服務範圍僅限台北市天氣與景點，明確拒絕住宿、餐飲、多站點路線、多日行程等非服務項目。

## 4. 資料層（`src/data/`）

- `retrieval.py`：Multi-stage Retrieview（SQLite FTS5 全文檢索景點名稱／介紹／標籤／分類，支援行政區硬約束與分類排除）。
- `semantic_mapping.py`：人工維護的語意對應表，不由 LLM 即時決定。
- `evidence_builder.py`：欄位級證據（confirmed / unknown）。資料集確實有的欄位（name / district / category / description / tags / phones / address）為 confirmed；資料集不存在的屬性（indoor_outdoor / family_friendly / rainy_day_suitable）不列為可驗證事實。
- `claim_validator.py`：逐項事實主張驗證（supported / contradicted / unknown）。
- `groundedness_checker.py`：細緻 groundedness（entity / district / category / recommendation），資料集不存在的屬性不再作為評估條件，避免 `UNKNOWN` 干擾結果。

## 5. 安全層（`src/safety/`）

- `pipeline.py`：Guardrails Pipeline，四個檢查入口（input / output / tool_args / tool_result），STRICT / PERMISSIVE / CUSTOM 三種模式，fail-closed。
- `prompt_injection.py`：提示詞注入偵測。
- `pii.py`：PII 偵測與編修（含台灣身分證、手機號碼）。
- `content_filter.py`：內容過濾。
- `tool_guard.py`：工具參數防護。
- `bias_detection.py`：偏差偵測。

詳細見 [docs/safety.md](safety.md)。

## 6. 評估層（`src/evaluation/`）

- `deterministic.py`：決定性評估，6 個準則（tool_called / tool_success / parameter_accuracy / answer_completeness / groundedness / requirement_matching）。已移除資料集不存在欄位導致的假指標（rain_suitability / description_grounding / attribute_grounding / unsupported_claims），避免 `UNKNOWN` 干擾評估結果。超出服務範圍的誠實拒答直接 `PASS`。
- `llm_judge.py`：LLM-as-a-Judge 輔助判斷，Deterministic FAIL 為最終 FAIL（hard constraints win）。
- `types.py`：評估型別定義（PASS / UNKNOWN / FAIL / INSUFFICIENT_EVIDENCE）。

詳細見 [docs/evaluation.md](evaluation.md)。

## 7. 可觀測性（`src/observability/`）

- `logging.py`：結構化日誌（`run_id`, `attempt`, `tool_name`, 等）。
- `metrics.py`：Prometheus 計數器與直方圖。
- `tracing.py`：OpenTelemetry 追蹤（`agent.run`, `llm.call`, `tool.call`, `evaluation.run`, `harness.retry`）。

## 8. 資料庫（`data/app.db`）

SQLite 持久化，資料表：

- `agent_runs`：代理人執行記錄。
- `trace_events`：執行追蹤事件。
- `tool_executions`：工具執行記錄。
- `evaluations`：評估結果記錄。
- `conversations`：對話記錄。
- `messages`：訊息記錄。

## 9. 後端與前端

- `backend/`：FastAPI 應用（API 層，調用 `src/`）。
- `frontend/`：React 18 + Vite + TypeScript 前端。

## 10. 技術選型與設計原因

| 技術 | 用途 | 原因 |
|------|------|------|
| LangGraph | Agent 流程與狀態管理 | 狀態機編排、checkpoint、human-in-the-loop |
| SQLite | 資料庫與 FTS5 檢索 | 無伺服器、內建全文搜尋、適合 377 筆資料 |
| Open-Meteo | 天氣 API | 免費、無 API Key、即時與預報 |
| Kilo API | LLM 閘道 | Agent 推理與 Judge |
| FastAPI | 後端 API | 輕量、非同步、SSE 串流 |
| React + Vite + TypeScript | 前端 | 元件化、類型安全、快速建置 |

設計原因：雙層架構讓安全檢查與重試決策由 Harness 統一負責，Agent Core 只關注工具執行與答案合成，職責清晰、可獨立測試、可重複驗證。
