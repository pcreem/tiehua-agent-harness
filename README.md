# 🌿 Taiwan Tourism Agent Harness

### A Tool-Using Tourism Agent with Evaluation and Stateful Retry

> **LLM 負責 reasoning，Tools 負責 action，Evaluator 負責 verification，Harness 負責 control and recovery。**

## 🎯 Project

Taiwan Tourism Agent Harness 是一個以 **Harness Engineering** 為核心的旅遊 AI Agent。

與一般 Chatbot 不同，本專案讓 Agent 能夠：

* 使用 Tools 執行任務
* 使用語意搜尋取得旅遊知識
* 評估自己的執行結果
* 根據 Structured Feedback 修正
* 在限制次數內 Retry
* 發生錯誤時進行 Re-plan / Re-tool / Re-retrieve

核心目標：

> **讓 LLM 不只是產生答案，而是在一個可控制、可驗證、可恢復的環境中完成任務。**

---

## 🏗️ Architecture

```text
User
  ↓
Agent Harness
  ↓
LLM
  ↓
Tools / Semantic Search
  ↓
Result
  ↓
Evaluator
  ↓
Structured Feedback
  ↓
Error Classification
  ↓
Retry Policy
  ↓
Updated State
  ↓
Re-plan / Re-tool / Re-retrieve
  ↓
Final Answer
```

---

## 🔧 Tools

目前主要 Tools：

```text
get_weather(city)
search_attractions(city, category)
search_knowledge(query)  # 語意搜尋景點知識
```

### Weather

使用 **Open-Meteo API** 取得即時天氣資訊。

### Tourism

從 `data/processed/attractions.json` 結構化資料搜尋景點，支援城市過濾與名稱關鍵字搜尋（例如「台北圖書館」）。

---

## 🔍 Semantic Search (RAG)

語意搜尋工具 `search_knowledge` 已使用 **ChromaDB** + **sentence-transformers (paraphrase-multilingual-MiniLM-L12-v2)** 實作，支援混合檢索（結構化 Metadata 過濾 + 語義重排）。

資料流程：
```
Ingestion (attractions.json → ChromaDB)
    ↓
Hybrid Retrieval (where filter + semantic search)
    ↓
search_knowledge(query, city, category, indoor_outdoor, ...)
```

支援語言：zh-TW / en / ja（多語言 Embedding 模型）。

開啟向量資料庫：`scripts/rebuild_vectorstore.py`（重新建立索引）。
測試：`tests/test_rag.py`、`tests/test_knowledge_tool.py`。

生產環境可擴充為 PGVector，見 `DEVELOPMENT_GUIDE.md` P4 階段規劃。

---

## 🔄 Evaluation & Retry

Agent 產生結果後，不直接視為成功。

```text
Agent Result
  ↓
Evaluator
  ↓
PASS → Final Answer

FAIL
  ↓
Structured Feedback
  ↓
Error Classification
  ↓
Retry Policy
  ↓
Updated State
  ↓
Retry
```

例如：

```json
{
  "status": "fail",
  "error_type": "missing_evidence",
  "retry_strategy": "retrieve_again",
  "feedback": [
    "缺少雨天適合性的證據"
  ]
}
```

Retry 不是重新開始，而是：

> **Previous State → Evaluation → Feedback → Updated State → Retry**

並透過 `MAX_RETRIES` 避免無限循環。

---

## 🧪 Evaluation

使用兩種方式測試 Agent：

### Deterministic Tests

使用 `pytest` 測試：

* Tool execution
* Tool parameters
* API errors
* Retry limit
* State management
* Safety rules

### Agent Evaluation

建立固定 Dataset，測試：

* Tool Routing
* Weather
* Tourism
* Semantic Search
* Groundedness
* Completeness
* Safety

必要時使用 **LLM-as-a-Judge** 進行品質評估。

---

## 🛡️ Safety

Harness 同時處理：

* Prompt Injection
* Hallucination
* Invalid Tool Arguments
* Tool/API Failure
* Unsupported Claims
* Retry Abuse

Safety 不只依賴 Prompt，而是放在 Agent execution flow 中。

---

## 📁 Project Structure

```text
tiehua-agent-harness/
│
├── README.md
├── main.py
├── requirements.txt
│
├── src/
│   ├── agent_core/
│   ├── tools/
│   ├── evaluation/
│   ├── harness/
│   ├── safety/
│   ├── errors/
│   ├── observability/
│   └── state.py
│
├── data/
├── prompts/
├── evaluation/
└── tests/
```

---

## 🛠️ Tech Stack

### Core (In Use)
```text
Python 3.11+
Kilo AI (kilo-auto/free)
Function Calling
Open-Meteo API
Pydantic
pytest
```

### In Progress / Planned
```text
LangGraph        # Harness workflow orchestration (src/harness/graph.py)
structlog        # Structured logging (P3)
prometheus-client # Metrics (P3)
opentelemetry    # Distributed tracing (P3)
LLM-as-a-Judge   # Quality evaluation (P1)
```

### RAG (Implemented)
```text
ChromaDB         # Vector store for RAG (data/chroma)
sentence-transformers # Multilingual embedding model
search_knowledge   # Semantic search tool (hybrid retrieval)
```

---

## ✅ Current Implementation Status

**Implemented (Baseline)**
- Agent core with Function Calling (`weather`, `attractions`, `search_knowledge`)
- Tool dispatch & structured results
- AgentState (history, tool calls/results, retry metadata, intent/language)
- Weather tool (Open-Meteo, geocoding, WMO mapping)
- Attractions tool (6,176 records, 22 cities, 6 categories, provenance)
- RAG / Vector search (ChromaDB + sentence-transformers, 6,312 attractions indexed)
- Deterministic Evaluator v0.2 + evaluator tests
- Intent classification & language detection
- Safety guardrails (Prompt Injection, PII, content filter, tool guard, bias detection)
- Data update script (`scripts/update_data.py`)
- Vector index rebuild (`scripts/rebuild_vectorstore.py`)
- Test suite: **98 tests passing** (agent/weather/attractions/knowledge/rag/evaluator/safety/transport)

**In Progress (per DEVELOPMENT_GUIDE)**
- LangGraph harness (`src/harness/graph.py`) — safety routing, retry/feedback loop, human review, fallback
- Modular prompt system (`src/harness/prompt_manager.py`, `prompts/roles/styles/formats/system`)
- Error classification / Retry policy / Feedback builder
- Safety pipeline expansion (input/output/tool guardrails)
- Observability scaffolding (logging/metrics/tracing)

**Planned (P0–P6)**
- Full stateful retry closed-loop (P0)
- Evaluator Registry + Dataset + LLM Judge CI integration (P1)
- Standardized Tool API (`BaseTool`, `ToolRegistry`, LLM client abstraction) (P2)
- Structured logging / Prometheus / OpenTelemetry (P3)
- Full guardrails & safety audit (P5)
- Docker/Compose/K8s, health/readiness, secrets/config (P6)

傳統 Prompt Engineering：

```text
如何讓 LLM 回答得更好？
```

Harness Engineering：

```text
如何讓 Agent 在 LLM 不可靠的情況下，
仍然能夠可靠地完成任務？
```

因此本專案的核心是：

> **LLM 負責 intelligence，Harness 負責 control。**

**From Prompt Engineering → Agent Engineering → Harness Engineering**
