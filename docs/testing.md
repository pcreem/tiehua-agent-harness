# 測試策略

本文件說明台北市觀光 AI Agent Harness 的測試案例與執行方式。

詳細的評估準則與權重請見：[Evaluation](evaluation.md)。

## 測試環境

- 後端：Python 3.11+、FastAPI、LangGraph、Kilo API
- 天氣資料：Open-Meteo 真實 API
- 景點資料：交通部觀光署開放資料，377 筆（台北市）

執行整合測試需要 Kilo API Key 與網路存取：

```bash
python -m pytest backend/tests/integration/test_real_api_integration.py -v
```

離線單元測試（無需 API Key）：

```bash
python -m pytest backend/tests/ -q
```

## 測試案例分類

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

## 測試執行方式

### 整合測試

`backend/tests/integration/test_real_api_integration.py` 針對每個測試案例：

1. 透過 `HarnessGraphRunner.run()` 執行查詢（多輪對話複用 thread_id）。
2. 針對故障注入測試（TC019, TC020, TC023）使用子程序隔離，避免背景執行緒污染。
3. 對 10 項準則分別評分，加權計算總分（詳見 [Evaluation](evaluation.md)）。
4. 檢查 Hard Fail 條件。
5. 驗證重試次數不超過 `max_retries`、無無限重試、跨輪對話狀態正確保留。

### 單元測試（離線可跑）

`backend/tests/` 包含 API 單元測試與景點測試：

```bash
python -m pytest backend/tests/ -q
```

### 故障注入

- TC019：模擬工具連續 Timeout（fail_count=99），驗證有限次重試與無無限迴圈。
- TC020：模擬景點 API 空結果，驗證誠實說明無資料，不編造景點。
- TC023：模擬單次 Timeout 後恢復，驗證重試成功與 `harness.retry` 追蹤事件。

## 執行狀態 vs 評估結果

| 概念 | 說明 |
|------|------|
| Execution Status | Agent 執行狀態（`passed` / `blocked` / `no_data` / `failed`）。`blocked` 表示誠實拒超出服務範圍的查詢，屬正確行為，非失敗。 |
| Evaluation Result | Evaluator 評估結果（`PASS` / `FAIL`），詳見 [Evaluation](evaluation.md)。 |

## 已知限制

- 測試需 Kilo API Key 與網路存取，離線環境無法執行整合測試。
- 服務範圍僅限台北市，非台北市查詢會被誠實拒絕（為設計行為，非錯誤）。
- 景點資料共 377 筆，資料集不提供室內/戶外、親子適合度、雨天適合度等屬性，相關查詢不會以這些屬性過濾，避免回傳 0 筆。

## 對應程式碼

| 功能 | 檔案 |
|------|------|
| 整合測試 | `backend/tests/integration/test_real_api_integration.py` |
| 測試資料集 | `evaluation/datasets/real_api_tests.json` |
| 資料集 schema | `evaluation/dataset_schema.json` |
| API 單元測試 | `backend/tests/api/`、`backend/tests/unit/` |
| 決定性評估 | `src/evaluation/deterministic.py` |
