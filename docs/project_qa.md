# 專案 Q&A 模擬（台北市觀光 AI Agent / Harness Engineering）

> 基於 `tiehua-agent-harness` 實際程式碼撰寫，所有答案對應具體檔案與行號。

---

## 1. 專案概覽與核心差異

**Q: 這專案與一般 Chatbot 最大不同在哪？**
A: 一般 Chatbot 單次呼叫 LLM 產生答案。本專案的核心是 **Harness**：`src/harness/graph.py` 定義 LangGraph 狀態機，流程為：

```
language_detection → intent_classification → safety_input_check → agent_execution → safety_output_check → evaluation → error_classification → feedback_builder → retry_decision → (retry/fallback/human_review) → finalize
```

關鍵差異：
- **AgentState**（`src/state.py`）保存完整執行狀態：`messages`、`tool_calls`、`tool_results`、`feedback`、`attempt`、`max_retries`、`status`、`safety_violations`、`metadata`。
- **Evaluation**（`src/evaluation/deterministic.py`）產生 6 個結構化準則（tool_called / tool_success / parameter_accuracy / answer_completeness / groundedness / requirement_matching），而非單純 Pass/Fail。
- **Retry** 是 `Previous State → Evaluation → Feedback → Updated State → Retry`，非重新開始。
- **Safety** 放在 execution flow 內（`src/safety/pipeline.py`），輸入/輸出四個切點皆檢查。

**Q: Harness Engineering 的核心哲學？**
A: `README.md` 明確定義：
> **LLM 負責 intelligence，Harness 負責 control。**
> 從 Prompt Engineering → Agent Engineering → Harness Engineering。

---

## 2. Harness Graph 與狀態機細節

**Q: Graph 的節點與條件邊如何串接？**
A: `src/harness/graph.py:88-156` `create_harness_graph()`：
- `TERMINAL_STATUSES = {"passed","failed","fallback","blocked","out_of_scope","review_rejected"}` 一旦設定**永不覆寫**（`_is_terminal()`）。
- `SAFETY_BLOCK_STATUSES = {"blocked"}`：**安全攔截不進入重試**。
- `safety_input_check` 條件邊：`allow → agent_execution`、`block/error → finalize`（fail-closed，Agent 完全不執行）。
- `safety_output_check` 條件邊：`allow → evaluation`、`block/error → finalize`（unsafe output 被替換為安全拒答，不被接受）。
- `retry_decision` 條件邊：`retry → agent_execution`（含 `agent_state.increment_attempt()`）、`stop → human_review/finalize`、`fallback → fallback`。
- `max_retries` 語意：**初始嘗試後**的重試次數（`max_retries=2` → 至多 3 次 Agent 執行），Harness 獨立強制執行上限。

**Q: AgentState 有哪些關鍵欄位？**
A: `src/state.py` `AgentState`：

| 欄位 | 用途 |
|------|------|
| `query` / `messages` | 原始查詢與對話歷史 |
| `tool_calls` / `tool_results` | 工具呼叫與結果完整記錄 |
| `feedback` | 結構化回饋（供 retry 使用） |
| `attempt` / `max_retries` | 重試計數 |
| `status` | `running/passed/failed/fallback/blocked/out_of_scope/review_rejected` |
| `metadata` | `original_query`、`sanitized_input`、`suppressed_output`、`prompt_version`（hash）、`fallback_reason`、`out_of_scope_refusal` |
| `safety_violations` | 所有安全違規累積 |
| `language` / `user_intent` / `intent_confidence` | 多語系與意圖 |

---

## 3. Safety Pipeline 實作細節

**Q: Safety Pipeline 四大入口與檢查順序？**
A: `src/safety/pipeline.py:195-350`：

| 入口 | 檢查順序 | 關鍵行為 |
|------|----------|----------|
| `check_input(text)` | prompt_injection → pii → content_filter → bias | `pii_redact=True` 時產生 `sanitized_input` 寫入 `AgentState.metadata` |
| `check_output(text)` | content_filter → pii → prompt_injection → bias | 輸出被 block 時，將 assistant message 替換為安全拒答 |
| `check_tool_args(tool_name, args)` | tool_guard | 違規時工具完全不執行 |
| `check_tool_result(tool_name, result)` | prompt_injection → content_filter → pii | 工具輸出視為 untrusted，序列化 JSON 後檢查 |

**Q: 四種 PipelineMode 決策邏輯？**
A: `src/safety/pipeline.py:108-160` `_decide_action()`：

| Mode | 規則 |
|------|------|
| `STRICT` | 任何 BLOCK 級違規 → BLOCK；其餘 → WARN |
| `PERMISSIVE` | 任何問題 → WARN |
| `CUSTOM` | 呼叫 `custom_decision_fn(result)`，無效/例外 → WARN |
| 共通 | **Timeout 或 detector 例外 → fail-closed，永不 ALLOW** |

---

## 4. AgentCore 與 Tool Execution

**Q: AgentCore 如何執行？**
A: `src/agent_core/agent_core.py:547-696` `run_with_state()`：

