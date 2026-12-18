# 系統架構與執行流程

台北市觀光 AI Agent Harness 採用雙層架構：LLM 負責推理，Tools 負責執行，Evaluator 負責驗證，Harness 負責控制與錯誤恢復。

## 兩層架構

| 層級 | 負責模組 | 主要職責 |
|------|---------|---------|
| Harness Layer（控制層） | `src/harness/graph.py` | 語言偵測、安全檢查、Agent 執行控制、評估、重試與錯誤恢復決策 |
| Agent Core Layer（執行層） | `src/agent_core/agent_core.py` | LLM Tool Calling 主導：決定呼叫 `get_weather` 或 `search_attractions`，並根據工具結果產生回答 |

## 執行流程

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

## 各階段說明

| 階段 | 說明 |
|------|------|
| Language Detection | 自動偵測使用者語言（繁體中文 / 英文 / 日文）。 |
| Safety Check (輸入) | 檢查 Prompt Injection、PII、內容過濾、偏差；BLOCK 則不執行 Agent。 |
| Agent Core | LLM 決定呼叫 `get_weather` 或 `search_attractions` 與參數。 |
| Tool Results | 工具回傳資料，包含完整景點介紹或天氣預報。 |
| LLM Response | 根據工具結果產生回答，使用偵測到的語言。 |
| Safety Check (輸出) | 檢查輸出是否安全；BLOCK 則壓抑內容並替換為安全拒答。 |
| Evaluator | 決定性評估，結果為 PASS / UNKNOWN / FAIL。 |
| Retry / Fallback | 失敗時有限次重試，達到上限則 Fallback。 |
| Finalize | 終端節點，狀態不被下游覆寫。 |

## 執行狀態

| 狀態 | 意義 | 是否重試 |
|------|------|---------|
| success | 找到資料並產生有根據的回答 | — |
| partial_success | 找到相關資料，但部分條件無法確認 | — |
| no_data | 搜尋完成，無符合條件資料 | ❌ 不重試 |
| tool_error | 工具或資料庫錯誤 | ✅ 有限次重試 |
| blocked | 安全規則攔截，或誠實拒超出服務範圍查詢 | ❌ 終端（正確行為） |
| failed | 執行失敗 | — |
| out_of_scope | 使用者需求超出服務範圍 | ❌ 終端（正確行為） |

安全攔截（`blocked`）絕不進入重試迴圈；`no_data` 為終端狀態，避免無限重試。

設計重點：LLM 自行決定工具與參數，不使用規則式流程預先派工；Harness 負責確保執行過程可控、結果可驗證。

## 支援工具（僅限台北市）

| 工具 | 說明 |
|------|------|
| `get_weather` | 即時天氣與未來 7 天預報（Open-Meteo） |
| `search_attractions` | 景點搜尋，依行政區、分類、關鍵字（FTS5）過濾（交通部觀光署資料，377 筆） |

## 對應程式碼

| 功能 | 檔案 |
|------|------|
| Harness 流程圖 | `src/harness/graph.py` |
| Agent 狀態 | `src/state.py` |
| Agent Core | `src/agent_core/agent_core.py` |
| 安全管線 | `src/safety/pipeline.py` |
| 評估器 | `src/evaluation/deterministic.py` |
| 資料檢索 | `src/data/retrieval.py` |
| 後端 API | `backend/` (FastAPI) |
| 前端 | `frontend/` (React + Vite + TypeScript) |

詳細說明：[Evaluation](evaluation.md)、[Safety](safety.md)、[Data Retrieval](data-retrieval.md)、[Testing](testing.md)。
