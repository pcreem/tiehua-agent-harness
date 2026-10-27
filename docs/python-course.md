# Python 課程設計：AI Agent / Harness Engineering 應用

本課程對應職缺「AI Agent 設計師 / Harness Engineering」必備的 Python 能力，聚焦於自動化腳本與資料處理流程。

> 配套練習題與完整解答：[`python-exercises.md`](./python-exercises.md)（48 題 + 6 個進階挑戰）

## 模組一：Python 基礎與資料處理（2 週）
- 語法、函式、模組、虛擬環境、pip
- 檔案 I/O、JSON / CSV / YAML 解析
- 資料清洗：pandas、正則表達式
- HTTP 請求：requests / httpx
- 非同步：asyncio、aiohttp
- 實作：撰寫資料生成與更新腳本（對應 `scripts/update_data.py`）

## 模組二：LLM API 與 Prompt 系統（2 週）
- OpenAI / Anthropic / Google Gemini SDK
- chat completions、system/user/assistant 訊息結構
- Function Calling / Tool Use 定義與執行
- Prompt 模板管理（Jinja2 / 字串模板）
- 結構化輸出：Pydantic、JSON Schema 驗證
- 實作：多語系 System Prompt + Function Calling 範例

## 模組三：RAG 與向量資料庫（2 週）
- Chunking 策略（固定長度、語意、遞迴）
- Embedding（sentence-transformers、OpenAI embeddings）
- 向量資料庫：Chroma（dev）、PGVector（prod）
- 檢索策略：top-k、MMR、rerank
- 實作：觀光知識庫 Ingestion → Chunking → Embedding → Retrieval

## 模組四：Agent 框架與工作流（2 週）
- LangChain / LlamaIndex 基礎
- LangGraph 狀態機、節點、邊、條件路由
- 工具註冊表、ToolRegistry、BaseTool 抽象
- 重試策略、錯誤分類、狀態管理（AgentState）
- 實作：LangGraph harness 含 retry/feedback loop

## 模組五：安全與品質評估（1 週）
- Prompt Injection 防禦、輸入/輸出護欄
- 內容過濾、敏感查詢處理
- 幻覺偵測、Groundedness 檢查
- 評估：pytest、Dataset、LLM-as-a-Judge
- 實作：安全 pipeline + 評估測試集

## 模組六：可觀測性與部署（1 週）
- structlog 結構化日誌
- Prometheus metrics、OpenTelemetry tracing
- Docker / Compose、設定管理（pydantic-settings）
- 實作：健康檢查、metrics endpoint

## 課程產出（Capstone）
建構一個多語系觀光 AI Agent：
1. 資料爬取與結構化（Python 腳本）
2. RAG 知識庫建立
3. Function Calling 工具（天氣、景點）
4. LangGraph harness 含安全與重試
5. 評估測試集與品質報表
6. Docker 部署

## 評估方式
- 每模組小作業（自動化腳本、RAG pipeline）
- Capstone 專案（GitHub repo + Prompt 設計案例）
- 技術面試：System Prompt 設計討論

## 對應職缺工作內容的練習索引

| 職缺工作內容 | 對應練習 |
|---|---|
| 自動化工作流開發 | 1–10、48 |
| Function Calling 與工具調用邏輯 | 11–15、30–32、36 |
| 多語系意圖路由與 Fallback | 16、20、37 |
| RAG 知識庫架構與內容管理 | 21–29、48 |
| 安全審計（Injection / 幻覺 / 敏感查詢） | 38–41、44 |
| 品質指標與評估方法論 | 42–44 |
| 效能監控 | 45–46 |
| 團隊賦能與技術文件 | 課程設計文件 + 範例程式碼註解 |
