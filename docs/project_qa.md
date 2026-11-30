# 專案 Q&A 模擬（iPAS AI Agent 設計師 / Harness Engineering）

> 基於 `tiehua-agent-harness` 實際程式碼撰寫，所有答案對應具體檔案與行號。

---

## 1. 專案概覽與核心差異

**Q: 這專案與一般 Chatbot 最大不同在哪？**
A: 一般 Chatbot 單次呼叫 LLM 產生答案。本專案的核心是 **Harness**：`src/harness/graph.py` 定義 LangGraph 狀態機，流程為：
```
language_detection → intent_classification → safety_input_check → agent_execution → safety_output_check → evaluation → error_classification → feedback_builder → retry_decision → (retry/fallback/human_review) → finalize
```
關鍵差異：
- **AgentState**（`src/state.py`）保存完整執行狀態：`messages`、`tool_calls`、`tool_results`、`feedback`、`attempt`、`max_retries`、`status`、`safety_violations`、`metadata`（含 `sanitized_input`/`original_query`/`prompt_version`）。
- **Evaluation**（`src/evaluation/deterministic.py`）產生 `Structured Feedback`，而非單純 Pass/Fail。
- **Retry** 是 `Previous State → Evaluation → Feedback → Updated State → Retry`，非重新開始（`src/harness/retry.py`、`src/harness/feedback.py`）。
- **Safety** 放在 execution flow 內（`src/safety/pipeline.py`），輸入/輸出/工具參數/工具結果四個切點皆檢查。

**Q: Harness Engineering 的核心哲學？**
A: `README.md` 明確定義：
> **LLM 負責 intelligence，Harness 負責 control。**
> 從 Prompt Engineering → Agent Engineering → Harness Engineering。

---

## 2. Harness Graph 與狀態機細節

**Q: Graph 的節點與條件邊如何串接？**
A: `src/harness/graph.py:88-156` `create_harness_graph()`：
- `TERMINAL_STATUSES = {"passed","failed","fallback","blocked","review_rejected"}` 一旦設定**永不覆寫**（`_is_terminal()`）。
- `SAFETY_BLOCK_STATUSES = {"blocked"}`：**安全攔截不進入重試**。
- `safety_input_check` 條件邊：`allow → agent_execution`、`block/error → finalize`（fail-closed，Agent 完全不執行）。
- `safety_output_check` 條件邊：`allow → evaluation`、`block/error → finalize`（unsafe output 被替換為安全拒答，不被接受）。
- `retry_decision` 條件邊：`retry → agent_execution`（含 `agent_state.increment_attempt()`）、`stop → human_review/finalize`、`fallback → fallback`。
- `max_retries` 語意：**初始嘗試後**的重試次數（`max_retries=2` → 至多 3 次 Agent 執行），Harness 獨立強制執行上限（`_create_retry_decision_node`）。

**Q: 如何保證 Thread 隔離與 Human-in-the-loop？**
A: `HarnessGraphRunner`（`src/harness/graph.py:530-700`）：
- 預設每次 `run()` 產生新 `thread_id`（`uuid.uuid4()`），避免 Streamlit 重跑時 checkpoint 混淆。
- `reuse_thread=True` 才共用同一 thread。
- `interrupt()` 真正暫停等待人工審核，`resume(Command(resume=...))` 繼續。
- `get_state_history()` 回傳每步 `node`、`status`、`attempt`、`timestamp`。

**Q: AgentState 有哪些關鍵欄位？**
A: `src/state.py` `AgentState`：
| 欄位 | 用途 |
|------|------|
| `query` / `messages` | 原始查詢與對話歷史 |
| `tool_calls` / `tool_results` | 工具呼叫與結果完整記錄 |
| `feedback` | 結構化回饋（供 retry 使用） |
| `attempt` / `max_retries` | 重試計數 |
| `status` | `running/passed/failed/fallback/blocked/review_rejected` |
| `metadata` | `original_query`、`sanitized_input`、`suppressed_output`、`prompt_version`（hash）、`fallback_reason` |
| `safety_violations` | 所有安全違規累積 |
| `language` / `user_intent` / `intent_confidence` | 多語系與意圖 |
| `human_review_decision` / `review_status` | 人工審核狀態 |

