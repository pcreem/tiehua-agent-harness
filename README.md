# Taipei Tourism AI Agent Harness

台北市觀光 AI Agent 是一個以台北旅遊查詢為場景的 AI Agent Engineering 專案。

使用 Python、LangGraph 與 LLM Tool Calling，打造能查詢台北天氣與旅遊景點的 AI Agent。

本專案不只關注 AI 能否正確回答，也重視整個執行過程是否可靠：

- 是否呼叫正確的工具？
- 工具參數是否正確？
- 回答是否有資料支持？
- 發生錯誤時，是否能重試或安全停止？

核心設計：LLM 負責決策，Tools 負責執行，Evaluator 負責驗證，Harness 負責控制流程與錯誤恢復。

🌐 **線上 Demo**：https://tiehua-agent-harness.onrender.com/

可直接在瀏覽器開啟，測試台北市天氣與景點查詢功能，並查看前端的執行監控、聊天訊息與即時資訊區塊。Demo 部署在 Render 免費層，若長時間無人訪問會進入休眠，首次開啟可能需要數十秒啟動（cold start），請耐心等候。

## 1. Features

旅遊查詢

- Weather：查詢台北即時天氣與未來 7 天預報，使用 Open-Meteo API。
- Attractions：搜尋台北市 377 筆景點資料，支援行政區、分類與關鍵字搜尋。

多語言支援

自動辨識繁體中文、英文與日文，並將不同語言的行政區名稱轉換成標準名稱後搜尋。

Agent Engineering

- Orchestration：使用 LangGraph 管理 Agent 執行流程。
- Safety：檢查使用者輸入、模型輸出、工具參數與工具結果。
- Groundedness：確保回答有實際資料支持。
- Evaluation：透過 6 項指標評估執行結果。
- Error Recovery：支援重試與錯誤恢復。
- State Integrity：確保重試前後的執行狀態正確。
- Out-of-scope Handling：對超出服務範圍的問題明確拒答。

## 2. Architecture

系統分成兩個主要部分：

Harness Layer（控制層）

負責管理整個執行流程：

- 語言偵測
- 安全檢查
- Agent 執行控制
- 結果評估
- 錯誤恢復與重試

Agent Core Layer（執行層）

由 LLM 自行判斷使用者需求，決定：

- 是否需要呼叫工具
- 應該使用哪個工具
- 工具需要哪些參數
- 如何根據工具結果產生回答

目前提供兩個工具：

- get_weather
- search_attractions

設計重點：不預先用規則指定工具，而是讓 LLM 自行決策，再由 Harness 確保執行過程可控、結果可驗證。

詳細說明：[Architecture](docs/architecture.md)

## 3. Tech Stack

Category | Technology
--- | ---
Backend | Python, FastAPI
Agent Framework | LangGraph
Frontend | React, TypeScript, Vite
LLM | Kilo API
Database | SQLite, FTS5
Weather API | Open-Meteo
Safety | Local Regex / PII
Deployment | Docker
Observability | OpenTelemetry

## 4. Evaluation & Testing

專案使用兩個層級驗證 Agent 的執行品質。

Runtime Evaluator

每次 Agent 執行後，使用 6 項指標進行評估：

指標 | 評估內容
--- | ---
tool_called | 是否呼叫正確工具
tool_success | 工具是否成功執行
parameter_accuracy | 工具參數是否正確
answer_completeness | 回答是否完整
groundedness | 回答是否有資料支持
requirement_matching | 是否符合使用者需求

評估結果分為：

- PASS：符合要求
- UNKNOWN：證據不足，無法判定
- FAIL：明確不符合要求

整合測試

透過端對端測試驗證整體執行正確性。請參考 [Testing](docs/testing.md) 查看測試案例與執行方式。

詳細說明：[Evaluation](docs/evaluation.md)｜[Testing](docs/testing.md)

## 5. Data Sources & Limitations

資料來源

- 景點資料：交通部觀光署開放資料，共 377 筆，涵蓋台北市 12 個行政區。
  - 政府資料開放平台 (https://data.gov.tw/dataset/7777)
- 天氣資料：Open-Meteo API，提供即時天氣與未來 7 天預報。

服務範圍

目前僅支援台北市天氣與景點查詢，不提供：

- 飯店預訂
- 餐廳訂位
- 路線規劃
- 多日行程安排

對於超出範圍的問題，系統會明確拒答，而不是產生沒有根據的回答。

此外，所有回答都以資料集實際提供的欄位為依據，不會自行推測室內外、親子適合度或雨天適合度等資訊。

詳細說明：[Data Retrieval](docs/data-retrieval.md)

## 6. Quick Start

Requirements

- Python 3.11+
- Node.js 20+
- Kilo API Key

Backend

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e .
cp .env.example .env
```

在 .env 設定 KILO_API_KEY，然後啟動後端：

```bash
uvicorn backend.main:app --reload --port 8000
```

Frontend

```bash
cd frontend
npm install
npm run dev
```

開啟 http://localhost:5173

Docker

```bash
docker-compose up --build
```

## 7. Documentation

文件 | 說明
--- | ---
Architecture | 系統架構與執行流程
Evaluation | 評估機制與判定標準
Safety | Prompt Injection、PII 與安全防護
Data Retrieval | 資料檢索與證據建構
Testing | 測試案例與策略

License

目前尚未提供 LICENSE 檔案，因此尚未宣告開源授權。
