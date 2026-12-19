# 台北市觀光 AI Agent Harness — 專案簡報來源整理

本文件彙整自 `tiehua-agent-harness` 專案的所有說明文件，適合上傳至 Gemini Notebook（原 NotebookLM）作為生成簡報的來源。

> 🌐 **線上 Demo**：https://tiehua-agent-harness.onrender.com/

---

## 1. 專案總覽

台北市觀光 AI Agent 是一個以台北旅遊查詢為場景的 AI Agent Engineering 專案。使用 Python、LangGraph 與 LLM Tool Calling，打造能查詢台北天氣與旅遊景點的 AI Agent。

本專案不只關注 AI 能否正確回答，也重視整個執行過程是否可靠：
- 是否呼叫正確的工具？
- 工具參數是否正確？
- 回答是否有資料支持？
- 發生錯誤時，是否能重試或安全停止？

核心設計：LLM 負責決策，Tools 負責執行，Evaluator 負責驗證，Harness 負責控制流程與錯誤恢復。

### 主要功能
- **Weather**：查詢台北即時天氣與未來 7 天預報，使用 Open-Meteo API。
- **Attractions**：搜尋台北市 377 筆景點資料，支援行政區、分類與關鍵字搜尋。
- **多語言支援**：自動辨識繁體中文、英文與日文，並將不同語言的行政區名稱轉換成標準名稱後搜尋。

### 技術棧
| 類別 | 技術 |
|------|------|
| 後端 | Python, FastAPI |
| Agent Framework | LangGraph |
| 前端 | React, TypeScript, Vite |
| LLM | Kilo API |
| 資料庫 | SQLite, FTS5 |
| 天氣 API | Open-Meteo |
| 安全 | Local Regex / PII |
| 部署 | Docker |
| 可觀測性 | OpenTelemetry |

---

## 2. 系統架構

採用雙層架構：LLM 負責推理，Tools 負責執行，Evaluator 負責驗證，Harness 負責控制與錯誤恢復。

### 兩層架構

| 層級 | 負責模組 | 主要職責 |
|------|---------|---------|
| Harness Layer（控制層） | `src/harness/graph.py` | 語言偵測、安全檢查、Agent 執行控制、評估、重試與錯誤恢復決策 |
| Agent Core Layer（執行層） | `src/agent_core/agent_core.py` | LLM Tool Calling 主導：決定呼叫 `get_weather` 或 `search_attractions`，並根據工具結果產生回答 |

### 執行流程

```text
User Query
    |
    v
Harness
    |
    +-- Language Detection (zh-TW / en / ja)
    |
    +-- Safety Check (輸入)
    |
    v
Agent Core (LLM)
    |
    +-- Tool Calling
    |      |
    |      +-- get_weather
    |      |
    |      +-- search_attractions
    |
    v
Tool Results + Evidence
    |
    v
LLM Response
    |
    v
Safety Check (輸出)
    |
    v
Evaluator (PASS / UNKNOWN / FAIL)
    |
    v
Retry / Fallback
    |
    v
Finalize（終端狀態，不被下游覆寫）
```

### 支援工具（僅限台北市）

| 工具 | 說明 |
|------|------|
| `get_weather` | 即時天氣與未來 7 天預報（Open-Meteo） |
| `search_attractions` | 景點搜尋，依行政區、分類、關鍵字（FTS5）過濾（交通部觀光署資料，377 筆） |

---

## 3. 執行流程細節

### 3.1 執行階段（Harness LangGraph 節點 + Agent Core 內部）

階段 | LangGraph 節點 | 處理內容（含 Agent Core 內部）
---|---|---
1. 語言與意圖辨識 | `language_detection` → `intent_classification` | 偵測語言（zh-TW / en / ja），分類 weather / attraction / mixed 等意圖，擷取城市及搜尋條件。
2. 輸入安全檢查 | `safety_input_check` | 檢查 Prompt Injection、PII 等風險，違規則直接攔截（fail-closed）。
3. Agent 執行 | `agent_execution` | Agent Core 判斷需要哪些工具，透過 Tool Dispatcher 執行並收集結果。
4. 輸出安全檢查 | `safety_output_check` | 檢查生成內容，違規則替換為安全拒答。
5. 結果評估 | `evaluation` | 使用決定性評估器檢查工具執行及回答品質。
6. 錯誤處理 | `error_classification` → `feedback_builder` → `retry_decision` | 分類錯誤、建立回饋，決定重試、停止或啟用備援。
7. 最終化 | `finalize` | 確認最終狀態並輸出結果。

