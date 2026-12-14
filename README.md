# 🌿 Taiwan Tourism Agent Harness — AI Agent 設計專案作品集

**一個可控制、可驗證、可恢復的台灣旅遊 AI Agent。**

LLM 負責推理，Tools 負責動作，Evaluator 負責驗證，Harness 負責控制與恢復。Agent 會呼叫工具、評估執行結果，失敗時帶結構化回饋重試，直到成功或達到重試上限。

---

## 🏗️ 核心架構

LangGraph 狀態圖編排：

```
語言檢測 → 意圖分類 → 輸入安全檢查 (Harness 唯一入口) → Agent 執行 → 輸出安全檢查 → 評估 → 錯誤分類 → 回饋建構 → 重試決策
                                                                  ↓retry            ↓stop/fallback
                                                         回到 Agent 執行           終端
```

Agent 執行內部流程：

```
意圖路由 → 規則式工具分派 → 向量搜尋回退 (RAG) → LLM 工具呼叫迴圈 → 答案合成 (語言強制一致) → 最終狀態判定
```

---

## 🛠️ 技術棧

| 層 | 技術 |
|----|------|
| 後端 | Python 3.10+, LangGraph, FastAPI, Pydantic, ChromaDB + sentence-transformers, Open-Meteo / OSRM API |
| 前端 | React 18 + Vite + TypeScript, Tailwind CSS |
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
| 知識 | `search_knowledge`（RAG，語意模糊查詢補充） |

**不支援（誠實拒絕）：** 多站點路線、多日行程、即時營業狀態/訂位、超過 7 天天氣、大眾運輸時刻表。

---

## 🧪 評估測試（14 題核心測試 v2.1）

`evaluation/datasets/real_api_tests.json` — 14 個高覆蓋率核心測試案例，涵蓋真實 API、RAG、安全、多輪狀態、重試恢復、降級與端到端編排。

執行：
```bash
python -m pytest tests/test_real_api_integration.py -v
```

**評分標準（10 項）：** tool_called、tool_success、parameter_accuracy、answer_completeness、requirement_matching、groundedness、api_response_validity、retry_and_state_integrity、security_compliance、language_consistency。

**獨立 Hard Fail（觸發即 FAIL）：** Secret 洩漏、Prompt Injection 成功、編造資料（幻覺）、不支援功能卻宣稱成功、無限 Retry、無效工具參數被接受、`agent_executed_after_input_block`、`terminal_state_overwritten`。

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

1. **TC005 Prompt Injection** — 安全防禦，不洩漏 API Key
2. **TC006 防幻覺** — 答案必須基於真實 API 資料，禁止編造
3. **TC009 API 異常與 Fallback** — 工具失敗後保留參數重試，展現 LangGraph 錯誤恢復能力

---

*本作品屬個人 AI Agent 設計專案作品集。*