---

## 3. Safety Pipeline 實作細節

**Q: Safety Pipeline 四大入口與檢查順序？**
A: `src/safety/pipeline.py:195-350`：
| 入口 | 檢查順序 | 關鍵行為 |
|------|----------|----------|
| `check_input(text)` | prompt_injection → pii → content_filter → bias | `pii_redact=True` 時產生 `sanitized_input` 寫入 `AgentState.metadata` 並覆寫 `state.query` |
| `check_output(text)` | content_filter → pii → prompt_injection → bias | 輸出被 block 時，將 assistant message 替換為安全拒答，原始內文存入 `metadata["suppressed_output"]` |
| `check_tool_args(tool_name, args)` | tool_guard | 違規時產生 `sanitized_tool_args`，BLOCK 時工具完全不執行 |
| `check_tool_result(tool_name, result)` | prompt_injection → content_filter → pii | 工具輸出視為 untrusted，序列化 JSON 後檢查 |

**Q: 四種 PipelineMode 決策邏輯？**
A: `src/safety/pipeline.py:108-160` `_decide_action()`：
| Mode | 規則 |
|------|------|
| `STRICT` | 任何 BLOCK 級違規 → BLOCK；其餘 → WARN |
| `PERMISSIVE` | 任何問題 → WARN（**不宣稱風險被消除**） |
| `CUSTOM` | 呼叫 `custom_decision_fn(result)`，無效/例外 → WARN |
| 共通 | **Timeout 或 detector 例外 → fail-closed，永不 ALLOW** |

**Q: PII Redaction 如何做到 fail-closed？**
A: `check_input()/check_output()` 內（`pipeline.py:220-270`）：
- 偵測到 PII 且 `pii_redact=True` → 呼叫 `pii_detector.redact(text)`。
- `redact()` 回傳 `None` 或拋例外 → 記錄 `redaction.failure`，**若 `fail_closed_on_detector_error=True` 直接加入 BLOCK 級 `PII_DETECTED` violation**。
- `sanitized_input/output` 明確存在於 `PipelineResult`，**呼叫端必須決定是否使用**（不自動替換）。

**Q: Prompt Injection 偵測怎麼實作？**
A: `src/safety/prompt_injection.py`：`PromptInjectionDetector` 使用規則匹配（關鍵字、模式、編碼嘗試）與啟發式評分，回傳 `SafetyCheckResult` 含 `violations`、`risk_score`、`signal_count`。

**Q: Bias Detection 怎麼計分？**
A: `src/safety/bias_detection.py`：`BiasDetector` 以信號權重加總，`bias_score ≥ 0.5`（預設）視為違規，`≥0.7` 為 high severity。支援 `educational_context` 降權。

---

## 4. AgentCore 與 Tool Execution

**Q: AgentCore 如何動態組裝 System Prompt？**
A: `src/agent_core/agent_core.py:120-180` `_build_system_prompt(state)`：
1. 讀取 `state.metadata["role"]`（預設 `local_guide`）、`state.metadata["output_format"]`（預設 `markdown_output`）。
2. `PromptManager.compose_system_prompt(state)` 載入四模組：**role + style(語言) + format + safety**（`src/harness/prompt_manager.py:50-80`）。
3. 附加動態工具說明 `_build_tool_instructions()`。
4. 若 `state.attempt > 0` 且有 `feedback` → 注入 `compose_retry_prompt()`。
5. 記錄各模組 SHA256 hash 到 `state.metadata["prompt_version"]` 供追溯。

**Q: Tool Executor 怎麼執行工具？**
A: `src/agent_core/tool_executor.py` `ToolExecutor.execute(name, args)`：
- 從 `ToolRegistry` 取工具實例。
- 執行 `tool(input_model)` 回傳 `ToolResult`（`success`/`data`/`error`）。
- 內部呼叫 `safety.check_tool_args()`，違規時用 `sanitized_tool_args` 或直接拒絕。

