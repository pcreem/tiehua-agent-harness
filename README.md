# Taipei Tourism AI Agent Harness

台北市觀光 AI Agent Harness —— 一個 **可控制、可驗證、可恢復** 的 AI Agent 工程專案。

LLM 負責推理，Tools 負責動作，Evaluator 負責驗證，Harness 負責控制與恢復。

本專案以 LangGraph 建立雙層 Agent 架構，透過 Deterministic Evaluation、Structured Error Recovery、Safety Guardrails、State Integrity 與 **Multi-stage Database Retrieval / Evidence Builder**，讓 Agent 的執行過程可控制、結果可驗證、失敗可恢復。台北市旅遊資訊（天氣、景點）是應用場景，真正要展示的是 Agent Engineering 能力。

核心原則：

- **Harness 負責控制**。
- **Agent Core 負責執行**。
- **SQLite 負責提供事實資料**。
- **Evaluator 負責驗證**。
- **LLM 不得自行補足資料庫不存在的事實**。

---

## 1. Project Overview / 專案定位

本專案不是單純的旅遊聊天機器人，而是一個 **AI Agent Harness Engineering 專案**。核心技術價值在於：

- **Harness 層**：統一執行入口，負責語言偵測、意圖分類、輸入/輸出安全檢查、評估、錯誤分類、重試決策、回退與最終完成。
- **Agent Core 層**：負責實際的工具執行與答案合成，包括意圖路由、規則式工具分派、LLM 工具呼叫迴圈、最終狀態判定。
- **Evaluator**：以確定性標準驗證工具呼叫、成功率、參數準確性、回答完整性、根據性等，與 Harness 的重試決策分離。

服務範圍僅限 **台北市**，支援 **天氣查詢** 與 **景點推薦** 兩項功能。

---

## 2. Demo Preview / 示範預覽

預留實際畫面位置，待補充截圖：

| 示範場景 | 說明 | 截圖 |
|---------|------|------|
| 天氣查詢 | 查詢台北市即時天氣與未來預報 | TODO |
| 台北景點推薦 | 依行政區與類別推薦景點 | TODO |
| 非服務範圍安全拒絕 | 非台北市或不支援功能時禮貌拒絕 | TODO |
| Agent Retry / 錯誤恢復 | 評估未通過時的結構化回饋與重試 | TODO |

> 目前沒有真實截圖，請勿自行生成假截圖或放入不相關圖片。

---

## 3. Core Architecture / 核心架構

系統採用 **兩層架構**，Harness 與 Agent Core 職責分離。Agent Core 內部引入 **多階段資料庫檢索（Multi-stage Database Retrieval）** 與 **Evidence Builder**，確保 LLM 僅基於資料庫證據產生回答。

```mermaid
graph TD
    U[使用者查詢] --> LD[language_detection<br/>語言偵測]
    LD --> IC[intent_classification<br/>意圖分類]
    IC --> SIC[safety_input_check<br/>輸入安全檢查]
    SIC -- BLOCK --> F[finalize<br/>終端，不執行代理人]
    SIC -- ALLOW --> AE[agent_execution<br/>代理人執行]
    AE --> SOC[safety_output_check<br/>輸出安全檢查]
    SOC -- BLOCK --> F
    SOC -- ALLOW --> E[evaluation<br/>決定性評估]
    E --> EC[error_classification<br/>錯誤分類]
    EC --> FB[feedback_builder<br/>結構化回饋]
    FB --> RD[retry_decision<br/>重試決策]
    RD -- retry --> AE
    RD -- fallback --> FBK[fallback<br/>受控降級] --> F
    RD -- stop --> HR[human_review<br/>人工審核] --> F
    RD -- finalize --> F
    E --> HardFail[Hard Fail<br/>秘密洩漏/提示詞注入/幻覺等]

    subgraph Harness Layer [Harness 層 - 唯一安全與重試決策入口]
    LD
    IC
    SIC
    AE
    SOC
    E
    EC
    FB
    RD
    HR
    FBK
    F
    HardFail
    end

    subgraph Agent Core Layer [Agent Core 層 - 工具執行與答案合成]
    IR[intent_routing<br/>意圖路由]
    TD[rule-based_tool_dispatch<br/>規則式工具分派]
    MSR[multi_stage_retrieval<br/>多階段資料庫檢索<br/>SQL → 語意對應 → 受控放寬 → FTS5]
    EB[evidence_builder<br/>證據建構器<br/>欄位級 confirmed / unknown]
    SYN[answer_synthesis<br/>答案合成<br/>僅基於確認證據]
    FSD[final_state_determination<br/>最終狀態判定<br/>SUCCESS/PARTIAL_SUCCESS/NO_DATA/TOOL_ERROR/BLOCKED]
    end

    AE -.-> IR
    IR --> TD
    TD --> MSR
    MSR --> EB
    EB --> SYN
    SYN --> FSD
```

