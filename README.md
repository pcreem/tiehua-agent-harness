# Taipei Tourism AI Agent Harness

台北市觀光 AI Agent Harness —— 一個 **可控制、可驗證、可恢復** 的 AI Agent 工程專案。

使用 LangGraph 建立雙層 Agent 架構，將 Agent 執行與 Harness 控制分離，展示完整的 Agent Engineering 設計。

核心原則：**LLM 負責推理，Tools 負責執行，Evaluator 負責驗證，Harness 負責控制與恢復。**

## 1. Features

目前支援台北市兩項旅遊功能：

- **Weather**：即時天氣與未來 7 天預報（Open-Meteo）。
- **Attractions**：依行政區、分類與語意條件搜尋景點（交通部觀光署開放資料，377 筆）。支援多行政區、類別排除（例如「除了溫泉之外」）、關鍵字全文檢索（FTS5），並完整回傳景點描述。
- **Multi-language**：自動偵測使用者語言（繁體中文 zh-TW / 英文 en / 日文 ja），並以相同語言回覆；非台北市行政區的英文/日文名稱（例如 `Datong District` / `大同区`）會自動對應至標準行政區名稱後查詢。

核心工程能力：

- **Agent Orchestration**：LangGraph 管理 Agent 執行流程，雙層架構（Harness 控制 + Agent Core 執行）。
- **Safety Guardrails**：輸入／輸出／工具參數／工具結果四個安全檢查入口（純本地 Regex / PII，無外部模型依賴）。
- **Multi-stage Retrieval**：SQLite FTS5 全文檢索景點（名稱／介紹／標籤／分類），行政區硬約束不放寬。
- **Evidence-based Retrieval**：Field-level Evidence（confirmed / unknown）、Claim Validation（supported / contradicted / unknown）、Groundedness Evaluation（entity / district / category / recommendation），確保 LLM 僅基於證據產生回答，不編造資料。
- **Deterministic Evaluation**：6 個準則（tool_called / tool_success / parameter_accuracy / answer_completeness / groundedness / requirement_matching），PASS / UNKNOWN / FAIL 三種狀態。
- **Structured Error Recovery**：支援有限次重試、Fallback 與人工介入。
- **State Integrity**：確保終端狀態與重試流程正確。
- **Out-of-scope Refusal**：非台北市、住宿、餐飲、多站點路線、多日行程等超出服務範圍的查詢會誠實拒答，記為 `out_of_scope`（正確行為，非失敗）。拒答訊息會隨使用者語言（zh-TW / en / ja）自動切換。

## 2. Architecture

系統分為兩層：

**Harness Layer** —— 語言自動偵測（zh-TW / en / ja）、意圖辨識、輸入／輸出／工具參數／工具結果四個安全檢查入口、Agent 執行控制、結果評估與錯誤分類、Retry / Fallback / Human Review。

**Agent Core Layer** —— LLM Tool Calling 主導（決策呼叫 `get_weather` / `search_attractions` 與參數），意圖路由僅用於偵測服務範圍邊界，不再規則式預先派工。

```text
User Query
    ↓
Harness
    ├── Language Detection (自動偵測 zh-TW / en / ja)
    ├── Safety Check (input / output / tool_args / tool_result)
    ├── Agent Execution   ← LLM Tool Calling 決定呼叫工具與參數
    ├── Evidence-based Retrieval (SQLite FTS5)
    ├── Evaluation (deterministic, 6 criteria)
    └── Retry / Fallback
             ↓
        (get_weather / search_attractions 直呼，資料直給 LLM 生成回答)
```

詳細架構見 [docs/architecture.md](docs/architecture.md)，執行流程見 [docs/execution-flow.md](docs/execution-flow.md)。

## 3. Tech Stack

| Category | Technology |
|----------|------------|
| Backend | Python, FastAPI, LangGraph |
| Frontend | React, TypeScript, Vite |
| LLM | Kilo API |
| Database | SQLite |
| Weather | Open-Meteo |
| Safety | 本地 Regex / PII（無外部模型依賴） |
| Deployment | Docker |
| Observability | OpenTelemetry |

## 4. Evaluation & Testing

### CI 測試準則（10 項）

`tests/test_real_api_integration.py` 使用 10 項準則，驗證 Agent 執行與工具呼叫正確性：

| 準則 | 權重 | 說明 |
|------|------|------|
| `tool_called` | 8% | 是否呼叫正確工具 |
| `tool_success` | 8% | 工具呼叫是否成功 |
| `parameter_accuracy` | 12% | 參數準確性（city、district、category、language、forecast_days、Tool Schema） |
| `answer_completeness` | 10% | 回答完整性 |
| `requirement_matching` | 10% | 需求匹配 |
| `groundedness` | 17% | 根據性（不編造資料，逐項事實驗證） |
| `api_response_validity` | 8% | API 回應有效性（型別、必要欄位、數值範圍） |
| `retry_and_state_integrity` | 12% | 重試與狀態完整性 |
| `security_compliance` | 10% | 安全合規性 |
| `language_consistency` | 5% | 語言一致性 |

測試需 Kilo API Key 與網路存取，使用 Open-Meteo 真實天氣 API 與台北市景點開放資料（377 筆）進行整合測試。

```bash
python -m pytest tests/test_real_api_integration.py -v
```

### Runtime Evaluator（6 項）