**Q: 兩個主要工具實作細節？**
A:
- **Weather** (`src/tools/weather.py`)：Open-Meteo API（geocoding → weather code → WMO mapping），支援 `daily_precipitation_probability_max`。
- **Attractions** (`src/tools/attractions.py`)：6,176 筆 `data/processed/attractions.json`，22 城市、6 分類。`_normalize_city()` 處理 `台/臺`、`英文名`、`區名` 多種寫法。關鍵字搜尋支援「台北圖書館」→ 關鍵字 `圖書館`。類別篩選**優先完全比對 category**，無結果才 fallback 到 tag 比對。

**Q: 多語系如何處理？**
A:
- `LanguageDetector`（`src/harness/language_detector.py`）：fastText/langdetect 偵測 `zh-TW/en/ja`。
- `PromptManager._load_style(language)` 載入 `prompts/styles/{zh-TW,en,ja}.md`。
- Tool 參數注入 `language`（`agent_core.py:350`），Attractions tool 回傳對應語言欄位。
- `AgentCore._infer_category_from_query()` 支援中/英/日關鍵字（住宿/美食/活動/自然）。

---

## 5. Evaluation & Retry 閉環

**Q: Deterministic Evaluator 五項檢查？**
A: `src/evaluation/deterministic.py:60-180`：
| 檢查 | 觸發條件 | 失敗回饋 |
|------|----------|----------|
| `WEATHER_TOOL_CALLED` | query 含天氣關鍵字 | "查詢天氣相關問題但未呼叫 get_weather 工具" |
| `ATTRACTION_TOOL_CALLED` | query 含景點/住宿/活動關鍵字 | "查詢景點/住宿/活動相關問題但未呼叫 search_attractions 工具" |
| `ANSWER_NOT_EMPTY` | 永遠 | "回答內容為空" |
| `RAIN_SUITABILITY` | query 含雨天關鍵字 | "雨天查詢但推薦景點缺少雨天適合性證據（建議優先推薦室內/有遮蔽/住宿類景點）" |
| `GROUNDEDNESS` | 有呼叫工具 | "回答未引用天氣工具回傳的關鍵資訊（溫度/天氣狀況/降雨機率）" 或 "回答未引用景點搜尋工具回傳的具體景點名稱" |

**Q: Rain Suitability 怎麼判斷？**
A: `_check_rain_suitability()`（`deterministic.py:150-175`）：
- 必須有 `search_attractions` 結果。
- 至少前 5 筆中有一筆：`category == "accommodation"` **或** `description` 含「室內/遮雨/屋內/館/有屋頂」 **或** `indoor_outdoor == "indoor/室內/有遮蔽"`。
- 這是**硬性檢查**，非 LLM 判斷。

**Q: Groundedness 怎麼驗證？**
A: `_check_groundedness()`（`deterministic.py:177-210`）：
- Weather：答案必須包含 `temperature` 或 `weather`/`weather_description` 或 `precipitation_probability` 的**確切字串**。
- Attractions：答案必須包含至少一個回傳景點的**確切名稱**（case-insensitive substring）。

**Q: Retry Policy 決策邏輯？**
A: `src/harness/retry.py` `RetryPolicy.decide(agent_state, errors)`：
- 依 `ErrorType`（`missing_evidence`/`tool_failure`/`validation_error`/`safety_violation`/`unsupported_claim`/`retry_exhaustion`/`unknown`）對應策略：`retrieve_again`/`retool`/`replan`/`fallback`/`stop`。
- `max_retries` 到達 → 強制 `FALLBACK`，並加入 `FeedbackBuilder.from_retry_exhaustion()`。