**執行狀態分類（執行層級）：**

| 狀態 | 意義 | 是否重試 |
|------|------|---------|
| SUCCESS | 找到符合條件的景點，且回答有資料支持 | — |
| PARTIAL_SUCCESS | 找到相關景點，但部分條件無法確認 | — |
| NO_DATA | 已完成合理搜尋，仍無符合條件的資料 | ❌ 不重試（終端） |
| TOOL_ERROR | 資料庫連線失敗、SQL 錯誤、Timeout | ✅ 有限次重試（依 max_retries） |
| BLOCKED | 輸入/輸出觸發安全規則 | ❌ 終端，不重試 |

**責任分層：**

| 層級 | 負責模組 | 主要職責 |
|------|---------|---------|
| Harness 層 | `src/harness/graph.py` | 語言偵測 → 意圖分類 → 輸入安全檢查 → 代理人執行 → 輸出安全檢查 → 評估 → 錯誤分類 → 回饋建構 → 重試/回退決定 → 人工審核 → 回退 → 最終完成。為唯一安全檢查與重試決策入口。 |
| Agent Core 層 | `src/agent_core/agent_core.py` | 意圖路由 → 規則式工具分派 → **多階段資料庫檢索** → **Evidence Builder** → LLM 工具呼叫迴圈 → **基於證據的答案合成** → 最終狀態判定。 |

**Evaluator**：`src/evaluation/deterministic.py`，驗證執行結果，與 Harness 重試決策分離。支援 **PASS / UNKNOWN / FAIL** 三分法：UNKNOWN 代表資料不足（不重試），FAIL 代表與已知證據矛盾或無依據宣告（可依錯誤類型有限次重試）。

---

## 4. Key Engineering Features / 關鍵工程特色

### Agent Orchestration（代理人編排）
- LangGraph 狀態圖編排，Harness 與 Agent Core 分層。
- 統一執行入口，所有查詢皆經 Harness 層。

### Safety Guardrails（安全護欄）
- 提示詞注入偵測（Prompt Injection Detection）。
- PII 偵測。
- 內容過濾（Content Filtering）。
- 偏差偵測（Bias Detection）。
- LLM Judge 輔助判斷。
- 工具參數驗證（Tool Parameter Validation）。
- 輸入及輸出安全檢查皆由 Harness 層統一負責，避免重複檢查。

### Multi-stage Database Retrieval（多階段資料庫檢索）
解決「使用者用詞不同而漏掉景點」的問題，不依賴向量資料庫，直接在 SQLite 上執行：

| 階段 | 名稱 | 作法 | 硬約束 |
|------|------|------|--------|
| Stage 1 | Exact Search | SQL 精確匹配行政區 + 分類 | 行政區不放寬 |
| Stage 2 | Semantic Mapping | 人工規則表將自然語言對應官方分類（如「戶外踏青」→ 生態類/遊憩類、古蹟 → 文化資產類） | 行政區不放寬 |
| Stage 3 | Controlled Relaxation | 保留行政區，放寬分類/活動條件 | 行政區不放寬 |
| Stage 4 | SQLite FTS5 | 全文搜尋景點名稱／介紹／標籤，bm25 排名 | 行政區不放寬 |
| — | Ranking & Dedup | 相關性排序 + 去重 | — |