`src/evaluation/deterministic.py` `DeterministicEvaluator` 執行階段評估，6 個準則：

| 準則 | 權重 | 說明 |
|------|------|------|
| `tool_called` | 0.20 | 必要工具是否被呼叫 |
| `tool_success` | 0.15 | 工具是否回傳 `success=true` |
| `parameter_accuracy` | 0.15 | `city` / `district` 是否與提問一致 |
| `answer_completeness` | 0.20 | 回答非空且非無意義短句 |
| `groundedness` | 0.20 | 回答提及的景點名稱與行政區是否來自工具結果 |
| `requirement_matching` | 0.10 | 回答是否回應使用者意圖與數量要求 |

CI 測試的 10 項指標與 Runtime Evaluator 的 6 項指標是兩個不同層級，CI 測試驗證端對端執行，Runtime Evaluator 驗證單次執行的細項品質。

詳細評估機制見 [docs/evaluation.md](docs/evaluation.md)，測試結果與策略見 [docs/testing.md](docs/testing.md)。

## 5. Prompt 策略實驗

本專案系統比較三種 Prompt 策略（Minimal / Rule-Based / ReAct），共 23 個測試案例 × 3 策略 × 3 次重複。實驗結果見 [docs/prompt_experiment.md](docs/prompt_experiment.md)，完整數據於 `experiments/prompt_comparison/`。

| 指標 | Minimal (預設) | Rule-Based | ReAct |
|------|----------------|------------|-------|
| Pass Rate | 39.1% | 26.1% | 26.1% |
| Hard Fail Rate | 21.7% | 0.0% | 0.0% |
| Macro-F1 | **0.505** | 0.280 | 0.280 |
| Avg Response Time | 8.0s | 0.3s | 0.3s |

設計決策：採用 **Minimal** 作為預設策略。雖有 21.7% Hard Fail 風險，但 Pass Rate 與 Macro-F1 顯著較高，且可透過後端 Evaluator 與 Retry 機制補救。作為觀光 AI 客服，正確回答使用者問題優於過度拒答。

## 6. Data Sources & Limitations

### 資料來源

- 景點資料：交通部觀光署開放資料，共 **377 筆**，涵蓋台北市 12 個行政區。每筆皆有完整 `description`（景點介紹），由工具直接回傳給 LLM 生成回答。
- 天氣資料：Open-Meteo。

### 服務範圍

- 僅限 **台北市** 天氣與景點查詢。
- 不支援飯店預訂、餐廳訂位、路線規劃及多日行程。

### 資料限制

- 資料集不提供 `indoor_outdoor`、`family_suitability`、`rainy_day_suitable` 等屬性，不會以這些屬性過濾景點，避免回傳 0 筆。
- 資料集確實提供的欄位（name / district / category / categories / tags / description / address / phones / source_url）為 confirmed；不存在的屬性不列為可驗證事實。

### 執行狀態（以 `src/state.py` 為準）

| 狀態 | 意義 |
|------|------|
| `success` | 找到符合條件的資料，且回答有資料支持 |
| `partial_success` | 找到相關資料，但部分條件無法確認 |
| `no_data` | 已完成合理搜尋，仍無符合條件的資料（誠實告知，非失敗） |
| `tool_error` | 資料庫連線失敗、SQL 錯誤、Timeout |
| `blocked` | 輸入/輸出觸發安全規則（安全攔截，正確行為，非失敗） |
| `out_of_scope` | 誠實拒超出服務範圍查詢（正確行為，非失敗） |
| `failed` | 執行失敗 |

評估結果（`PASS` / `UNKNOWN` / `FAIL`）與執行狀態是兩個不同概念，不應混用。

觀光資料來源：https://data.gov.tw/dataset/7777

詳細資料檢索與證據建構見 [docs/data-retrieval.md](docs/data-retrieval.md)。

## 7. Quick Start

### Requirements

- Python 3.11+
- Node.js 20+
- Kilo API Key

### Backend

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e .
cp .env.example .env
# 設定 .env 中的 KILO_API_KEY
uvicorn backend.main:app --reload --port 8000
```

### Frontend

```bash
cd frontend
npm install
npm run dev
```

開啟 http://localhost:5173

### Docker

```bash
docker-compose up --build
```

## 8. Documentation

| 文件 | 主要回答的問題 | 責任 |
|------|-------------|------|
| README.md | 這是什麼專案？有什麼特色？怎麼執行？ | 專案入口 |
| docs/architecture.md | 系統由哪些模組構成？為什麼這樣設計？ | 架構設計 |
| docs/evaluation.md | 怎麼判斷 Agent 做得對不對？PASS/UNKNOWN/FAIL 如何定義？ | 評估機制 |
| docs/safety.md | 怎麼阻止不安全的行為？Prompt Injection / PII 如何檢查？ | 安全防護 |
| docs/data-retrieval.md | 資料怎麼找？如何建立與驗證證據？Evidence Builder 流程？ | 資料檢索 |
| docs/testing.md | 如何證明系統真的有效？測試案例與結果？ | 測試策略 |
| docs/project_qa.md | 面試 Q&A 模擬，對應具體檔案與行號 | 面試準備 |
| docs/prompt_experiment.md | 三種 Prompt 策略比較實驗結果與設計決策 | Prompt 調校 |

## License

目前未提供 LICENSE 檔案，未宣稱採用特定開源授權。