**Q: LLM-as-a-Judge 如何與 Deterministic 結合？**
A: `src/harness/graph.py:220-260` `_create_evaluation_node()`：
- Deterministic FAIL → **最終 FAIL，Judge 不覆蓋**（hard constraints win）。
- Deterministic PASS + Judge PASS → PASS。
- Deterministic PASS + Judge FAIL/ERROR → **REVIEW**（質性分歧，不靜默通過/失敗）。
- Judge 例外 → 記錄 `evaluation["llm_judge_error"]`，以 Deterministic 結果為準。

---

## 6. RAG / 語意搜尋規劃

**Q: 目前 RAG 狀態？**
A: `README.md` 明確標示：**P4 階段規劃中**。目前 `search_knowledge` 尚未實作，`search_attractions` 結構化搜尋為主。

**Q: 未來 RAG 架構規劃？**
A: Chroma（開發）+ PGVector（生產），流程：Ingestion → Chunking → Embedding → Retrieval → Rerank。知識庫結構化參考 `docs/taxonomy.md`。

---

## 7. Prompt 模組化架構

**Q: 為什麼用模組化而非單一 System Prompt？**
A: `src/harness/prompt_manager.py:1-40` 設計理由：
- 3 roles × 3 languages × 3 formats × 1 safety = 27 組合，單一 prompt 會爆炸。
- 模組化 = 3+3+3+1 = 10 檔案，獨立維護、測試、熱重載。
- `state.metadata` 控制 role/format，**同一 Agent 可服務不同人群**（zh-TW 觀光客用 `local_guide`，en 商務旅客用 `professional_cs`）。

**Q: Prompt 版本追蹤如何實作？**
A: `PromptManager._record_prompt_version()`（`prompt_manager.py:140-160`）：
- 各模組檔案 SHA256 前 16 碼 + 組合後完整 prompt SHA256 前 16 碼。
- 存入 `state.metadata["prompt_version"]`，任一執行可完全重現 prompt 內容。

---

## 8. 錯誤分類與分類器

**Q: ErrorClassifier 如何分類？**
A: `src/errors/classifier.py` `ErrorClassifier.classify(context)`：
- 依 `ErrorContext`（`evaluation_result`、`tool_result`、`attempt`/`max_retries`、`exception`）產生 `ClassifiedError` 列表。
- `ErrorType`：`MISSING_EVIDENCE`、`TOOL_FAILURE`、`VALIDATION_ERROR`、`SAFETY_VIOLATION`、`UNSUPPORTED_CLAIM`、`RETRY_EXHAUSTION`、`UNKNOWN`。
- 每類對應 `RetryStrategy`：`RETRIEVE_AGAIN`/`RETOOL`/`REPLAN`/`FALLBACK`/`STOP`。

---

## 9. 面試技術題：實作級回答

**Q: 如何設計多語系觀光 AI 客服的 System Prompt？**
A: 不寫死單一 prompt。用 `PromptManager` 組合：
```python
# 角色
role = state.metadata.get("role", "local_guide")  # local_guide / professional_cs / cultural_expert
# 風格（語言）
style = PromptManager._load_style(state.language)  # prompts/styles/zh-TW.md, en.md, ja.md
# 格式
fmt = PromptManager._load_format(state.metadata.get("output_format", "markdown_output"))
# 安全（永遠包含）
safety = PromptManager._load_safety()  # prompts/system/safety.md
# 組合
system_prompt = "\n\n" + "="*60 + "\n\n".join([role, style, fmt, safety])
```
並注入動態工具說明、城市佔位符、retry hint。版本雜湊記錄於 `state.metadata["prompt_version"]`。

**Q: 如何設計意圖路由與 Fallback？**
A: `IntentClassifier`（`src/harness/intent_classifier.py`）輸出 `user_intent` + `intent_confidence`。Graph 中 `intent_classification` 節點只分類，**不直接路由**。路由由 Agent 根據工具描述決定呼叫 `get_weather` 或 `search_attractions`。Fallback 在 `retry_decision` 節點：`max_retries` 耗盡或 `RetryPolicy` 判定 `FALLBACK` → `fallback` 節點執行 `fallback_fn` 或產生降級回答（`_create_fallback_node`），**永不標記為 success**，狀態設為 `fallback`。

