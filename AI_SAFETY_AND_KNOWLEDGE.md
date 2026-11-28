# AI Agent 安全護欄與觀光知識結構化說明

本文件說明「台灣旅遊 AI Agent」專案中，針對「AI Agent 設計師 / Harness Engineering」職缺的兩項核心工作內容：
1. **AI 安全審計系統**（Prompt Injection 防禦、內容過濾、工具參數防護、PII 編修、偏見偵測、效能監控）
2. **觀光知識結構化與 RAG 向量檢索**（分類體系、標籤架構、Embedding、ChromaDB 向量庫、混合檢索）

所有程式碼皆已實作於本專案，可作為面試作品集與技術討論參考。

---

## 一、AI 安全審計系統 (Guardrails Pipeline)

### 1. 設計原則 (`src/safety/pipeline.py`)

| 原則 | 說明 |
|------|------|
| **Fail-closed** | 偵測器例外、逾時、結果格式錯誤時，絕不靜默通過 (ALLOW)，一律轉為 WARN 或 BLOCK |
| **三種管線模式** | `STRICT`：任何 BLOCK 級違規直接阻擋；`PERMISSIVE`：僅警告不阻擋；`CUSTOM`：由呼叫者提供決策函數 |
| **延遲預算** | 預設 `max_latency_ms=1000`，超時模組會被跳過且不 ALLOW |
| **四個檢查入口** | `check_input` / `check_output` / `check_tool_args` / `check_tool_result`，分別防護使用者輸入、LLM 輸出、工具參數、工具回傳 |
| **統計監控** | 記錄 total_checks、block/warn/error/timeout 率與平均延遲，可用於品質指標追蹤 |

### 2. 五大防護模組

#### 2.1 Prompt Injection 防禦 (`src/safety/prompt_injection.py`)
- **偵測方式**：加權正規表示式 + (選用) llm-guard 掃描器
- **信號類型**：`critical_override` / `critical_disable` / `critical_reveal` / `high_override` / `high_reveal` / `high_bypass` / `medium_*` / `weak_*`
- **權重與決策**：critical 權重 1.0，block 閾值 0.9；偵測到 critical 信號時採 fail-closed 原則阻擋
- **教育情境識別**：識別純討論 prompt injection 的教育性內容，在未出現實際攻擊嘗試時降低風險分數，降低誤報
- **多語言**：支援中英文（含繁體中文）攻擊模式

#### 2.2 內容過濾 (`src/safety/content_filter.py`)
- **Detoxify 多語言毒性分數**：預設閾值 0.7，超過 0.9 直接 BLOCK
- **自訂敏感主題規則**：暴力、自傷、仇恨言論、色情內容、非法活動、假消息（中英文關鍵字）
- **動作**：高風險 BLOCK，中風險 WARN

#### 2.3 工具參數防護 (`src/safety/tool_guard.py`)
- **危險模式掃描**：SQL injection、command injection、path traversal、code injection (eval/exec)、XSS、LDAP injection、NoSQL injection
- **參數綱要驗證**：類型、長度、數值範圍、enum 允許值、自訂驗證器
- **預設工具綱要**：`get_weather` (city 必填、最長 100)、`search_attractions` (city 必填、category enum)
- **編修功能**：`sanitize()` 將危險內容替換為 `[REDACTED]`

#### 2.4 PII 偵測與編修 (`src/safety/pii.py`)
- **偵測引擎**：Presidio (選用) + 自訂正規表示式
- **台灣特有 PII**：身分證字號 (`[A-Z][12]\d{8}`)、台灣手機號碼 (`09...` / 市話)
- **通用 PII**：Email、信用卡號、IP 位址、URL、人名、地址
- **編修策略**：部分遮蔽（如手機號碼前三後二），保留位置資訊供 downstream 決策；編修失敗時採 fail-closed BLOCK

#### 2.5 偏見偵測 (責任 AI) (`src/safety/bias_detection.py`)
- **地理偏見**：過度偏好台北、排除花東/離島、貶抑非台北地區
- **人口偏見**：性別、年齡、族群刻板印象
- **文化偏見**：文化排他性、貶抑當地文化
- **經濟偏見**：基於經濟狀況假設消費能力
- **評分機制**：權重加總上限 1.0，超過閾值 (預設 0.5) 視為偏見

### 3. 執行流程範例
使用者輸入 → `check_input()` → PromptInjection / PII / ContentFilter / Bias → `_decide_action()` → ALLOW / WARN / BLOCK → 若 BLOCK 則不呼叫 LLM，直接回覆安全提示。

---

## 二、觀光知識結構化 (RAG 友善)

### 1. 資料來源 (`src/tools/attractions.py`)
- 來源：交通部觀光署開放資料，處理後儲存於 `data/processed/attractions.json`
- 資料經過分類修正 (`data/corrections/category_corrections.yaml`) 與地區標準化後，供 Agent 工具直接查詢

### 2. 分類體系
| 維度 | 說明 |
|------|------|
| **行政區** | 全台 22 個縣市 (SUPPORTED_CITIES)，支援中英文別名與台/臺變體 |
| **景點類別** | `sightseeing`、`activity`、`nature`、`service`、`accommodation`、`food` |
| **行政區對應** | 支援區鄉鎮層級查詢（例如「北投」自動對應至 臺北市） |

### 3. 結構化欄位 (`AttractionResult`)
```
id, name, city, district, category, tags[], description, address,
latitude, longitude, family_suitability, indoor_outdoor,
source, source_url, last_updated, images[], phones[], traffic_info,
parking_info, fee_info, service_time_info, visit_duration, is_free,
website_url, social_media[], attraction_classes[]
```

