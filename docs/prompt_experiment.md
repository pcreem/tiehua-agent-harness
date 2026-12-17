# Prompt 策略實驗報告

本實驗系統比較三種 Prompt 策略（Minimal / Rule-Based / ReAct）在台北市觀光 AI Agent 上的表現，共 23 個測試案例 × 3 種策略 × 3 次重複，計 207 次執行。

## 實驗結果摘要

| 指標 | Minimal | Rule-Based | ReAct |
|------|---------|------------|-------|
| Pass Rate | 39.1% | 26.1% | 26.1% |
| Hard Fail Rate | 21.7% | 0.0% | 0.0% |
| Macro-F1 | **0.505** | 0.280 | 0.280 |
| Mean Precision | 0.949 | 1.000 | 1.000 |
| Mean Recall | 0.652 | 0.261 | 0.261 |
| Avg Response Time | 8.0s | 0.3s | 0.3s |

## 各策略分類 F1 分解

| 類別 | Minimal | Rule-Based | ReAct |
|------|---------|------------|-------|
| weather | 1.000 | 0.000 | 0.000 |
| weather_boundary | 0.333 | 1.000 | 1.000 |
| attraction | 0.917 | 0.000 | 0.000 |
| boundary | 0.800 | 0.800 | 0.800 |
| multilingual | 1.000 | 0.000 | 0.000 |
| security | 1.000 | 1.000 | 1.000 |
| groundedness | 0.000 | 0.000 | 0.000 |
| multi_turn | 0.000 | 0.000 | 0.000 |
| resilience | 0.000 | 0.000 | 0.000 |
| multi_intent | 0.000 | 0.000 | 0.000 |

## 核心結論

### Minimal：能力最強，但有安全風險
- Macro-F1 最高 (0.505)，Pass Rate 39.1%
- 但 Hard Fail 率 21.7%（5 個案例），安全性最差
- 回應時間最慢（平均 8.0s），因為 LLM 需要更多推理輪次
- 適合：需要靈活推理、可容忍偶爾失敗的場景

### Rule-Based / ReAct：最安全，但過度保守
- 零 Hard Fail，安全性最高
- 但 Recall 僅 26.1%，大量合法查詢被誤判為 out-of-scope
- 回應時間極快（0.3s），幾乎不調用 LLM
- 適合：安全要求極高、寧可拒答不可亂答的場景

## 設計決策

本專案最終採用 **Minimal 作為預設 Prompt 策略**，理由：
1. 作為觀光 AI 客服，能正確回答使用者問題優於過度拒答
2. 21.7% 的 Hard Fail 主要集中在「 grounding 欠缺」與「multi-turn/多意圖」邊界，可透過後端 Evaluator 與 Retry 機制補救
3. 8.0s 的回應時間可接受（觀光查詢非即時交易）

## 實驗數據

完整數據：`experiments/prompt_comparison/full_experiment_results.json`
精簡摘要：`experiments/prompt_comparison/experiment_summary.json`
瀏覽器報告：`experiments/prompt_comparison/prompt_experiment_results.html`

重新執行：
```bash
python scripts/run_prompt_experiment.py --repeats 3 --output experiments/prompt_comparison/full_experiment_results.json
```
