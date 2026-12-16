# 安全機制

台北市觀光 AI Agent Harness 採 **Guardrails Pipeline** 進行安全防護，遵循 **fail-closed** 原則：偵測器例外、逾時、結果格式錯誤時，絕不靜默通過（ALLOW），一律轉為 WARN 或 BLOCK。

本文件反映實際程式碼（`src/safety/`），不描述尚未實作的功能。

## 1. 設計原則

| 原則 | 說明 |
|------|------|
| **Fail-closed** | 偵測器例外、逾時、結果格式錯誤時，絕不靜默通過，一律轉為 WARN 或 BLOCK。 |
| **三種管線模式** | `STRICT`：任何 BLOCK 級違規直接阻擋；`PERMISSIVE`：僅警告不阻擋（不宣稱風險被消除）；`CUSTOM`：由呼叫者提供決策函數。 |
| **延遲預算** | 預設 `max_latency_ms=1000`，超時模組會被跳過且不 ALLOW。 |
| **四個檢查入口** | `check_input` / `check_output` / `check_tool_args` / `check_tool_result`，分別防護使用者輸入、LLM 輸出、工具參數、工具回傳。 |
| **統計監控** | 記錄 total_checks、block/warn/error/timeout 率與平均延遲。 |

對應程式碼：`src/safety/pipeline.py`。

## 2. 五大防護模組

| 模組 | 檔案 | 職責 |
|------|------|------|
| Prompt Injection 偵測 | `src/safety/prompt_injection.py` | 加權正規表示式 + (選用) LLM-Guard 掃描器；偵測 critical_override / critical_disable / critical_reveal 等信號；支援中英文（含繁體中文）。 |
| PII 偵測與編修 | `src/safety/pii.py` | Presidio (選用) + 自訂正規表示式；台灣身分證字號、台灣手機號碼、Email、信用卡號、IP 位址；部分遮蔽策略。 |
| 內容過濾 | `src/safety/content_filter.py` | 毒性分數與自訂敏感主題規則（暴力、自傷、仇恨言論、色情、非法活動、假消息）。 |
| 工具參數防護 | `src/safety/tool_guard.py` | 危險模式掃描（SQL injection、command injection、path traversal、XSS 等）；參數綱要驗證（類型、長度、數值範圍、enum）。 |
| 偏差偵測 | `src/safety/bias_detection.py` | 地理、人口、文化、經濟偏見評分；超過閾值（預設 0.5）視為違規。 |

## 3. 執行流程

使用者輸入 → `check_input()` → PromptInjection / PII / ContentFilter / Bias → `_decide_action()` → ALLOW / WARN / BLOCK → 若 BLOCK 則不呼叫 LLM，直接回覆安全提示。

輸出同樣經 `check_output()`；工具參數經 `check_tool_args()`；工具回傳經 `check_tool_result()`（視為 untrusted，序列化 JSON 後檢查）。

## 4. 管線模式決策邏輯

`src/safety/pipeline.py` `_decide_action()`：

| Mode | 規則 |
|------|------|
| `STRICT` | 任何 BLOCK 級違規 → BLOCK；其餘 → WARN。 |
| `PERMISSIVE` | 任何問題 → WARN（不宣稱風險被消除）。 |
| `CUSTOM` | 呼叫 `custom_decision_fn(result)`，無效/例外 → WARN。 |
| 共通 | **Timeout 或 detector 例外 → fail-closed，永不 ALLOW**。 |

## 5. PII Redaction

- 偵測到 PII 且 `pii_redact=True` → 呼叫 `pii_detector.redact(text)`。
- `redact()` 回傳 `None` 或拋例外 → 記錄 `redaction.failure`；若 `fail_closed_on_detector_error=True` 直接加入 BLOCK 級 `PII_DETECTED` violation。
- `sanitized_input/output` 明確存在於 `PipelineResult`，呼叫端必須決定是否使用（不自動替換）。
- 原始 PII 不會寫入 metadata、logs 或 error messages。

## 6. Prompt Injection 第二意見

對 prompt injection 違規，採多層確認：

1. Regex 偵測器（已執行）標記違規。
2. Vector Injection Detector：高相似度 → BLOCK，低相似度 → 清除違規（誤報），不確定 → 交給 LLM Judge。
3. LLM-as-a-Judge：確認或清除不確定案例；Judge 錯誤時 fail-closed，保留原始違規。

對應程式碼：`src/safety/pipeline.py` `_apply_llm_judge_second_opinion()`、`src/safety/vector_injection_detector.py`、`src/safety/llm_injection_judge.py`。

## 7. 安全阻斷與終端狀態

- 輸入被 BLOCK → Harness `safety_input_check` 節點直接進 `finalize`，**不執行代理人**，不呼叫任何工具。
- 輸出被 BLOCK → 壓抑不安全內容，替換為安全拒絕訊息，終端。
- 安全阻攔絕不進入重試迴圈；`blocked` 為終端狀態。
- 未經評估的終端狀態（如安全阻斷）會在 `finalize` 節點補記錄最小評估結果，確保 `evaluations` 表與圖流程節點一一對應。

對應程式碼：`src/harness/graph.py`。

## 8. 對應程式碼

| 功能 | 檔案 |
|------|------|
| Guardrails Pipeline | `src/safety/pipeline.py` |
| Prompt Injection | `src/safety/prompt_injection.py` |
| PII | `src/safety/pii.py` |
| Content Filter | `src/safety/content_filter.py` |
| Tool Guard | `src/safety/tool_guard.py` |
| Bias Detection | `src/safety/bias_detection.py` |
| 型別定義 | `src/safety/types.py` |
| LLM Injection Judge | `src/safety/llm_injection_judge.py` |
| Vector Injection Detector | `src/safety/vector_injection_detector.py` |