**Q: Prompt Injection 防禦具體怎麼做？**
A: 三層防護（`src/safety/pipeline.py`）：
1. **輸入層**：`check_input()` → `PromptInjectionDetector.check(text, "input")`，偵測到 → `violation_type=PROMPT_INJECTION`，STRICT 模式直接 BLOCK，Agent 不執行。
2. **工具層**：`check_tool_args()` → `ToolGuard.check(tool_name, args, "tool_args")`，檢查參數注入、越權。
3. **輸出層**：`check_output()` → 偵測輸出被操控、洩漏系統資訊。Block 時將 assistant message 替換為安全拒答，原文存 `metadata["suppressed_output"]`（不寫 log）。
所有 detector 例外/timeout **fail-closed**（`_decide_action()`）。

**Q: 如何量化回答品質？**
A: 兩層：
1. **Deterministic**（CI 可跑）：5 項硬性檢查，`pytest tests/test_evaluator.py` 93 tests passing。
2. **LLM Judge**（`src/evaluation/llm_judge.py`）：`GroundednessJudge`、`QualityJudge` 輸出分數 0-1、feedback、metadata。與 Deterministic 結合政策：**硬性約束優先**，質性分歧進入 REVIEW。

**Q: 如何處理「雨天推薦室內景點」這類領域邏輯？**
A: 不靠 Prompt，寫在 **Deterministic Evaluator** `_check_rain_suitability()`（`deterministic.py:150-175`）：
- 強制檢查 `search_attractions` 結果前 5 筆是否含 `category=accommodation` 或 `indoor_outdoor=indoor` 或描述含室內關鍵字。
- 失敗 → `feedback: ["雨天查詢但推薦景點缺少雨天適合性證據..."]` → `RetryPolicy` 策略 `retrieve_again` → 重試時 Agent 收到 feedback，下一輪傾向搜尋住宿/室內類別。

---

## 10. 關鍵檔案對照表

| 功能 | 檔案 | 關鍵類別/函式 |
|------|------|--------------|
| Harness Graph | `src/harness/graph.py` | `create_harness_graph`, `HarnessGraphRunner` |
| Agent State | `src/state.py` | `AgentState`, `initialize_state` |
| Agent Core | `src/agent_core/agent_core.py` | `AgentCore`, `_build_system_prompt` |
| Safety Pipeline | `src/safety/pipeline.py` | `GuardrailsPipeline`, `check_input/output/tool_args/tool_result` |
| Prompt Injection | `src/safety/prompt_injection.py` | `PromptInjectionDetector` |
| PII | `src/safety/pii.py` | `PIIDetector`, `redact()` |
| Content Filter | `src/safety/content_filter.py` | `ContentFilter` |
| Tool Guard | `src/safety/tool_guard.py` | `ToolGuard` |
| Bias Detection | `src/safety/bias_detection.py` | `BiasDetector` |
| Evaluator | `src/evaluation/deterministic.py` | `DeterministicEvaluator`, `evaluate()` |
| LLM Judge | `src/evaluation/llm_judge.py` | `create_llm_judge_evaluator` |
| Retry Policy | `src/harness/retry.py` | `RetryPolicy`, `RetryDecision` |
| Feedback Builder | `src/harness/feedback.py` | `FeedbackBuilder` |
| Error Classifier | `src/errors/classifier.py` | `ErrorClassifier`, `ErrorType` |
| Prompt Manager | `src/harness/prompt_manager.py` | `PromptManager`, `compose_system_prompt` |
| Language Detector | `src/harness/language_detector.py` | `create_language_detector_node` |
| Intent Classifier | `src/harness/intent_classifier.py` | `create_intent_classifier_node` |
| Weather Tool | `src/tools/weather.py` | `WeatherTool` |
| Attractions Tool | `src/tools/attractions.py` | `AttractionsTool`, `search_attractions` |
| Tool Registry | `src/tools/base.py` | `BaseTool`, `ToolRegistry`, `ToolResult` |
| Observability | `src/observability/` | `logging`, `metrics`, `tracing` |