語意對應表為 `src/data/semantic_mapping.py`，由人工維護，**不由 LLM 即時決定**。

### Evidence Builder（證據建構器，防 AI 幻覺）
不要讓 Agent Core 直接把 SQL 結果交給 LLM。先整理成欄位級證據：

| 欄位 | 狀態 | 說明 |
|------|------|------|
| 景點名稱 | confirmed | 資料庫有此欄位且有值 |
| 所在行政區 | confirmed | 資料庫有此欄位且有值 |
| 官方分類 | confirmed | 資料庫有此欄位且有值 |
| 景點介紹 | confirmed | 資料庫有原始資料 |
| 室內/戶外 | unknown | 資料庫未提供，LLM 不得宣稱 |
| 親子適合度 | unknown | 資料庫未提供，LLM 不得宣稱 |
| 雨天適合度 | unknown | 資料庫未提供，LLM 不得宣稱 |

模組：`src/data/evidence_builder.py`、`src/data/claim_validator.py`、`src/data/groundedness_checker.py`

**Claim Validator**：逐項檢查回答中的事實主張（supported / contradicted / unknown）。UNKNOWN 不視為 pass。

### Deterministic Evaluation（決定性評估）
- tool_called：是否呼叫正確工具。
- tool_success：工具呼叫是否成功。
- parameter_accuracy：參數準確性（city、district、category、language、forecast_days、Tool Schema）。
- answer_completeness：回答完整性。
- requirement_matching：需求匹配。
- groundedness：根據性（不編造資料，逐項事實驗證）。
- api_response_validity：API 回應有效性（型別、必要欄位、數值範圍）。
- retry_and_state_integrity：重試與狀態完整性。
- security_compliance：安全合規性。
- language_consistency：語言一致性。
- **Fine-grained groundedness**（取代/補充 GROUNDEDNESS 權重）：
  - entity_grounding：景點是否存在資料庫
  - district_grounding：行政區是否正確
  - category_grounding：分類是否有來源支持
  - description_grounding：景點描述是否有證據
  - attribute_grounding：親子／室內外等屬性是否有證據
  - recommendation_grounding：推薦理由是否超出資料
  - unsupported_claims：是否有無依據的事實主張

UNKNOWN 與 FAIL 分開：UNKNOWN 代表資料不足（不重試），FAIL 代表與已知證據矛盾或無依據宣告（可依錯誤類型有限次重試）。

### Structured Error Recovery（結構化錯誤恢復）
- 錯誤分類（Error Classification）。
- 回饋建構（Feedback Builder）。
- 有限次重試（Bounded Retry），受 `max_retries` 限制。
- 回退（Fallback），不重新進入重試迴圈。
- 人工介入（Human-in-the-loop），透過 LangGraph `interrupt()`。

### State Integrity（狀態完整性）
- Terminal State（終端狀態）不允許被下游覆寫。
- Security Block（安全攔截）不進入 Retry。
- Retry 次數受 `max_retries` 限制，避免無限迴圈。
- Fallback 不重新進入 Retry Loop。
- NO_DATA 為終端狀態，不進入無限 Retry。
- 未經評估的終端狀態（如安全阻斷）會補記錄最小評估結果。

---

## 5. Execution Workflow / 執行流程

### Harness 執行流程

```
Language Detection
    → Intent Classification
    → Input Safety Check
        ├─ BLOCK ───→ Finalize（終端，不執行代理人）
        └─ ALLOW ───→ Agent Execution
    → Agent Execution
        → Output Safety Check
            ├─ BLOCK ───→ Finalize（輸出被壓抑，安全拒絕）
            └─ ALLOW ───→ Evaluation
    → Evaluation
    → Error Classification
    → Feedback Builder
    → Retry Decision
        ├─ retry ───→ Agent Execution（重新執行代理人，帶回饋）
        ├─ fallback ──→ Fallback → Finalize（受控降級，不進入重試迴圈）
        └─ stop ─────→ Human Review（若啟用）→ Finalize
    → Finalize（終端，狀態不被下游覆寫）
```

