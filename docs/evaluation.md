# 評估機制

台北市觀光 AI Agent Harness 採用決定性評估，以明確規則驗證執行結果，區分 `PASS / UNKNOWN / FAIL` 三種狀態。

## 評估狀態

| 狀態 | 意義 |
|------|------|
| PASS | 所有相關準則皆通過 |
| UNKNOWN | 證據不足，無法判定 |
| FAIL | 與已知證據矛盾或無依據宣告 |

## Runtime Evaluator（6 項指標）

Agent 每次執行完成後，由 `DeterministicEvaluator` 評估。

| 指標 | 權重 | 評估內容 |
|------|------|---------|
| tool_called | 20% | 是否呼叫必要工具 |
| tool_success | 15% | 工具是否執行成功 |
| parameter_accuracy | 15% | 工具參數是否正確 |
| answer_completeness | 20% | 回答是否完整 |
| groundedness | 20% | 景點與行政區是否有資料支持 |
| requirement_matching | 10% | 是否符合使用者需求 |

## CI Integration Tests（10 項指標）

`backend/tests/integration/test_real_api_integration.py` 驗證完整執行流程。

| 指標 | 權重 | 說明 |
|------|------|------|
| tool_called | 8% | 是否呼叫正確工具 |
| tool_success | 8% | 工具呼叫是否成功 |
| parameter_accuracy | 12% | 參數準確性（city、district、category、language 等） |
| answer_completeness | 10% | 回答完整性 |
| requirement_matching | 10% | 需求匹配 |
| groundedness | 17% | 根據性（不編造資料） |
| api_response_validity | 8% | API 回應有效性 |
| retry_and_state_integrity | 12% | 重試與狀態完整性 |
| security_compliance | 10% | 安全合規性 |
| language_consistency | 5% | 語言一致性 |

執行命令：

```bash
python -m pytest backend/tests/integration/test_real_api_integration.py -v
```

兩者差別：

- **Runtime Evaluator**：檢查單次 Agent 執行品質。
- **CI Tests**：驗證整個系統的端對端執行正確性。

## Retry 政策

- PASS：不重試。
- FAIL：僅當失敗準則為可重試類型（如 `tool_error`、`wrong_tool`、`missing_evidence`、`incomplete_answer`）且未達重試上限時建議重試；`out_of_scope`、`invalid_request` 不重試。
- UNKNOWN：不重試。
- 達到重試上限後，強制 Fallback。

超出服務範圍的誠實拒答（`out_of_scope`）直接判定為 `PASS`，不視為失敗。

對應程式碼：`src/evaluation/deterministic.py`、`src/evaluation/types.py`、`src/evaluation/llm_judge.py`、`backend/tests/integration/test_real_api_integration.py`。