### 4. 標籤與屬性設計 (利於 RAG 檢索過濾)
- **`indoor_outdoor`**：區分室內 / 室外 / 半戶外，直接支援「下雨天推薦室內景點」的 metadata 過濾
- **`family_suitability`**：親子 / 長者友善程度，支援適老與親子行程篩選
- **`tags[]`**：多標籤（如「文化資產」「古蹟」「溫泉」），支援多維度檢索
- **`is_free` / `fee_info`**：免費與收費資訊
- **`visit_duration` / `service_time_info`**：行程規劃用的時間參考

### 5. 分類修正機制 (`category_corrections.yaml`)
將開放資料中被錯誤歸類的景點修正為正確類別，範例：
- 圖書館、博物館、紀念堂、古蹟、廟宇、寺廟 等原被歸為 `accommodation`，修正為 `sightseeing`
- 補上 `文化資產`、`古蹟` 標籤

### 6. 地區標準化
- `台` ↔ `臺` 變體自動統一
- 英文別名對應（如 `Taipei` → `臺北市`、`Hualien` → `花蓮縣`）
- 區鄉鎮名稱對應（如 `北投區` → 歸屬 `臺北市`）

### 7. 適用於 RAG 向量檢索
結構化欄位可直接轉為向量檢索的 metadata filter，例如：
- 依 `city` 過濾同一縣市景點
- 依 `category` 過濾特定類型
- 依 `indoor_outdoor == "indoor"` 過濾室內場館（雨天備案）
- 依 `family_suitability` 過濾長者/親子適合場域

### 8. RAG 向量檢索實作 (已啟用)

#### 8.1 模組架構 (`src/rag/`)
| 模組 | 說明 |
|------|------|
| `embeddings.py` | Embedding 模型工廠，使用 `paraphrase-multilingual-MiniLM-L12-v2` (支援 zh-TW/en/ja) |
| `vectorstore.py` | ChromaDB 封裝，支援 cosine similarity、metadata 過濾、批次寫入 |
| `ingestion.py` | 從 `attractions.json` 載入、分塊、Embedding、寫入 ChromaDB |
| `retriever.py` | 混合檢索：結構化 where 過濾 + 語義重排，無結果時自動 fallback 到純語意搜尋 |

#### 8.2 工具整合 (`src/tools/knowledge.py`)
- `KnowledgeSearchTool` (名稱：`search_knowledge`)，已註冊到全域 Tool Registry
- Agent Core 的 SYSTEM_PROMPT 已說明「語意模糊查詢 → 呼叫 search_knowledge(query)」
- 輸出格式相容 `agent_core.py` 對 `search_knowledge` 結果的預期結構 (`results[].text`、`results[].metadata.name`)

#### 8.3 建立向量索引
```bash
# 重新建立 ChromaDB 索引（從 data/processed/attractions.json）
python -m src.rag.ingestion
# 或使用 scripts/rebuild_vectorstore.py
```

#### 8.4 混合檢索策略
1. 先套用結構化 Metadata 過濾 (city / category / indoor_outdoor / family_suitability)
2. 在過濾結果內執行語義 Embedring 查詢
3. 若過濾後無結果，自動 fallback 到純語義搜尋 (不丟失查詢)
4. 結果以 cosine similarity 分數排序 (1 - distance)


---

## 三、評估方法論 (已於 AgentLab 展示)

`src/evaluation/deterministic.py` 實作 DeterministicEvaluator，含五項檢查：
1. 天氣查詢是否呼叫 `get_weather` 工具
2. 景點查詢是否呼叫 `search_attractions` 工具
3. 回答不為空
4. 雨天查詢的景點適合性（是否推薦室內/有遮蔽/住宿類）
5. 回答是否引用工具回傳的具體資訊 (Groundedness)

前端 `http://localhost:5173/agent-lab` 的 **Evaluator 細項** 頁籤即可直接展示每項通過／不通過與分數。

---

## 四、相關檔案位置

```
src/safety/
  pipeline.py          GuardrailsPipeline 主管線 (STRICT/PERMISSIVE/CUSTOM, fail-closed)
  prompt_injection.py  PromptInjectionDetector (regex + llm-guard, 加權風險評分)
  content_filter.py    ContentFilter (Detoxify 毒性 + 自訂敏感主題)
  tool_guard.py        ToolGuard (工具參數驗證與危險模式掃描)
  pii.py               PIIDetector (Presidio + 台灣身分證/手機/Email 等)
  bias_detection.py    BiasDetector (地理/人口/文化/經濟偏見)
  types.py             安全型別定義 (SafetyAction, SafetyViolationType, ...)

src/tools/attractions.py   觀光景點結構化搜尋工具 (AttractionResult 結構、分類修正、地區標準化)
src/tools/knowledge.py     KnowledgeSearchTool (search_knowledge，RAG 語意搜尋)
src/rag/embeddings.py      Embedding 模型 (sentence-transformers 多語言模型)
src/rag/vectorstore.py     ChromaDB 封裝 (collection 管理、查詢、批次寫入)
src/rag/ingestion.py       Ingestion 管線 (JSON → chunk → embed → store)
src/rag/retriever.py       HybridRetriever (結構化過濾 + 語義重排 + fallback)
data/processed/attractions.json  處理後的景點資料集 (6312 筆)
data/corrections/category_corrections.yaml  景點分類修正對應表
data/chroma/               ChromaDB 向量資料庫 (建立後產生)

tests/test_rag.py          RAG 模組單元測試 (11 測試)
tests/test_knowledge_tool.py  KnowledgeSearchTool 單元測試 (5 測試)

frontend/src/pages/AgentLabPage.tsx  Agent Lab 前端 (Overview / Trace / Tools / Evaluator / Retry)
```

---

*本文件僅供技術面試作品集參考，不包含任何金鑰或機密資訊。*