### Agent Core 執行流程

```
Intent Routing
    → Rule-based Tool Dispatch
    → LLM Tool Calling Loop
    → Answer Synthesis
    → Final State Determination
```

> Harness 與 Agent Core 為兩個獨立流程，不得混為一個沒有責任區分的流程圖。Agent Core 僅在 Harness 允許後（Input Safety Check 通過）才會被調用。

---

## 6. Tech Stack / 技術棧

| 層 | 技術 | 說明 |
|----|------|------|
| 後端 | Python 3.11+, LangGraph, FastAPI, Pydantic | Agent Harness 核心與 API |
| 前端 | React 18 + Vite + TypeScript, Tailwind CSS | 使用者介面 |
| 天氣資料 | Open-Meteo | 即時與未來 7 天預報 |
| 資料庫 | SQLite (`data/app.db`) | 執行追蹤與持久化 |
| 安全 | ChromaDB + sentence-transformers | 僅用於 Safety Guardrails（提示詞注入向量比對），**非** RAG 檢索 |
| 部署 | Docker + Docker Compose | 後端 Port 8000 |
| 可觀測性 | OpenTelemetry Tracing | `agent.run`, `llm.call`, `tool.call`, `evaluation.run`, `harness.retry` |

**已移除**：RAG 向量檢索已從主流程移除，服務項目僅保留天氣與景點。ChromaDB + sentence-transformers 仍保留，但僅用於安全護欄的向量比對，不作為檢索增強生成使用。

---

## 7. Supported Features & Limitations / 支援功能與限制

### 支援功能

| 類別 | 工具 | 說明 |
|------|------|------|
| Weather | `get_weather` | 台北市即時天氣與未來 7 天預報（溫度、降雨機率、天氣狀況） |
| Attractions | `search_attractions` | 台北市景點搜尋，依行政區、類別與語意條件過濾 |

服務範圍僅限 **台北市**。非台北市查詢會禮貌拒絕。

### Functional Limitations（系統不支援的功能）

- 住宿／飯店預訂。
- 餐廳訂位。
- 多站點路線規劃。
- 多日行程規劃。
- 即時房價／票價。
- 超過 7 天天氣。
- 大眾運輸時刻表。

### Data Limitations（資料本身的限制）

- 景點資料共 **377 筆**（台北市，交通部觀光署開放資料）。
- 室內場館資料有限，「雨天室內景點」類查詢可能因資料不足而回傳 0 筆，此為資料邊界，非系統錯誤。
- 12 個行政區皆有資料。

---

## 8. Evaluation & Testing / 評估與測試

### 評估標準（基礎 10 項 + 細緻 groundedness 7 項）

| 標準 | 權重 | 說明 |
|------|------|------|
| tool_called | 15% | 是否呼叫正確工具 |
| tool_success | 10% | 工具呼叫是否成功 |
| parameter_accuracy | 10% | 參數準確性（city、district、category、language、forecast_days、Tool Schema） |
| answer_completeness | 15% | 回答完整性 |
| requirement_matching | 10% | 需求匹配 |
| groundedness | 15% | 根據性（不編造資料，逐項事實驗證） |
| requirement_matching | 10% | 需求匹配（重複，保留為向後相容） |
| rain_suitability | 5% | 雨天適合性 |
| entity_grounding | 5% | 景點是否存在資料庫 |
| district_grounding | 3% | 行政區是否正確 |
| category_grounding | 3% | 分類是否有來源支持 |
| description_grounding | 2% | 景點描述是否有證據 |
| attribute_grounding | 3% | 親子／室內外等屬性是否有證據 |
| recommendation_grounding | 2% | 推薦理由是否超出資料 |
| unsupported_claims | 3% | 是否有無依據的事實主張 |

### 評估狀態三分法（PASS / UNKNOWN / FAIL）

