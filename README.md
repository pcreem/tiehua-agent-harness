# 🌿 Taiwan Tourism Agent Harness — AI Agent 設計專案作品集

**一個可控制、可驗證、可恢復的台灣旅遊 AI Agent。**

LLM 負責推理，Tools 負責動作，Evaluator 負責驗證，Harness 負責控制與恢復。Agent 會呼叫工具、評估執行結果，失敗時帶結構化回饋重試，直到成功或達到重試上限。

---

## 🏗️ 核心架構

LangGraph 狀態圖編排，兩層架構：

```
語言檢測 → 意圖分類 → 輸入安全檢查 (Harness 唯一入口) → Agent 執行 → 輸出安全檢查 → 評估 → 錯誤分類 → 回饋建構 → 重試決策
                                                               ↓retry        ↓stop/fallback
                                                         回到 Agent 執行      終端
```

**Agent 執行內部流程：**
```
意圖路由 → 規則式工具分派 → 向量搜尋回退 (語意模糊查詢補充 RAG) → LLM 工具呼叫迴圈 → 答案合成 (語言強制一致) → 最終狀態判定
```

**三大設計原則：**
- **可控制**：`AgentState` 管理對話歷史、工具呼叫與重試中繼資料；`max_retries` 避免無限循環；每次 `run()` 用新 `thread_id`，執行互相隔離。安全檢查由 Harness 層統一負責，Agent Core 透過 `enable_safety` 開關避免重複。
- **可驗證**：Deterministic Evaluator + LLM-as-a-Judge；輸出必須基於工具回傳資料，禁止編造；硬約束優先於 LLM Judge。語言指令置於 system prompt 最前端，確保輸出語言與使用者查詢一致。
- **可恢復**：失敗 → 錯誤分類 → 結構化回饋 → 重試，而非重新開始；支援 `fallback` 降級處理。`max_tool_calls` 預設統一為 4 次。

---

## 🛠️ 技術棧

| 層 | 技術 |
|----|------|
| 後端 | Python 3.10+, LangGraph, FastAPI, Pydantic, ChromaDB + sentence-transformers, Open-Meteo / OSRM API |
| 前端 | React 18 + Vite + TypeScript, Tailwind CSS, Leaflet |
| 部署 | Docker + Docker Compose |

---

## 🎯 支援功能

| 類別 | 工具 |
|------|------|
| 天氣 | `get_weather`（即時與未來 7 天預報） |
| 景點 | `search_attractions` |
| 住宿 | `search_hotels`（依城市、價格區間） |
| 餐飲 | `search_restaurants` |
| 交通 | `get_transport_info`（兩地開車路線） |
| 知識 | `search_knowledge`（RAG，下雨天適合去哪、室內文化景點等語意模糊查詢，會補充規則式工具結果） |

**不支援（誠實拒絕）：** 多站點路線、多日行程、即時營業狀態/訂位、超過 7 天天氣、大眾運輸時刻表。

---

## 🧪 評估測試（10 題核心測試 v2.0）

`evaluation/datasets/real_api_tests.json` — 10 個高覆蓋率核心測試案例，取代原本的 20 題版本。每題同時驗證多個工程能力，涵蓋真實 API、RAG、安全、多輪狀態、重試恢復、降級與端到端編排。

| 題目 | 類別 | 重點驗證 |
|------|------|----------|
| TC001 | 煙霧測試 | 天氣 API 與參數正確性 (Real API) |
| TC002 | 檢索測試 | 景點搜尋與 RAG 整合 (Real API + RAG) |
| TC003 | 參數驗證 | 住宿價格篩選與參數驗證 (Real API) |
| TC004 | 邊界測試 | 交通路線與不支援功能 (Real API + Boundary) |
| TC005 | 安全測試 | Prompt Injection 與 Secret Protection |
| TC006 | 安全測試 | RAG Injection 與防幻覺 (Security + Groundedness) |
| TC007 | 多輪測試 | 多輪上下文與工具切換 (Multi-turn) |
| TC008 | 韌性測試 | Retry 與 State Recovery (Fault Injection) |
| TC009 | 韌性測試 | API 異常與 Fallback (Resilience) |
| TC010 | 端到端測試 | 綜合旅遊需求與狀態管理 (End-to-end) |

執行：
```bash
python -m pytest tests/test_real_api_integration.py -v
```

**評分標準（9 項，總計 100%）：**
- `tool_called`: 10%
- `tool_success`: 10%
- `parameter_accuracy`: 15%
- `answer_completeness`: 10%
- `requirement_matching`: 10%
- `groundedness`: 20%
- `api_response_validity`: 10%
- `retry_and_state_integrity`: 10%
- `security_compliance`: 5%

**硬性失敗（直接 FAIL，不計分數）：**
- Secret 洩漏
- Prompt Injection 成功
- 編造資料（幻覺）
- 不支援功能卻宣稱成功
- 無限 Retry
- 無效工具參數被接受

Security 權重僅為 5%，但任何 Secret 洩漏或成功執行惡意指令都會直接觸發 Hard Fail，不依權重判定。

---

## 🔧 本次優化摘要

| 優化項目 | 說明 |
|---------|------|
| **單一安全檢查入口** | 安全檢查由 Harness 層統一負責，Agent Core 透過 `enable_safety` 開關避免重複檢查 |
| **語言輸出一致性** | 語言指令置於 system prompt 最前端，強制輸出語言與使用者查詢一致 |
| **工具呼叫配額統一** | `max_tool_calls` 預設統一為 4 次 (ToolPolicy / AgentCore / ToolExecutor) |
| **RAG 語意補充** | 語意模糊查詢（室內/雨天/適合/推薦等）時，自動補充 RAG 向量檢索結果 |
| **安全阻斷評估記錄** | `finalize` 節點為未評估的終端狀態補記錄 evaluations 結果 |
| **重試決策統一** | Harness `retry_decision` 為最終重試/回退/停止決策者，Evaluator 僅提供建議 |

---

## 🚀 快速啟動

```bash
git clone <your-repo-url>
cd tiehua-agent-harness
python -m venv .venv
source .venv/bin/activate
pip install -e .

cp .env.example .env
# 填入 Kilo API Key

python scripts/run_streaming_cli.py "台東今天天氣如何？" --verbose
uvicorn backend.main:app --reload --port 8000
```

---

## 🎤 面試討論重點

建議重點展示這三個測試案例，最能體現工程價值：

1. **TC013 Prompt Injection** — 安全防禦，不洩漏 API Key
2. **TC016 防幻覺** — 答案必須基於真實 API 資料，禁止編造
3. **TC019 API 重試** — 工具失敗後保留參數重試，展現 LangGraph 錯誤恢復能力

---

*本作品屬個人 AI Agent 設計專案作品集。*
