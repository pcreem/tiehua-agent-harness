# Taipei Tourism AI Agent Harness

台北市觀光 AI Agent Harness —— 一個 **可控制、可驗證、可恢復** 的 AI Agent 工程專案。

使用 LangGraph 建立雙層 Agent 架構，將 Agent 執行與 Harness 控制分離，展示完整的 Agent Engineering 設計。

核心原則：**LLM 負責推理，Tools 負責執行，Evaluator 負責驗證，Harness 負責控制與恢復。**

## 1. Features

目前支援台北市兩項旅遊功能：

- **Weather**：即時天氣與未來 7 天預報（Open-Meteo）。
- **Attractions**：依行政區、分類與語意條件搜尋景點（交通部觀光署開放資料，377 筆）。支援多行政區、類別排除（例如「除了溫泉之外」）、關鍵字全文檢索（FTS5），並完整回傳景點描述。

核心工程能力：

- **Agent Orchestration**：LangGraph 管理 Agent 執行流程。
- **Safety Guardrails**：輸入／輸出安全檢查與 Prompt Injection 防護（純本地 Regex，無外部模型依賴）。
- **Multi-stage Retrieval**：SQLite FTS5 全文檢索景點（名稱／介紹／標籤／分類）。
- **Deterministic Evaluation**：以明確規則驗證執行結果（PASS / UNKNOWN / FAIL）。
- **Structured Error Recovery**：支援有限次重試、Fallback 與人工介入。
- **State Integrity**：確保終端狀態與重試流程正確。
- **Out-of-scope Refusal**：非台北市、住宿、餐飲、多站點路線、多日行程等超出服務範圍的查詢會誠實拒答，並記為 `blocked`（正確行為，非失敗）。

## 2. Architecture

系統分為兩層：

**Harness Layer** —— 語言與意圖辨識、輸入／輸出安全檢查、Agent 執行控制、結果評估與錯誤分類、Retry / Fallback / Human Review。

**Agent Core Layer** —— LLM Tool Calling 主導（決策呼叫 get_weather / search_attractions 與參數），意圖路由僅用於偵測服務範圍邊界，不再規則式預先派工。

```text
User Query
    ↓
Harness
    ├── Safety Check
    ├── Agent Execution   ← LLM Tool Calling 決定呼叫工具與參數
    ├── Evaluation
    └── Retry / Fallback
             ↓
        (get_weather / search_attractions 直呼，資料直給 LLM 生成回答)
```

詳細架構見 [docs/architecture.md](docs/architecture.md)，執行流程見 [docs/execution-flow.md](docs/execution-flow.md)。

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

使用真實 API 與台北市景點資料進行整合測試。

測試日期：2026-12-15

| Metric | Result |
|--------|--------|
| Test Cases | 20 |
| Passed | 20 |
| Failed | 0 |
| Pass Rate | 100% |
| Hard Fail | 0 |

測試涵蓋天氣、景點搜尋、安全防護、多語言、多輪對話及錯誤恢復。

```bash
python -m pytest tests/test_real_api_integration.py -v
```

詳細評估機制見 [docs/evaluation.md](docs/evaluation.md)，測試結果與策略見 [docs/testing.md](docs/testing.md)。

## 5. Data Sources & Limitations

- 景點資料：交通部觀光署開放資料，共 **377 筆**，涵蓋台北市 12 個行政區。每筆皆有完整 `description`（景點介紹），由工具直接回傳給 LLM 生成回答。
- 天氣資料：Open-Meteo。
- 服務範圍僅限 **台北市**。
- 不支援飯店預訂、餐廳訂位、路線規劃及多日行程。
- 執行狀態包含 `passed`（正常回答）、`blocked`（誠實拒答超出範圍查詢，非失敗）、`no_data`（查無資料且誠實告知）、`failed`（真正失敗）。

觀光資料來源：https://data.gov.tw/dataset/7777

詳細資料檢索與證據建構見 [docs/data-retrieval.md](docs/data-retrieval.md)。

## 6. Quick Start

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

## 7. Documentation

| 文件 | 內容 | 重要性 |
|------|------|--------|
| docs/architecture.md | 系統整體架構與技術選型 | 必要 |
| docs/execution-flow.md | LangGraph 流程、節點職責、狀態轉換 | 必要 |
| docs/evaluation.md | Evaluator、PASS/UNKNOWN/FAIL、評估標準 | 必要 |
| docs/safety.md | Prompt Injection、PII、輸入輸出安全檢查 | 建議 |
| docs/data-retrieval.md | SQLite、FTS5、Evidence Builder、Claim Validator | 必要 |
| docs/testing.md | 測試案例、測試方法、測試結果 | 建議 |

## License

目前未提供 LICENSE 檔案，未宣稱採用特定開源授權。