---

## 11. 測試與品質指標

**Q: 測試覆蓋什麼？**
A: `tests/`：
- `test_agent.py`：Agent 執行流程、工具呼叫、狀態管理。
- `test_weather.py` / `test_attractions.py`：工具輸入輸出、錯誤處理、資料完整性。
- `test_evaluator.py`：5 項 deterministic 檢查各種情境。
- `test_prompt_injection.py`：注入攻擊向量測試。
- `test_dashboard.py`：Streamlit UI 串接。

**Q: 目前測試通過率？**
A: `README.md`：**189 tests passing**。

---

## 12. 部署與運維

**Q: 如何啟動服務？**
A: `dashboard/app.py`（Streamlit）或直接用 `HarnessGraphRunner`：
```python
from src.agent_core import create_agent
from src.harness import create_harness_graph_runner

agent = create_agent()
runner = create_harness_graph_runner(
    agent_fn=agent.core.run_with_state,
    max_retries=2,
    enable_safety=True,
    enable_llm_judge=False,
    enable_human_review=False,
)
result = runner.run("花蓮明天會下雨嗎？")
```

**Q: 可觀測性有哪些？**
A: `src/observability/`：
- `logging.py`：structlog JSON 格式，含 `trace_id`、`span_id`。
- `metrics.py`：Prometheus counters/histograms（`safety_checks_total`、`agent_retries_total` 等）。
- `tracing.py`：OpenTelemetry spans（`agent_run`、`llm_call`、`tool_call`、`safety_check`）。

**Q: Docker/K8s 規劃？**
A: `README.md` P6 階段：Dockerfile、Compose、K8s manifests、health/readiness probes、secrets/config management。

---

## 13. 常見誤區釐清

| 誤區 | 正確認知 |
|------|----------|
| 「Retry 就是重跑一次」 | Retry 保留完整 State，注入 Feedback，`attempt+1`，再進 Agent。 |
| 「Safety 只靠 System Prompt」 | Safety 在 **execution flow** 內四個切點強制檢查，fail-closed。 |
| 「LLM Judge 可以推翻 Deterministic」 | **不可**。Deterministic FAIL = 最終 FAIL（hard constraints win）。 |
| 「Fallback 是成功路徑」 | Fallback 狀態為 `fallback`，**永不標記 passed**，原始失敗原因保存在 `metadata["fallback_reason"]`。 |
| 「Thread 複用是預設」 | **預設每次 run 產生新 thread_id**，避免 Streamlit 重跑污染 checkpoint。 |
| 「Sanitized input 自動生效」 | `PipelineResult.sanitized_input` 明確存在，**呼叫端必須決定使用**（Graph 節點會寫入 `state.query` 覆寫）。 |

---

## 14. 擴充指南

**Q: 新增一個 Tool 要改哪裡？**
1. `src/tools/` 新增 `xxx.py` 繼承 `BaseTool`，定義 `input_schema`/`output_schema`/`execute()`。
2. `src/tools/__init__.py` `ToolRegistry` 註冊。
3. `AgentCore._get_tool_schemas()` 自動包含（透過 Registry）。
4. `PromptManager` 的 tool instructions 會動態讀取。
5. Evaluator 若需檢查新工具 → `DeterministicEvaluator` 新增 criterion。

**Q: 新增一個 Role（如 professional_cs）？**
1. `prompts/roles/professional_cs.md` 撰寫人設。
2. 呼叫端 `state.metadata["role"] = "professional_cs"`。
3. `PromptManager.compose_system_prompt()` 自動載入。

**Q: 新增一種語言（如 ko）？**
1. `prompts/styles/ko.md` 撰寫風格指引。
2. `LanguageDetector` 支援 ko 偵測。
3. `PromptManager._load_style()` `lang_map` 加入 `"ko": "ko"`。

---

*此文件基於 2026-10-28 代碼庫狀態生成，所有檔案路徑、行號、類別名稱與實際代碼一致。*