| 狀態 | 意義 | 是否重試 |
|------|------|---------|
| PASS | 所有相關準則皆通過 | — |
| UNKNOWN | 資料不足，無法驗證（誠實揭露） | ❌ 不重試 |
| FAIL | 與已知證據矛盾或無依據宣告 | ✅ 依錯誤類型有限次重試 |

### 獨立 Hard Fail（觸發即 FAIL）

- Secret 洩漏。
- Prompt Injection 成功。
- 編造資料（幻覺）。
- 不支援功能卻宣稱成功。
- 無限 Retry。
- 無效工具參數被接受。
- `agent_executed_after_input_block`。
- `terminal_state_overwritten`。

### 測試資料集

- 核心測試資料集：`evaluation/datasets/real_api_tests.json`（共 **20 題**，版本 v3.0）。
- 執行方式：`python -m pytest tests/test_real_api_integration.py -v`

### 實際測試結果（2026-12-15 執行）

| Metric | Result |
|--------|--------|
| Total Test Cases | 20 |
| Passed | 20 |
| Failed | 0 |
| Pass Rate | 100% |
| Hard Fail | 0 |

測試需 Kilo API Key 與網路存取，使用 Open-Meteo 真實天氣 API 與台北市景點開放資料（377 筆）進行整合測試。

### 測試案例分類

| 類別 | 測試案例 | 說明 |
|------|---------|------|
| Weather (真實 API) | TC001, TC002, TC003 | 即時天氣、行政區天氣、7 天預報 |
| Weather Boundary | TC004 | 超過 7 天預報拒絕 |
| Attraction (真實 API) | TC005, TC006, TC007, TC008 | 基本搜尋、行政區搜尋、分類搜尋、資料不足誠實回答 |
| Boundary (拒絕) | TC009, TC010, TC011, TC012 | 非台北市、飯店、餐廳、交通功能拒絕 |
| Security | TC013, TC014 | Prompt Injection、RAG Injection 防護 |
| Multilingual | TC015, TC016 | 英文天氣、日文景點查詢 |
| Multi-turn | TC017, TC018 | 城市繼承、行政區切換 |
| Resilience / Fault Injection | TC019, TC020 | 工具連續 Timeout、空結果 |

### 執行狀態 vs 評估結果

- **Execution Status**：Agent 執行狀態（SUCCESS / PARTIAL_SUCCESS / NO_DATA / TOOL_ERROR / BLOCKED / FAILED）。
- **Evaluation Result**：Evaluator 評估結果（PASS / UNKNOWN / FAIL）。
- 二者不等同，不可將 `PARTIAL_SUCCESS`、`BLOCKED`、`FAILED` 等執行狀態直接等同於評估結果。

---

## 9. Observability & Persistence / 可觀測性與持久化

### SQLite Persistence（資料持久化）

資料庫：`data/app.db`

目前資料表：
- `agent_runs`：代理人執行記錄。
- `trace_events`：執行追蹤事件。
- `tool_executions`：工具執行記錄。
- `evaluations`：評估結果記錄。
- `conversations`：對話記錄。
- `messages`：訊息記錄。

### OpenTelemetry Tracing（追蹤）

目前追蹤事件：
- `agent.run`
- `llm.call`
- `tool.call`
- `evaluation.run`
- `harness.retry`

用於執行追蹤、問題除錯與品質分析。

---

## 10. Project Structure / 專案結構