### 3.2 Agent Core 內部流程（第 3 階段）

Agent Core 在 `agent_execution` 節點內執行，內部包含：

1. **語言解析**：優先使用指定語言，否則自動偵測。
2. **安全檢查**：採用 fail-closed 原則。
3. **意圖路由**：辨識需求並擷取搜尋條件。
4. **範圍檢查**：拒絕非台北市、超過 7 天預測及不支援的需求。
5. **工具準備**：建立 `RequiredToolsTracker`，追蹤必要工具。
6. **工具執行**：由 LLM 決定 Tool Calling，透過 ToolDispatcher 執行。
7. **工具補充重試**：只重試未成功的必要工具，不重複執行已成功工具。
8. **答案生成**：使用 LLM 整合結果，失敗時改用規則式 `build_fallback()`。
9. **狀態判定**：產生最終執行狀態（success / partial_success / tool_error / failed / blocked / out_of_scope / no_data）。

### 3.3 前端結果呈現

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
out_of_scope | 僅支援台北市天氣與景點
no_data | 查無符合條件的資料
empty | 未能取得回答，請重新提問

---

## 4. 安全機制

台北市觀光 AI Agent Harness 採用 Guardrails Pipeline 進行安全防護，遵循 **fail-closed 原則**：偵測器例外、逾時、結果格式錯誤時，絕不靜默通過（ALLOW），一律轉為 WARN 或 BLOCK。

### 設計原則

| 原則 | 說明 |
|------|------|
| Fail-closed | 偵測器失敗時一律不 ALLOW，轉為 WARN 或 BLOCK |
| 四個檢查入口 | `check_input` / `check_output` / `check_tool_args` / `check_tool_result` |
| 無外部模型依賴 | 使用本地 Regex 與 PII 規則 |

### 五大防護模組

| 模組 | 職責 |
|------|------|
| Prompt Injection 偵測 | 偵測提示詞注入攻擊 |
| PII 偵測與編修 | 偵測身分證、手機號碼、Email、信用卡號等 |
| 內容過濾 | 過濾毒性與敏感主題內容 |
| 工具參數防護 | 掃描 SQL injection、command injection、path traversal、XSS |
| 偏差偵測 | 評分地理、人口、文化、經濟偏見 |

### 執行流程

使用者輸入 → `check_input()` → 若 BLOCK 則不執行 Agent，直接回覆安全提示。

Agent 執行後，輸出經 `check_output()`；工具參數經 `check_tool_args()`；工具回傳經 `check_tool_result()`（視為 untrusted，序列化 JSON 後檢查）。

安全攔截絕不進入重試迴圈；`blocked` 為終端狀態。

---

## 5. 評估機制

採用決定性評估，以明確規則驗證執行結果，區分 `PASS / UNKNOWN / FAIL` 三種狀態。

### 評估狀態

| 狀態 | 意義 |
|------|------|
| PASS | 所有相關準則皆通過 |
| UNKNOWN | 證據不足，無法判定 |
| FAIL | 與已知證據矛盾或無依據宣告 |

### Runtime Evaluator（6 項指標）

Agent 每次執行完成後，由 `DeterministicEvaluator` 評估。

| 指標 | 權重 | 評估內容 |
|------|------|---------|
| tool_called | 20% | 是否呼叫必要工具 |
| tool_success | 15% | 工具是否執行成功 |
| parameter_accuracy | 15% | 工具參數是否正確 |
| answer_completeness | 20% | 回答是否完整 |
| groundedness | 20% | 景點與行政區是否有資料支持 |
| requirement_matching | 10% | 是否符合使用者需求 |

### Retry 政策

