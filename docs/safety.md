# 安全機制

台北市觀光 AI Agent Harness 採用 Guardrails Pipeline 進行安全防護，遵循 fail-closed 原則：偵測器例外、逾時、結果格式錯誤時，絕不靜默通過（ALLOW），一律轉為 WARN 或 BLOCK。

## 設計原則

| 原則 | 說明 |
|------|------|
| Fail-closed | 偵測器失敗時一律不 ALLOW，轉為 WARN 或 BLOCK |
| 四個檢查入口 | `check_input` / `check_output` / `check_tool_args` / `check_tool_result` |
| 無外部模型依賴 | 使用本地 Regex 與 PII 規則 |

## 五大防護模組

| 模組 | 職責 |
|------|------|
| Prompt Injection 偵測 | 偵測提示詞注入攻擊 |
| PII 偵測與編修 | 偵測身分證、手機號碼、Email、信用卡號等 |
| 內容過濾 | 過濾毒性與敏感主題內容 |
| 工具參數防護 | 掃描 SQL injection、command injection、path traversal、XSS |
| 偏差偵測 | 評分地理、人口、文化、經濟偏見 |

## 執行流程

使用者輸入 → `check_input()` → 若 BLOCK 則不執行 Agent，直接回覆安全提示。

Agent 執行後，輸出經 `check_output()`；工具參數經 `check_tool_args()`；工具回傳經 `check_tool_result()`（視為 untrusted，序列化 JSON 後檢查）。

安全攔截絕不進入重試迴圈；`blocked` 為終端狀態。

對應程式碼：`src/safety/pipeline.py`、`src/safety/prompt_injection.py`、`src/safety/pii.py`、`src/safety/content_filter.py`、`src/safety/tool_guard.py`、`src/safety/bias_detection.py`。