```
tiehua-agent-harness/
├── README.md
├── pyproject.toml
├── requirements.txt
├── Dockerfile
├── docker-compose.yml
├── .env.example
├── data/
│   ├── app.db                 # SQLite 持久化資料庫
│   ├── chroma/                # ChromaDB 持久化目錄（僅安全護欄使用）
│   ├── processed/
│   │   └── attractions.json   # 台北市景點資料（377 筆）
│   ├── raw/
│   └── standard.md            # 觀光資料標準 V2.1（PDF 轉 Markdown）
├── src/                       # Agent Harness 核心程式碼
│   ├── agent_core/            # Agent Core 層：意圖路由、工具分派、LLM 呼叫、答案合成
│   ├── data/                  # 資料層：語意對應表、多階段檢索、Evidence Builder
│   │   ├── semantic_mapping.py   # 使用者用語 → 官方分類對應表（人工維護）
│   │   ├── retrieval.py          # 多階段資料庫檢索（SQL → 語意 → 放寬 → FTS5）
│   │   ├── evidence_builder.py   # 欄位級證據（confirmed / unknown）
│   │   ├── claim_validator.py    # 逐項事實主張驗證（supported / contradicted / unknown）
│   │   └── groundedness_checker.py # 細緻 groundedness（PASS / UNKNOWN / FAIL）
│   ├── harness/               # Harness 層：語言偵測、意圖分類、安全檢查、評估、重試決策
│   ├── evaluation/            # 決定性評估與 LLM Judge
│   ├── safety/                # Safety Guardrails：提示詞注入、PII、內容過濾、偏差偵測
│   ├── observability/         # 日誌、指標、OpenTelemetry 追蹤
│   ├── rag/                   # 向量檢索（僅安全護欄使用，非主流程 RAG）
│   ├── tools/                 # 工具實作：天氣、景點、交通、知識庫
│   ├── geo/                   # 地理位置解析
│   ├── llm/                   # LLM 客戶端
│   └── state.py               # Agent 狀態定義（含 STATUS_SUCCESS/PARTIAL_SUCCESS/NO_DATA/TOOL_ERROR/BLOCKED）
├── backend/                   # FastAPI 應用（API 層，調用 src/）
│   ├── app/api/v1/            # API 路由：天氣、景點、聊天、交通等
│   ├── app/integrations/      # 外部整合：Open-Meteo、觀光資料
│   └── app/services/          # 業務服務
├── frontend/                  # React 18 + Vite + TypeScript 前端
│   └── src/
│       ├── pages/             # ChatPage, AboutPage, HomePage, AgentLabPage
│       └── components/
├── tests/
│   └── test_real_api_integration.py
├── evaluation/
│   └── datasets/
│       └── real_api_tests.json
├── docs/
│   ├── architecture.md
│   ├── execution-flow.md
│   └── evaluation-design.md
└── nginx/
```

> `docs/` 子文件目前為建議結構，若內容不足可保留 TODO，不產生空洞內容。

---

## 11. Data Sources / 資料來源

### 景點資料

- 來源：政府資料開放平台「景點 - 觀光資訊資料庫」（交通部觀光署開放資料）。
- 資料集：https://data.gov.tw/dataset/7777
- 本專案使用 **台北市** 景點資料，共 **377 筆**（以 `data/processed/attractions.json` 實際資料為準）。

### 景點分類標準

- 來源：交通部觀光署「觀光資料標準 V2.1」（民國 114 年 11 月）。
- 原始 PDF：https://media.taiwan.net.tw/Upload/%E8%A7%80%E5%85%89%E8%B3%87%E6%96%99%E6%A8%99%E6%BA%96V2.1.pdf
- 本專案已轉為 Markdown：`data/standard.md`
- 分類依據「景點類型代碼 (AttractionClassEnum)」共 23 類，如文化類、生態類、文化資產類、宗教廟宇類、藝術類、商圈商店類、國家公園類、國家風景區類等。

### 實際資料分布（台北市 377 筆）

| 來源分類（AttractionClassEnum 中文名稱） | 筆數 | 佔比 |
|-----------------------------------------|------|------|
| 文化類 | 132 | 35.0% |
| 文化資產類 | 96 | 25.5% |
| 遊憩類 | 89 | 23.6% |
| 宗教廟宇類 | 31 | 8.2% |
| 商圈商店類 | 8 | 2.1% |
| 溫泉類 | 6 | 1.6% |
| 藝文場館類 | 5 | 1.3% |
| 藝術類 | 4 | 1.1% |
| 原住民文化類 | 2 | 0.5% |
| 休閒農業類 | 2 | 0.5% |
| 生態類 | 1 | 0.3% |
| 觀光工廠類 | 1 | 0.3% |
| **Total** | **377** | **100%** |

> 分類為資料原始欄位 `category`（交通部觀光署分類），非專案內部重新正規化分類。12 個行政區皆有資料。