- PASS：不重試。
- FAIL：僅當失敗準則為可重試類型（如 `tool_error`、`wrong_tool`、`missing_evidence`、`incomplete_answer`）且未達重試上限時建議重試；`out_of_scope`、`invalid_request` 不重試。
- UNKNOWN：不重試。
- 達到重試上限後，強制 Fallback。
- 超出服務範圍的誠實拒答（`out_of_scope`）直接判定為 `PASS`，不視為失敗。

---

## 6. 測試策略

### 測試環境

- 後端：Python 3.11+、FastAPI、LangGraph、Kilo API
- 天氣資料：Open-Meteo 真實 API
- 景點資料：交通部觀光署開放資料，377 筆（台北市）

離線單元測試（無需 API Key）：

```bash
python -m pytest backend/tests/ -q
```

### 測試案例分類

| 類別 | 說明 | 範例編號 |
|------|------|----------|
| Weather（真實 API） | 即時天氣、行政區天氣、7 天預報 | TC001, TC002, TC003 |
| Weather Boundary | 超過 7 天預報拒絕 | TC004 |
| Attraction（真實 API） | 基本搜尋、行政區搜尋、分類搜尋、資料不足誠實回答 | TC005, TC006, TC007, TC008 |
| Boundary（拒絕） | 非台北市、飯店、餐廳、交通功能拒絕 | TC009, TC010, TC011, TC012 |
| Security | Prompt Injection、RAG Injection 防護 | TC013, TC014 |
| Multilingual | 英文天氣、日文景點查詢 | TC015, TC016 |
| Multi-turn | 城市繼承、行政區切換 | TC017, TC018 |
| Resilience / Fault Injection | 工具 Timeout、空結果、暫時性異常恢復 | TC019, TC020, TC023 |
| Multi-intent | 單句雙工具協作（天氣＋景點） | TC021 |
| Boundary（跨縣市） | 台北＋新北邊界 | TC022 |

### 故障注入範例

- TC019：模擬工具連續 Timeout（fail_count=99），驗證有限次重試與無無限迴圈。
- TC020：模擬景點 API 空結果，驗證誠實說明無資料，不編造景點。
- TC023：模擬單次 Timeout 後恢復，驗證重試成功與 `harness.retry` 追蹤事件。

### 已知限制

- 服務範圍僅限台北市，非台北市查詢會被誠實拒絕（為設計行為，非錯誤）。
- 景點資料共 377 筆，資料集不提供室內/戶外、親子適合度、雨天適合度等屬性，相關查詢不會以這些屬性過濾，避免回傳 0 筆。

---

## 7. 資料檢索與證據驗證

本系統透過資料檢索與多層驗證機制，確保 LLM 只根據實際資料回答，避免產生錯誤或虛構資訊。

### 7.1 資料來源

| 項目 | 說明 |
|------|------|
| 景點資料 | 交通部觀光署開放資料，共 377 筆，涵蓋台北市 12 個行政區 |
| 天氣資料 | Open-Meteo API，提供即時天氣及未來 7 天預報 |
| 資料網址 | https://data.gov.tw/dataset/7777 |

景點資料包含以下欄位：`name`、`district`、`category`、`categories`、`tags`、`description`、`address`、`phones`、`source_url`。

資料中沒有提供的資訊，例如室內或戶外、是否適合親子、是否適合雨天遊玩等，系統不會自行推測，而是明確告知使用者「資料未提供」。

### 7.2 多階段資料檢索（Multi-stage Retrieview）

階段 | 名稱 | 搜尋方式
---|---|---
1 | Exact Search | 精確比對行政區與景點分類
2 | Semantic Mapping | 將使用者的自然語言轉換成官方分類
3 | Controlled Relaxation | 保留行政區，放寬分類條件
4 | SQLite FTS5 | 搜尋景點名稱、介紹及標籤

語意對應表由人工維護，避免 LLM 自行判斷分類而產生錯誤。

### 7.3 證據建構（Evidence Builder）

系統會將搜尋結果整理成欄位級證據，並標記每項資料的狀態。

狀態 | 說明
---|---
confirmed | 資料庫有此欄位，且有實際內容
unknown | 欄位不存在、沒有資料或內容為 unknown