1. **安全檢查**（`enable_safety=True` 時執行，純 Regex/PII，無 HuggingFace 模型）。
2. **意圖路由**（`IntentRouter.route()` 僅偵測服務範圍邊界，不預先派工）。
   - `out_of_service_city` → 設 `status="out_of_scope"`，誠實拒答，不呼叫工具。
   - `service_intent_out_of_scope`（旅館/餐飲/交通/多日行程）→ 設 `status="out_of_scope"`，誠實拒答，不呼叫工具。
3. **LLM Tool Calling 主導迴圈**（最多 3 輪）：
   - 準備訊息（含多輪對話歷史 `state.messages`）→ 取得工具 schema（`get_weather` / `search_attractions`）→ 呼叫 LLM。
   - LLM 回傳 `tool_calls` → 執行每個工具 → 將結果（含 `description`）回訊息給 LLM 繼續。
   - LLM 無 `tool_calls` → 最終內容即為答案，break。
4. **回退答案** (`_build_fallback_answer`)：LLM 完全失敗時，以工具結果摘要生成簡單回答。
5. **最終狀態判定**：`safety_blocked` / `out_of_scope_refusal` → `blocked` / `out_of_scope`；工具執行成功 → `success`；否則 → `failed`。

**Q: 支援哪些工具？**
A: 僅 2 個，限台北市服務範圍：

| 工具 | 說明 |
|------|------|
| `get_weather` | 台北市即時天氣與未來 7 天預報（Open-Meteo） |
| `search_attractions` | 台北市景點搜尋，依 `district` / `districts` / `category` / `exclude_category` / `query` (FTS5) 過濾，完整回傳 `description` |

**Q: 為什麼沒有旅館、餐飲、交通工具？**
A: 服務範圍明確限定為「台北市天氣與景點」。非服務項目由 `IntentRouter` 偵測並誠實拒答，不呼叫無關工具。

**Q: 多語系如何處理？**
A:
- `LanguageDetector` 偵測 `zh-TW/en/ja`。
- System Prompt 語言指令置於最前端，強制依 `state.language` 輸出對應語言。
- Tool 參數注入 `language`。

---

## 5. Evaluation & Retry 閉環

**Q: Deterministic Evaluator 六項檢查？**
A: `src/evaluation/deterministic.py`：

| 準則 | 權重 | 說明 |
|------|------|------|
| `tool_called` | 0.20 | 查詢天氣或景點時，是否有呼叫對應工具 |
| `tool_success` | 0.15 | 呼叫的工具是否回傳 `success=true` |
| `parameter_accuracy` | 0.15 | `city` / `district` 是否與提問一致 |
| `answer_completeness` | 0.20 | 非空、非敷衍短句；拒答或查無結果時只驗這項 |
| `groundedness` | 0.20 | 回答提及的景點名稱與行政區是否都來自工具回傳結果（不編造） |
| `requirement_matching` | 0.10 | 回答是否回應使用者意圖與數量要求 |

已移除的 dummy 指標（永遠 PASS，無實際驗證邏輯）：`description_grounding`、`attribute_grounding`、`unsupported_claims`、`district_grounding`、`recommendation_grounding`、`entity_grounding`、`rain_suitability`。

**Q: Out-of-scope Refusal（服務範圍拒答）怎麼評估？**
A: 非台北市、旅館、餐飲、交通路線、多日行程等超出服務範圍的查詢，若代理人誠實拒答且未呼叫無關工具，直接判定為 `PASS`（`status="out_of_scope"`，計入 `success_rate` 分子）。

**Q: Retry Policy 決策邏輯？**
A: `src/harness/graph.py` `retry_decision` 節點：
- `PASS` → 不重試。
- `FAIL` → 僅當至少一個失敗準則為可重試類型（`tool_error` / `wrong_tool` / `missing_evidence` / `incomplete_answer`）且未達 `max_retries` 時建議重試；`out_of_scope` / `invalid_request` 不重試。
- `UNKNOWN` / `INSUFFICIENT_EVIDENCE` → 不重試。
- `max_retries` 達到 → 強制 `FALLBACK`。

**Q: LLM-as-a-Judge 如何與 Deterministic 結合？**
A: `src/harness/graph.py` `_create_evaluation_node()`：
- Deterministic FAIL → 最終 FAIL（hard constraints win）。
- Deterministic PASS + Judge PASS → PASS。
- Deterministic PASS + Judge FAIL/ERROR → REVIEW（質性分歧，不靜默通過/失敗）。

---

## 6. 資料層

**Q: 景點資料有多少筆？涵蓋哪些區？**
A: `data/processed/attractions.json` 共 **377 筆**，涵蓋台北市 12 個行政區。每筆皆有完整 `description`（景點介紹），由工具直接回傳給 LLM 生成回答。

**Q: 資料集有哪些欄位？**
A: `name`、`district`、`category`、`categories`、`tags`、`description`、`address`、`latitude`/`longitude`、`images`、`phones`、`source`、`last_updated` 等。
資料集**不提供** `indoor_outdoor`、`family_suitability`、`rainy_day_suitable` 等屬性，相關查詢不會以這些屬性過濾，避免回傳 0 筆。

