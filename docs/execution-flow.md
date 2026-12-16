# Agent 執行流程

本文件說明使用者提出問題後，Agent 實際如何運作。內容反映實際程式碼（`src/harness/graph.py`、`src/agent_core/agent_core.py`、`src/safety/pipeline.py`、`src/evaluation/deterministic.py`）。

Harness 與 Agent Core 為兩個獨立流程，不得混為一個沒有責任區分的流程圖。Agent Core 僅在 Harness 允許後（Input Safety Check 通過）才會被調用。

## 1. Harness 執行流程

入口：`src/harness/graph.py` `create_harness_graph()` / `HarnessGraphRunner.run()`。

```
language_detection
    → intent_classification
    → safety_input_check (若 enable_safety)
        ├─ block/error ──→ finalize（終端，不執行代理人）
        └─ allow ────────→ agent_execution
    → agent_execution
        → safety_output_check (若 enable_safety)
            ├─ block/error ──→ finalize（輸出被壓抑，安全拒絕）
            └─ allow ───────→ evaluation
    → evaluation
    → error_classification
    → feedback_builder
    → retry_decision
        ├─ retry      → agent_execution（重新執行代理人，帶回饋）
        ├─ fallback   → fallback → finalize（受控降級，不進入重試迴圈）
        └─ stop       → human_review（若 enable_human_review）→ finalize
    → finalize（終端）
```

### 節點職責

| 節點 | 說明 | 對應程式碼 |
|------|------|-----------|
| `language_detection` | 啟發式偵測語言（zh-TW / en / ja）。 | `src/harness/language_detector.py` |
| `intent_classification` | 關鍵字預篩選，輸出意圖與信心分。 | `src/harness/intent_classifier.py` |
| `safety_input_check` | 輸入安全檢查（Prompt Injection / PII / Content Filter / Bias）。STRICT 模式下任一 BLOCK 級違規直接終端，代理人不執行。檢查器例外時 fail-closed。 | `src/safety/pipeline.py` |
| `agent_execution` | 呼叫 `AgentCore.run_with_state(state)`，執行代理人內部流程（見第 2 節）。 | `src/agent_core/agent_core.py` |
| `safety_output_check` | 檢查代理人輸出；BLOCK 時壓抑不安全內容，替換為安全拒絕訊息，終端。 | `src/safety/pipeline.py` |
| `evaluation` | 決定性評估（`src/evaluation/deterministic.py`），可選 LLM Judge。 | `src/evaluation/deterministic.py` |
| `error_classification` | 將評估與工具錯誤分類為可重試 / 不可重試。 | `src/agent_core/error_handler.py` |
| `feedback_builder` | 根據評估與錯誤建構結構化回饋，供下一次重試使用。 | `src/harness/feedback.py` |
| `retry_decision` | 決策 RETRY / STOP / FALLBACK。`max_retries` 為初始嘗試後的重試次數，Harness 獨立強制上限。安全阻攔（blocked）絕不重試。 | `src/harness/retry.py` |
| `human_review` | LangGraph `interrupt()`，真正暫停等待人工審核（需啟用）。 | `src/harness/graph.py` |
| `fallback` | 執行 fallback_fn 或產出受控降級結果，狀態標記為 `fallback`，不進入重試迴圈。 | `src/harness/graph.py` |
| `finalize` | 終端節點，終端狀態不會被下游覆寫。未經評估的終端狀態會補記錄最小評估結果。 | `src/harness/graph.py` |

### 執行狀態分類（執行層級）

| 狀態 | 意義 | 是否重試 |
|------|------|---------|
| `success` | 找到符合條件的景點，且回答有資料支持 | — |
| `partial_success` | 找到相關景點，但部分條件無法確認 | — |
| `no_data` | 已完成合理搜尋，仍無符合條件的資料 | ❌ 不重試（終端） |
| `tool_error` | 資料庫連線失敗、SQL 錯誤、Timeout | ✅ 有限次重試（依 `max_retries`） |
| `blocked` | 輸入/輸出觸發安全規則（Prompt Injection / PII / 內容過濾） | ❌ 終端，不重試 |
| `out_of_scope` | 誠實拒超出服務範圍查詢（非台北市、餐廳、交通、多日行程） | ❌ 終端，不重試（正確行為，非失敗） |
| `failed` | 執行失敗 | — |

安全攔截與 `no_data`、`out_of_scope` 為終端狀態，不進入重試迴圈，避免無限循環。

## 2. Agent Core 內部流程

進入 `agent_execution` 節點後，代理人內部再經過（`src/agent_core/agent_core.py` `run_with_state`）：

```
1. 安全檢查 (Agent 層級，僅在 enable_safety=True 時執行)
   ├─ BLOCK ──→ 狀態=blocked，回傳拒絕訊息，返回
   └─ pass ───→ 2.

2. 意圖路由 (IntentRouter.route) → RouteDecision (意圖、城市、區、類別)
   ├─ 檢查服務範圍邊界：非「臺北市」或非「weather/attraction」意圖
   │   ├─ out_of_service_city ──→ 拒絕訊息，狀態=out_of_scope，返回
   │   └─ service_intent_out_of_scope ──→ 拒絕訊息，狀態=out_of_scope，返回
   └─ 內範圍 ──→ 3.

3. LLM 工具呼叫迴圈 (最多 max_tool_calls 次，預設 3) —— 主執行路徑
   準備訊息（含多輪對話歷史） → 取得工具 schema（get_weather / search_attractions）→ 呼叫 LLM
   ├─ LLM 回傳 tool_calls ──→ 執行每個工具 → 將結果（含 description）回訊息給 LLM 繼續
   └─ LLM 無 tool_calls ──→ 最終內容即為答案，break

4. 回退答案 (_build_fallback_answer)
   若 LLM 未產生答案，以工具結果摘要生成簡單回答（語言依 state.language）。

5. 最終狀態判定
   safety_blocked / out_of_scope_refusal → blocked / out_of_scope（正確拒答，非失敗）
   工具執行成功 → success
   工具執行皆失敗 → no_data / failed
   無工具呼叫且無拒答 → failed
```

### 關鍵設計

- **LLM Tool Calling 主導**：代理人不再由 `ToolDispatcher` 規則式預先派工。LLM 直接決定呼叫 `get_weather` / `search_attractions` 與參數（含 `district` / `districts` / `category` / `exclude_category` / `query`），拿到工具回傳後直接生成繁體中文回答。
- **語言輸出一致性**：語言指令置於 system prompt 最前端，強制依 `state.language` 輸出對應語言（英文查詢回英文、日文查詢回日文）。
- **安全檢查入口單一化**：安全檢查僅在 Harness 層 (`safety_input_check`) 執行。Agent Core 的 `enable_safety` 開關預設為 `True`（獨立使用時受保護），經 Harness 調用時設為 `False`，避免重複檢查與狀態不一致。
- **安全阻攔終端化**：`blocked`/`failed`/`passed`/`fallback` 皆為終端狀態，不會被下游覆寫；安全阻攔絕不進入重試迴圈。
- **重試與回退分離**：`retry_decision` 獨立於 `fallback`，重試上限由 `max_retries` 強制執行，避免無限迴圈。
- **多語言**：支援 zh-TW / en /ja，工具回傳結構化資料（`description`, `category`, `district`, `phones` 等），便於 LLM 生成回答。

## 3. 可觀測性

OpenTelemetry 追蹤整個執行鏈（`src/observability/tracing.py`）：

- `agent.run`
- `llm.call`
- `tool.call`
- `evaluation.run`
- `harness.retry`

用於執行追蹤、問題除錯與品質分析。
