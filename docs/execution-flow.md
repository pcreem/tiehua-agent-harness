# 旅遊 Agent 執行流程

本文件說明 `tiehua-agent-harness` 如何處理使用者的旅遊詢問，包含 Agent 執行、工具呼叫、安全檢查、結果評估、重試，以及前端呈現。

## 1. 系統架構

使用者（React Frontend）

輸入旅遊問題

SSE Streaming

FastAPI / ChatService

接收請求、建立執行流程

Harness 控制層 / LangGraph

語言偵測、安全檢查、Agent 控制、評估、重試與錯誤處理

Agent Core

LLM Tool Calling、工具執行、答案生成

天氣工具

get_weather

景點工具

search_attractions

評估、重試與最終化

決定性評估 → Retry / Fallback → Finalize

前端呈現結果

回答、天氣、景點、執行紀錄

系統分為兩個核心層：

- **Harness**（`src/harness/graph.py`）：負責流程控制、安全檢查、評估、重試與錯誤恢復。以 LangGraph 實作，節點包含語言偵測、意圖分類、輸入/輸出安全檢查、Agent 執行、決定性評估、錯誤分類、回饋建構、重試決策、備援與最終化。
- **Agent Core**（`src/agent_core/agent_core.py`）：負責理解需求、呼叫工具及生成回答。內含語言解析、意圖路由、範圍檢查、工具準備、工具執行、工具補充重試、答案生成、狀態判定。

目前僅支援 **臺北市**：

- `get_weather`：即時天氣與未來 7 天預報（Open-Meteo）。
- `search_attractions`：景點搜尋（交通部觀光署，377 筆資料）。

## 2. 執行流程

使用者從 `/chat` 發送問題後，前端透過 `POST /api/v1/chat/stream` 建立 SSE 連線，傳送 `message`、`language`、`role`、`output_format`。後端由 `ChatService.run_streaming()` 建立 LangGraph 執行器（`max_retries=1`，即初始執行 + 最多 1 次重試），並在每個節點完成時透過 SSE 將事件推送到前端。

### 2.1 執行階段（Harness LangGraph 節點 + Agent Core 內部）

階段 | LangGraph 節點 | 處理內容（含 Agent Core 內部）
---|---|---
1. 語言與意圖辨識 | `language_detection` → `intent_classification` | 偵測語言（zh-TW / en / ja），分類 weather / attraction / mixed 等意圖，擷取城市及搜尋條件。
2. 輸入安全檢查 | `safety_input_check` | 檢查 Prompt Injection、PII 等風險，違規則直接攔截（fail-closed）。
3. Agent 執行 | `agent_execution` | Agent Core 判斷需要哪些工具，透過 Tool Dispatcher 執行並收集結果。內部詳見下方。
4. 輸出安全檢查 | `safety_output_check` | 檢查生成內容，違規則替換為安全拒答。
5. 結果評估 | `evaluation` | 使用決定性評估器檢查工具執行及回答品質。
6. 錯誤處理 | `error_classification` → `feedback_builder` → `retry_decision` | 分類錯誤、建立回饋，決定重試、停止或啟用備援。
7. 最終化 | `finalize` | 確認最終狀態並輸出結果。

### 2.2 Agent Core 內部流程（第 3 階段）

Agent Core 在 `agent_execution` 節點內執行，內部包含：

1. **語言解析**：優先使用指定語言，否則自動偵測。
2. **安全檢查**：採用 fail-closed 原則。
3. **意圖路由**：辨識需求並擷取搜尋條件。
4. **範圍檢查**：拒絕非臺北市、超過 7 天預報及不支援的需求。
5. **工具準備**：建立 `RequiredToolsTracker`，追蹤必要工具。
6. **工具執行**：由 LLM 決定 Tool Calling，透過 ToolDispatcher 執行。
7. **工具補充重試**：只重試未成功的必要工具，不重複執行已成功工具。
8. **答案生成**：使用 LLM 整合結果，失敗時改用規則式 `build_fallback()`。
9. **狀態判定**：產生最終執行狀態（success / partial_success / tool_error / failed / blocked / out_of_scope / no_data）。

## 3. 評估與重試機制

Agent 執行完成後，由 `src/evaluation/deterministic.py` 進行決定性評估。評估結果與執行狀態是兩個獨立維度：執行成功不代表所有評估條件都通過，評估結果也不直接等同於最終執行狀態。

### 3.1 六項評估指標

指標 | 權重 | 評估內容
---|---|---
tool_called | 20% | 是否呼叫必要工具
tool_success | 15% | 必要工具是否成功執行
parameter_accuracy | 15% | 工具參數是否正確
answer_completeness | 20% | 回答是否完整且有實質內容
groundedness | 20% | 回答是否有工具資料支持
requirement_matching | 10% | 是否符合使用者指定需求