**Q: 檢索如何實作？**
A: `src/data/retrieval.py` `MultiStageRetriever`，SQLite FTS5 全文檢索過 `name`/`description`/`tags`/`categories`，支援行政區硬約束與分類排除（`exclude_category`）。

---

## 7. 錯誤分類與分類器

**Q: ErrorClassifier 如何分類？**
A: `src/errors/classifier.py` `ErrorClassifier.classify(context)`：
- `ErrorType`：`MISSING_EVIDENCE`、`TOOL_FAILURE`、`VALIDATION_ERROR`、`SAFETY_VIOLATION`、`UNSUPPORTED_CLAIM`、`RETRY_EXHAUSTION`、`UNKNOWN`。
- 每類對應 `RetryStrategy`：`RETRIEVE_AGAIN`/`RETOOL`/`REPLAN`/`FALLBACK`/`STOP`。

---

## 8. 關鍵檔案對照表

| 功能 | 檔案 | 關鍵類別/函式 |
|------|------|--------------|
| Harness Graph | `src/harness/graph.py` | `create_harness_graph`, `HarnessGraphRunner` |
| Agent State | `src/state.py` | `AgentState`, `initialize_state` |
| Agent Core | `src/agent_core/agent_core.py` | `AgentCore`, `run_with_state`, `SYSTEM_PROMPT` |
| Safety Pipeline | `src/safety/pipeline.py` | `GuardrailsPipeline`, `check_input/output/tool_args/tool_result` |
| Tool Dispatcher | `src/agent_core/tool_dispatcher.py` | `ToolDispatcher`, `HANDLER_ORDER` (Weather + Attraction only) |
| Attractions Tool | `src/tools/attractions.py` | `AttractionsTool`, `search_attractions`, FTS5 |
| Weather Tool | `src/tools/weather.py` | `WeatherTool`, `get_weather` |
| Tools Registry | `src/tools/__init__.py` | `register_default_tools()` (只註冊 2 個工具) |
| Evaluator | `src/evaluation/deterministic.py` | `DeterministicEvaluator`, `evaluate()` (6 criteria) |
| Evaluation Types | `src/evaluation/types.py` | `EvaluationCriterion`, `EvaluatorStatus`, `CRITICAL_CRITERIA` |
| Retrieval | `src/data/retrieval.py` | `MultiStageRetriever`, FTS5 |
| Evidence Builder | `src/data/evidence_builder.py` | `build_attraction_evidence` |
| Groundedness Checker | `src/data/groundedness_checker.py` | `GroundednessChecker.check()` |

---

## 9. 測試與品質指標

**Q: 測試覆蓋什麼？**
A: `tests/`：
- Agent 執行流程、工具呼叫、狀態管理。
- 工具輸入輸出、錯誤處理、資料完整性。
- 6 項 deterministic 檢查各種情境。
- Prompt Injection 注入攻擊向量測試。

**Q: 目前測試通過率？**
A: `pytest backend/tests/`：14 passed，1 failed (`test_itinerary_crud` 為預先存在問題，與重構無關)。

---

## 10. 常見誤區釐清

| 誤區 | 正確認知 |
|------|----------|
| 「Retry 就是重跑一次」 | Retry 保留完整 State，注入 Feedback，`attempt+1`，再進 Agent。 |
| 「Safety 只靠 System Prompt」 | Safety 在 **execution flow** 內四個切點強制檢查，fail-closed。 |
| 「LLM Judge 可以推翻 Deterministic」 | **不可**。Deterministic FAIL = 最終 FAIL（hard constraints win）。 |
| 「Fallback 是成功路徑」 | Fallback 狀態為 `fallback`，**永不標記 passed**，原始失敗原因保存在 `metadata["fallback_reason"]`。 |
| 「非台北市查詢會失敗」 | 非台北市查詢會誠實拒答，`status="out_of_scope"`，評估記為 `PASS`，計入成功率。 |
| 「資料集有室內/戶外屬性」 | **無**。資料集不提供 `indoor_outdoor`/`family_suitability`/`rainy_day_suitable`，不會以這些屬性過濾。 |

---

## 11. 擴充指南

**Q: 新增一個 Tool 要改哪裡？**
1. `src/tools/` 新增 `xxx.py` 繼承 `BaseTool`，定義 `input_schema`/`output_schema`/`execute()`。
2. `src/tools/__init__.py` `ToolRegistry` 註冊。
3. `AgentCore._get_tool_schemas()` 自動包含（透過 Registry）。
4. System Prompt 工具說明會動態讀取。
5. Evaluator 若需檢查新工具 → `DeterministicEvaluator` 新增 criterion。

**Q: 新增一種語言（如 ko）？**
1. 更新 System Prompt 語言指令。
2. `LanguageDetector` 支援 ko 偵測。

---

*此文件基於 2026-12-16 重構後代碼庫狀態生成，所有檔案路徑、行號、類別名稱與實際代碼一致。*
