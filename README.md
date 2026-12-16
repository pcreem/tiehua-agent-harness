# Taipei Tourism AI Agent Harness

台北市觀光 AI Agent Harness —— 一個 **可控制、可驗證、可恢復** 的 AI Agent 工程專案。

使用 LangGraph 建立雙層 Agent 架構，將 Agent 執行與 Harness 控制分離，展示完整的 Agent Engineering 設計。

核心原則：**LLM 負責推理，Tools 負責執行，Evaluator 負責驗證，Harness 負責控制與恢復。**

## 1. Features

目前支援台北市兩項旅遊功能：

- **Weather**：即時天氣與未來 7 天預報（Open-Meteo）。
- **Attractions**：依行政區、分類與語意條件搜尋景點（交通部觀光署開放資料，377 筆）。

核心工程能力：

- **Agent Orchestration**：LangGraph 管理 Agent 執行流程。
- **Safety Guardrails**：輸入／輸出安全檢查與 Prompt Injection 防護。
- **Multi-stage Retrieval**：SQLite、語意對應與 FTS5 搜尋景點。
- **Evidence Builder**：建立欄位級證據，避免 LLM 編造資料。
- **Deterministic Evaluation**：以明確規則驗證執行結果（PASS / UNKNOWN / FAIL）。
- **Structured Error Recovery**：支援有限次重試、Fallback 與人工介入。
- **State Integrity**：確保終端狀態與重試流程正確。

## 2. Architecture

系統分為兩層：

**Harness Layer** —— 語言與意圖辨識、輸入／輸出安全檢查、Agent 執行控制、結果評估與錯誤分類、Retry / Fallback / Human Review。

**Agent Core Layer** —— 意圖路由與工具分派、多階段資料庫檢索、Evidence Builder、答案生成與執行狀態判定。

```text
User Query
    ↓
Harness
    ├── Safety Check
    ├── Agent Execution
    ├── Evaluation
    └── Retry / Fallback
             ↓
         Agent Core
             ├── Tool Dispatch
             ├── Database Retrieval
             ├── Evidence Builder
             └── Answer Synthesis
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
| Safety | ChromaDB, sentence-transformers |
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

- 景點資料：交通部觀光署開放資料，共 **377 筆**，涵蓋台北市 12 個行政區。
- 天氣資料：Open-Meteo。
- 服務範圍僅限 **台北市**。
- 不支援飯店預訂、餐廳訂位、路線規劃及多日行程。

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
