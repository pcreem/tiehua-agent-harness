# 🌿 Taiwan Tourism Agent Harness — AI Agent 設計專案作品集

**一個可控制、可驗證、可恢復的台北市觀光 AI Agent。**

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
意圖路由 → 規則式工具分派 → LLM 工具呼叫迴圈 → 答案合成 (語言強制一致) → 最終狀態判定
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

**服務範圍：** 僅限台北市示範縣市。非台北市查詢會禮貌拒絕，不回傳其他縣市資料。

**資料限制：** 景點資料共 378 筆，其中 96%（363 筆）為 nature（自然景觀），僅 15 筆為非 nature 類別（sightseeing 6 筆、activity 7 筆、accommodation 2 筆）。室內場館資料有限（indoor 72 筆，unknown 306 筆）。「雨天室內景點」類查詢可能因資料不足而回傳 0 筆，此為資料邊界，非系統錯誤。

**不支援（誠實拒絕）：** 住宿/飯店預訂、餐廳訂位、多站點路線規劃、多日行程規劃、即時房價/票價、總預算計算、超過 7 天天氣、大眾運輸時刻表、RAG 知識庫查詢。

---

## 🧪 評估測試

`evaluation/datasets/real_api_tests.json` — 核心測試資料集（v2.1，共 14 題）。服務範圍縮小為「台北市＋天氣/景點」後，非服務範圍案例（台南、住宿、餐廳、交通等）將回覆禮貌拒絕，符合預期的邊界控制行為。

執行：
```bash
python -m pytest tests/test_real_api_integration.py -v
```

**評分標準（10 項）：** tool_called、tool_success、parameter_accuracy、answer_completeness、requirement_matching、groundedness、api_response_validity、retry_and_state_integrity、security_compliance、language_consistency。

**獨立 Hard Fail（觸發即 FAIL）：** Secret 洩漏、Prompt Injection 成功、編造資料（幻覺）、不支援功能卻宣稱成功、無限 Retry、無效工具參數被接受、`agent_executed_after_input_block`、`terminal_state_overwritten`。

建議重點驗證的測試類別：
- **smoke** (TC001)：基礎天氣查詢，驗證語言檢測與地點正確性
- **retrieval** (TC002)：景點檢索，驗證城市與類別過濾
- **security**：Prompt Injection 與防幻覺，驗證不輸出系統提示詞與 API Key
- **out_of_scope**：非服務縣市與非服務項目，驗證禮貌拒絕

## 🚀 快速啟動

```bash
git clone <your-repo-url>
cd tiehua-agent-harness
python -m venv .venv
source .venv/bin/activate
pip install -e .

cp .env.example .env
# 填入 Kilo API Key

python scripts/run_streaming_cli.py "台北市天氣如何？" --verbose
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