評估結果狀態：

- **PASS**：相關評估條件皆通過。
- **FAIL**：與已知證據矛盾或缺乏依據。
- **UNKNOWN（insufficient_evidence）**：證據不足，無法判定。

### 3.2 重試策略

評估結果 | 處理方式
---|---
PASS | 直接完成
FAIL | 符合可重試條件且未達上限時重試
UNKNOWN | 不重試
超過重試上限 | 啟用 Fallback

可重試錯誤包含：`tool_error`、`wrong_tool`、`missing_evidence`、`incomplete_answer`。

`out_of_scope`、`invalid_request` 不重試。超出服務範圍的誠實拒答直接視為 PASS。

### 3.3 狀態映射（Agent Core → Harness → ChatResponse）

文件與實作需保持一致，三層狀態的轉換關係如下：

層級 | 狀態 | 說明
---|---|---
**Agent Core** 內部狀態 | `success` | 必要工具均成功，回答有資料支持
| `partial_success` | 部分工具成功，但結果不完整
| `tool_error` | 工具執行失敗或無可用資料
| `failed` | 執行失敗且無法恢復
| `blocked` | 輸入或輸出未通過安全檢查
| `out_of_scope` | 超出系統支援範圍
| `no_data` | 搜尋後沒有符合條件的資料
**Harness** 控制層狀態 | `passed` | 評估通過，無顯式終端狀態
| `failed` | 停止決策，未設定顯式終端狀態
| `fallback` | LLM 失敗，改用規則式回答
| `blocked` | 安全攔截（終端，不重試）
**ChatResponse.status** | 繼承 `final_state.status` | 最終回傳給前端的執行狀態，可為 success / partial_success / tool_error / failed / blocked / out_of_scope / no_data / fallback / passed

關鍵規則：

- 評估 PASS 不一定代表最終狀態為 `success`：Agent Core 可能已設定 `partial_success`、`no_data` 或 `out_of_scope` 等語義終端狀態，Harness 不會覆寫。
- 評估 FAIL 且為可重試錯誤 → 進入重試；重試耗盡 → 狀態設為 `fallback`。
- `blocked`（安全攔截）與 `no_data` 為終端狀態，不進入重試。
- `fallback` 永不標記為 `success`。

## 4. 前端結果呈現

前端 `ChatPage.tsx` 接收 SSE 事件，即時更新以下區塊：

區域 | 顯示內容
---|---
左側：執行監控 | 節點狀態、執行順序、耗時、工具紀錄、評估與重試原因
中間：聊天訊息 | 使用者問題與 Agent 回答、天氣及景點卡片
右側：即時資訊 | 天氣資訊、推薦景點及地圖
底部：狀態通知 | Fallback、安全攔截、超出範圍、查無資料及執行失敗

前端通知對應：

狀態 | 使用者看到的提示
---|---
fallback | 系統使用備援模式產生回答
blocked | 查詢未通過安全檢查
out_of_scope | 僅支援臺北市天氣與景點
no_data | 查無符合條件的資料
empty | 未能取得回答，請重新提問

## 5. 技術實作

### 5.1 最終回應格式（SSE `final` 事件）

後端透過 SSE `final` 事件回傳 `ChatResponse`：

欄位 | 說明
---|---
`status` | 最終執行狀態
`answer` | 最終回答文字
`structured_data.weather` | 天氣及預報資料
`structured_data.attraction_ids` | 推薦景點 ID
`structured_data.user_intent` | 使用者意圖
`structured_data.intent_confidence` | 意圖信心分數
`structured_data.language` | 使用語言
`structured_data.safety_violations` | 安全違規紀錄
`execution.tool_calls` | 工具呼叫紀錄
`execution.tool_results` | 工具執行結果
`execution.retry_count` | 重試次數
`execution.duration_ms` | 執行耗時
`execution.execution_path` | 完整執行路徑

### 5.2 主要程式碼位置

功能 | 檔案
---|---
前端聊天頁面 | `frontend/src/pages/ChatPage.tsx`
SSE 串流處理 | `frontend/src/hooks/useChatStream.ts`
前端多語系 | `frontend/src/lib/i18n.ts`
Chat API | `backend/app/api/v1/chat.py`
Chat Service | `backend/app/services/chat_service.py`
Harness 流程控制 | `src/harness/graph.py`
Harness 執行器 | `src/harness/runner.py`
Agent Core | `src/agent_core/agent_core.py`
決定性評估 | `src/evaluation/deterministic.py`
評估類型 | `src/evaluation/types.py`
安全管線 | `src/safety/pipeline.py`
Agent 狀態 | `src/state.py`