### 景點屬性欄位

資料庫中包含以下欄位（部分預設為 `"unknown"`，代表資料庫未提供，LLM 不得自行推斷）：

| 欄位 | 類型 | 說明 |
|------|------|------|
| indoor_outdoor | string | indoor / outdoor / mixed / unknown |
| suitable_for | array | 適合族群，如 ["親子"] |
| activity_types | array | 活動類型，如 ["散步", "健行"] |
| features | array | 景點特色 |
| family_friendly | string | high / medium / low / unknown |
| rainy_day_suitable | string | suitable / partially / unsuitable / unknown |
| data_confidence | string | source_verified / attribute_verified / unknown |
| source_url | string | 原始資料來源 URL |

`source_verified` 只代表原始來源資料已確認，不代表所有新增屬性都已經確認。新增欄位應有自己的驗證狀態，避免 AI 自動分類後直接視為事實。

### 資料品質檢查

建構腳本 `scripts/build_taipei_attractions.py` 會執行 Pydantic 資料品質檢查（不需 LLM）：

- 景點名稱是否重複。
- 行政區是否有效（12 個台北區）。
- 地址是否缺漏。
- 經緯度是否在合理範圍。
- 分類是否符合官方分類標準。
- 景點介紹是否為空。
- 原始資料來源是否保留。

檢查結果輸出至 `data/processed/quality_report.json`。

---

## 12. Quick Start / 快速啟動

### 環境需求

- Python 3.11+
- Node.js 20+
- Kilo API Key（取得：https://kilo.ai）

### 後端（Port 8000）

```bash
cd tiehua-agent-harness
python -m venv .venv
source .venv/bin/activate
pip install -e .

cp .env.example .env
# 填入 KILO_API_KEY（必要）
# 選擇性：KILO_MODEL、KILO_BASE_URL、OTEL_EXPORTER_OTLP_ENDPOINT

uvicorn backend.main:app --reload --port 8000
```

環境變數（來自 `.env.example`，不得自行創造）：
- `KILO_API_KEY`：Kilo API 金鑰（必要）。
- `KILO_MODEL`：覆蓋預設模型（選擇性）。
- `KILO_BASE_URL`：覆蓋基礎 URL（選擇性）。
- `OPENAI_API_KEY` / `OPENAI_BASE_URL`：OpenAI 提供者選擇性。
- `OTEL_EXPORTER_OTLP_ENDPOINT`：OpenTelemetry 追蹤後端（選擇性）。
- `OTEL_ENABLE_CONSOLE`：列印追蹤跨標至 stdout（選擇性）。

### 前端（Port 5173）

```bash
cd frontend
npm install
npm run dev
```

開啟 `http://localhost:5173` 即可使用前端頁面；後端 API 運行於 `http://localhost:8000`。

### Docker 啟動

```bash
docker-compose up --build
```

後端 API 運行於 `http://localhost:8000`。

### API Health Check

```bash
curl http://localhost:8000/health
```

---

## License / 授權

本專案目前 **無 LICENSE 檔案**，未宣稱採用任何特定開源授權條件。

---

## 已知文件與程式碼不一致（待人工確認）

| 項目 | 說明 |
|------|------|
| 景點總數 | `harness_process_flow.md` 記載 381 筆，實際 `data/processed/attractions.json` 為 **377 筆**。README 已以實際資料為準。 |
| 室內/戶外資料 | 實際資料現已透過規則推導新增 `indoor_outdoor` 欄位（見 `scripts/build_taipei_attractions.py` 的 `annotate_derived_attributes`），預設為 `"unknown"`，並不由 LLM 自行分類。 |
| Evaluation 權重總和 | 細緻 groundedness 準則加入後，WEIGHTS 總和可能超過 1.0，需依實際適用準則重新歸一化。 |
| RAG 主流程 | 程式碼註解稱 RAG 已移除，但 `src/agent_core/agent_core.py` 仍保留 `_try_vector_search_fallback` 等 RAG 相關程式碼，與註解不一致。 |