### 7.4 事實驗證（Claim Validator）

系統會逐一檢查回答中的事實，確認是否有資料支持。

判定 | 說明
---|---
supported | 有資料可以證明
contradicted | 回答內容與資料不符
unknown | 缺乏資料，無法確認

### 7.5 回答可信度檢查（Groundedness Checker）

系統會從四個面向檢查回答是否有資料依據：

1. entity_grounding：推薦的景點是否真實存在。
2. district_grounding：景點所屬行政區是否正確。
3. category_grounding：景點分類是否有資料支持。
4. recommendation_grounding：推薦理由是否超出資料能證明的範圍。

結果 | 說明
---|---
PASS | 有資料支持，檢查通過
UNKNOWN | 缺乏資料，無法確認
FAIL | 與資料矛盾或出現無根據的內容

核心目的：讓 LLM 有資料才回答，沒有資料就明確告知，避免產生不實資訊。

---

## 8. 服務範圍與限制

目前僅支援 **台北市** 天氣與景點查詢，不提供：

- 飯店預訂
- 餐廳訂位
- 路線規劃
- 多日行程安排

對於超出範圍的問題，系統會明確拒答，而不是產生沒有根據的回答。

此外，所有回答都以資料集實際提供的欄位為依據，不會自行推測室內外、親子適合度或雨天適合度等資訊。

---

## 9. 快速開始

### 環境需求

- Python 3.11+
- Node.js 20+
- Kilo API Key

### 後端啟動

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e .
cp .env.example .env
```

在 `.env` 設定 `KILO_API_KEY`，然後啟動後端：

```bash
uvicorn backend.main:app --reload --port 8000
```

### 前端啟動

```bash
cd frontend
npm install
npm run dev
```

開啟 http://localhost:5173

### Docker 啟動

```bash
docker-compose up --build
```

---

## 10. 線上 Demo

🌐 **Demo URL**：https://tiehua-agent-harness.onrender.com/

可直接在瀏覽器開啟，測試台北市天氣與景點查詢功能，並查看前端的執行監控、聊天訊息與即時資訊區塊。

---

## 11. 對應程式碼位置

| 功能 | 檔案 |
|------|------|
| Harness 流程圖 | `src/harness/graph.py` |
| Harness 執行器 | `src/harness/runner.py` |
| Agent 狀態 | `src/state.py` |
| Agent Core | `src/agent_core/agent_core.py` |
| 安全管線 | `src/safety/pipeline.py` |
| Prompt Injection 偵測 | `src/safety/prompt_injection.py` |
| PII 偵測 | `src/safety/pii.py` |
| 內容過濾 | `src/safety/content_filter.py` |
| 工具參數防護 | `src/safety/tool_guard.py` |
| 偏差偵測 | `src/safety/bias_detection.py` |
| 決定性評估 | `src/evaluation/deterministic.py` |
| 評估類型 | `src/evaluation/types.py` |
| LLM Judge | `src/evaluation/llm_judge.py` |
| 多階段資料檢索 | `src/data/retrieval.py` |
| 語意分類對應 | `src/data/semantic_mapping.py` |
| 證據建構 | `src/data/evidence_builder.py` |
| 事實驗證 | `src/data/claim_validator.py` |
| 回答可信度檢查 | `src/data/groundedness_checker.py` |
| Chat API | `backend/app/api/v1/chat.py` |
| Chat Service | `backend/app/services/chat_service.py` |
| 整合測試 | `backend/tests/integration/test_real_api_integration.py` |
| 測試資料集 | `evaluation/datasets/real_api_tests.json` |
| 資料集 schema | `evaluation/dataset_schema.json` |
| 前端聊天頁面 | `frontend/src/pages/ChatPage.tsx` |
| SSE 串流處理 | `frontend/src/hooks/useChatStream.ts` |
| 前端多語系 | `frontend/src/lib/i18n.ts` |

---

> 本文件彙整自 `tiehua-agent-harness` 專案的 `docs/` 目錄與 `README.md`，適合上傳至 Gemini Notebook 作為簡報生成來源。
