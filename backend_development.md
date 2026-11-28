後端開發參考

Taiwan Tourism AI Agent — Backend Development Specification
後端是這個專案真正的核心。前端負責提供旅遊體驗，而後端除了提供資料 API，更重要的是保留你原本已經建立的 Agent Harness、Tool Calling、Evaluator、Retry & Recovery、Observability 能力。

我建議不要把後端單純設計成 FastAPI CRUD 系統，而是將它定位成：

以 FastAPI 為服務入口、以既有 Agent Harness 為執行核心、以統一資料服務為基礎的 AI Agent Backend。

這樣可以保留原本的 Python Agent 架構，同時支援 React 前端、串流聊天、旅遊資料查詢及 Agent Lab。

Agentic AI + Microservices Architecture
 
Backend Architecture
FastAPI
Python
Agent Harness
LangGraph
SQLite
Docker
Backend Technical Specification · Version 1.0

一、後端整體定位
我建議將後端分成六個主要子系統。

子系統

主要責任

API Layer

接收前端請求、驗證參數、回傳資料

Application Service

管理旅遊功能與業務流程

Agent Harness

管理 Agent 執行、工具調用、評估及重試

Data Service

管理景點、天氣、交通資料

Persistence Layer

儲存對話、執行紀錄、收藏及行程

Observability

追蹤執行流程、錯誤、效能與品質

這六個部分必須有明確責任，避免所有功能最後都集中在 main.py 或原本的 chat.py。

1.1 整體架構圖

text
                  React Frontend
                         │
                         │ HTTP / SSE
                         ▼
                 ┌───────────────┐
                 │    FastAPI    │
                 │   API Layer   │
                 └───────┬───────┘
                         │
             ┌───────────┼───────────┐
             │           │           │
             ▼           ▼           ▼
        Chat Service  Travel API  Agent API
             │           │           │
             ▼           ▼           ▼
        Agent Service  Data Service  Metrics
             │           │           │
             ▼           ▼           ▼
       ┌─────────────────────────────────┐
       │          Agent Harness          │
       │                                 │
       │  Agent Orchestrator             │
       │  Tool Registry                  │
       │  Evaluator                      │
       │  Retry Policy                   │
       │  Recovery                       │
       │  State Management               │
       └────────────────┬────────────────┘
                        │
          ┌─────────────┼─────────────┐
          ▼             ▼             ▼
    Attraction Tool  Weather Tool  Transport Tool
          │             │             │
          ▼             ▼             ▼
     Tourism Data   Open-Meteo      OSRM
          │
          ▼
    Processed Dataset

                        │
                        ▼
                 Persistence Layer
                        │
              ┌─────────┴─────────┐
              ▼                   ▼
           SQLite           File Storage
最重要的設計原則：

一般旅遊 API 不需要經過 Agent，只有真正需要 AI 理解、推理及工具協作的任務才進入 Harness。

例如：

搜尋台北景點：直接呼叫景點服務。

查詢景點詳情：直接讀取資料。

收藏景點：直接操作資料層。

規劃北投一日遊：交由 Agent。

比較多個景點並考慮天氣及交通：交由 Agent。

這樣可以降低 LLM API 使用量，也能讓一般旅遊功能更快、更穩定。

二、後端技術選型
2.1 推薦技術組合
技術

用途

優先程度

Python

後端主要語言

必要

FastAPI

REST API、SSE

必要

Pydantic v2

Schema、參數驗證

必要

Uvicorn

ASGI Server

必要

LangGraph

Agent 流程與狀態管理

沿用現有架構

SQLAlchemy

ORM

建議

SQLite

第一階段資料庫

建議

httpx

外部 API 呼叫

必要

Tenacity

一般外部服務重試

建議

structlog

結構化日誌

建議

pytest

後端測試

必要

pytest-asyncio

非同步測試

建議

Docker

部署

必要

另外有兩個設計決策：

不建議一開始就加入 Redis、Celery、Kafka 等額外基礎設施。

不建議為了前後端分離而重寫原本的 Agent Harness。

先用單體模組化架構（Modular Monolith），等有明確擴充需求再拆分服務。

三、後端專案目錄架構
我建議採用「API Layer + Service Layer + Repository Layer + Agent Layer」的分層方式。


text
backend/
│
├── main.py
│
├── app/
│   │
│   ├── core/
│   │   ├── config.py
│   │   ├── security.py
│   │   ├── logging.py
│   │   ├── exceptions.py
│   │   └── dependencies.py
│   │
│   ├── api/
│   │   ├── router.py
│   │   │
│   │   └── v1/
│   │       ├── health.py
│   │       ├── chat.py
│   │       ├── attractions.py
│   │       ├── weather.py
│   │       ├── transport.py
│   │       ├── itinerary.py
│   │       └── agent.py
│   │
│   ├── schemas/
│   │   ├── common.py
│   │   ├── chat.py
│   │   ├── attraction.py
│   │   ├── weather.py
│   │   ├── transport.py
│   │   ├── itinerary.py
│   │   └── agent.py
│   │
│   ├── services/
│   │   ├── chat_service.py
│   │   ├── attraction_service.py
│   │   ├── weather_service.py
│   │   ├── transport_service.py
│   │   ├── itinerary_service.py
│   │   └── agent_service.py
│   │
│   ├── repositories/
│   │   ├── conversation_repository.py
│   │   ├── agent_run_repository.py
│   │   ├── itinerary_repository.py
│   │   └── favorite_repository.py
│   │
│   ├── models/
│   │   ├── conversation.py
│   │   ├── agent_run.py
│   │   ├── itinerary.py
│   │   └── favorite.py
│   │
│   ├── integrations/
│   │   ├── tourism_data.py
│   │   ├── open_meteo.py
│   │   └── osrm.py
│   │
│   └── database/
│       ├── connection.py
│       └── migrations/
│
├── src/
│   ├── agent/
│   ├── harness/
│   ├── tools/
│   ├── observability/
│   ├── evaluation/
│   └── state.py
│
├── data/
│   └── processed/
│
├── tests/
│   ├── unit/
│   ├── integration/
│   ├── api/
│   └── fixtures/
│
├── scripts/
│   ├── import_attractions.py
│   └── initialize_database.py
│
├── requirements.txt
├── Dockerfile
└── README.md
3.1 各層的責任
層級

可以做什麼

不應該做什麼

API

接收參數、呼叫 Service

寫複雜業務邏輯

Schema

驗證與轉換資料

操作資料庫

Service

執行業務流程

直接處理 HTTP

Repository

資料庫讀寫

呼叫 LLM

Integration

對接外部資料來源

決定 Agent 最終答案

Harness

Agent 執行與品質控制

直接依賴 FastAPI Request

這樣的好處是未來即使將 FastAPI 換成其他 API 框架，Agent 核心也不需要跟著重寫。

四、統一資料模型設計（Attraction Schema）
這是整個後端最重要的基礎之一。

你的專案指定景點資料只使用交通部觀光署指定的開放資料集：

交通部觀光署開放資料集 
我建議所有景點資料，不論是透過 Explore 搜尋、AI 推薦，還是行程規劃取得，都必須經過同一套 Attraction Schema。

4.1 景點資料標準化
不同來源的原始資料可能有不同欄位名稱、日期格式、座標格式。

因此應建立資料匯入與標準化流程：


text
data.gov.tw
     │
     ▼
Raw Dataset
     │
     ▼
Data Parser
     │
     ▼
Data Validation
     │
     ▼
Data Normalization
     │
     ▼
Attraction Schema
     │
     ▼
Processed JSON
     │
     ▼
Attraction Service
建議將原始資料與標準化資料分開保存。

raw/：原始下載資料，不修改原始內容。

processed/：清理、轉換後的正式資料。

metadata/：資料來源、匯入時間、版本、筆數及驗證結果。

4.2 Attraction Schema
以下是建議的標準化格式：


python
from pydantic import BaseModel
from typing import Optional


class Coordinates(BaseModel):
    latitude: Optional[float] = None
    longitude: Optional[float] = None


class Attraction(BaseModel):
    id: str

    name: str
    description: Optional[str] = None

    city: Optional[str] = None
    district: Optional[str] = None

    category: Optional[str] = None

    address: Optional[str] = None
    coordinates: Coordinates

    phone: Optional[str] = None
    website: Optional[str] = None

    image_url: Optional[str] = None

    source: str
    source_updated_at: Optional[str] = None
這個 Schema 有幾個重要原則：

id 必須穩定，不能每次匯入都重新產生。

座標允許缺失，不能自行補造。

電話、網址、圖片等欄位允許為空。

source 必須能追溯資料來源。

不應加入資料集沒有提供的營業時間、票價或評分，除非有另外經過明確授權的資料來源。

4.3 景點 ID 設計
建議優先使用原始資料集提供的唯一識別碼。

如果資料集沒有穩定 ID，才考慮根據來源識別碼或經過規範化的原始資料建立穩定識別碼。

例如：


text
attraction_001
attraction_002
attraction_003
正式系統不要依賴資料陣列的 index 作為 ID，因為資料排序改變後會造成錯誤。

4.4 資料匯入程式
建議建立獨立的 import_attractions.py。

負責：

取得指定資料集。

解析 CSV、JSON 或實際提供的格式。

欄位對應。

座標驗證。

去除重複資料。

建立穩定 ID。

輸出標準化 JSON。

產生匯入報告。

匯入報告可以包含：


json
{
  "dataset": "tourism_attractions",
  "source": "data.gov.tw/dataset/7777",
  "imported_at": "2026-11-28T10:00:00+08:00",
  "total_records": 1200,
  "valid_records": 1180,
  "invalid_records": 20,
  "duplicate_records": 5
}
以上數量只是格式示意，不代表實際資料集筆數。

特別建議增加資料品質檢查：

檢查項目

驗證規則

ID

不可重複

名稱

不可為空

經度

-180 至 180

緯度

-90 至 90

縣市

必須符合行政區資料

座標

經緯度必須同時存在

來源

必須能追溯

重複資料

需要有明確處理規則

五、景點服務 Attraction Service
景點服務是一般旅遊功能的基礎。

它不應依賴 LLM，也不應直接與 Agent 綁定。

5.1 景點服務架構

text
Attraction API
      │
      ▼
Attraction Service
      │
      ▼
Attraction Repository
      │
      ▼
Processed Dataset / SQLite
第一版如果景點資料量不大，可以直接使用記憶體載入 JSON。

例如：


python
class AttractionService:

    def __init__(self, repository):
        self.repository = repository

    def search(
        self,
        city=None,
        district=None,
        category=None,
        keyword=None,
        limit=20,
        offset=0
    ):
        return self.repository.search(
            city=city,
            district=district,
            category=category,
            keyword=keyword,
            limit=limit,
            offset=offset
        )

    def get_by_id(self, attraction_id):
        return self.repository.get_by_id(
            attraction_id
        )
5.2 搜尋 API
建議：


http
GET /api/v1/attractions
支援：

Query Parameter

說明

city

縣市

district

行政區

category

景點類別

keyword

關鍵字

has_coordinates

是否有座標

limit

每頁筆數

offset

分頁位置

範例：


http
GET /api/v1/attractions?city=新北市&district=北投區&limit=20
回傳：


json
{
  "items": [
    {
      "id": "attraction_001",
      "name": "景點名稱",
      "city": "新北市",
      "district": "北投區",
      "category": "nature",
      "coordinates": {
        "latitude": 25.1,
        "longitude": 121.5
      }
    }
  ],
  "pagination": {
    "total": 1,
    "limit": 20,
    "offset": 0
  }
}
這裡的景點名稱及座標為資料格式示意。

5.3 搜尋效能
第一階段：

使用 Python 進行條件過濾。

對景點名稱及描述建立基本文字搜尋。

在啟動時載入標準化資料。

加入快取。

第二階段：

使用 SQLite FTS5 做全文搜尋。

建立縣市、行政區及類別索引。

加入搜尋排序。

目前不需要急著導入 Elasticsearch 或向量資料庫。

尤其是一般景點搜尋，傳統條件搜尋通常已經足夠。

六、外部工具整合層（Integrations）
你的專案目前有三個主要外部資料服務：

觀光署景點資料。

Open-Meteo 天氣 API。

OSRM 路線服務。

我建議每個外部服務都建立獨立 Integration Module。

6.1 Tourism Data Integration
這個服務負責：

資料匯入。

原始欄位解析。

資料格式轉換。

資料品質檢查。

來源追蹤。

正式查詢時，應使用標準化後的資料，不要讓每次 Agent 查詢都重新下載原始資料集。

6.2 Open-Meteo Integration
Open-Meteo 🌤🌍 (@open_meteo) on X
 
Open-Meteo

天氣預報及氣象資料服務

官方網站 
建議建立：


text
integrations/
└── open_meteo.py
主要責任：

接收經緯度。

查詢天氣 API。

轉換回傳欄位。

處理 API 錯誤。

設定快取。

保存資料取得時間。

建議統一回傳：


python
class WeatherData(BaseModel):
    latitude: float
    longitude: float

    temperature: Optional[float] = None
    apparent_temperature: Optional[float] = None

    precipitation_probability: Optional[float] = None
    weather_code: Optional[int] = None

    forecast_time: Optional[str] = None
    fetched_at: str

    source: str = "Open-Meteo"
要特別區分：

forecast_time：天氣預報所對應的時間。

fetched_at：後端實際取得資料的時間。

不能把兩者混為一談。

另外，天氣工具應使用景點座標查詢，而不是讓 LLM 自行猜測座標。

6.3 OSRM Integration
Self host the OSRM API: osrm-backend as a web service
 
OSRM

道路路線及距離估算

官方文件 
建議建立：


text
integrations/
└── osrm.py
主要責任：

起點座標驗證。

終點座標驗證。

路線查詢。

距離計算。

時間估算。

路線幾何資料轉換。

統一資料結構：


python
class RouteResult(BaseModel):
    distance_meters: float
    duration_seconds: float

    geometry: Optional[dict] = None

    origin: Coordinates
    destination: Coordinates

    profile: str
    source: str = "OSRM"
注意：

OSRM 一般使用道路路網計算路線，不能直接提供即時交通狀態，也不能假裝它支援完整的大眾運輸規劃。

如果第一版只支援 driving，就必須明確限制為 driving，不要讓前端顯示不存在的捷運或公車路線。

6.4 外部服務統一錯誤處理
我建議建立共用的 Integration Error：


python
class IntegrationError(Exception):
    pass


class IntegrationTimeoutError(IntegrationError):
    pass


class IntegrationUnavailableError(IntegrationError):
    pass


class IntegrationInvalidResponseError(IntegrationError):
    pass
外部 API 可能發生：

Timeout。

HTTP 429。

HTTP 500。

JSON 格式錯誤。

缺少必要欄位。

座標無效。

無法取得路線。

後端必須把這些狀況轉成可預期的錯誤型別。

不要將外部服務的原始 Exception 直接丟給前端。

七、Agent Harness 整合設計
這是整個專案與一般旅遊網站最大的技術差異。

我建議把現有 Harness 保留為獨立核心，FastAPI 只負責呼叫它。

7.1 Agent Harness 架構

text
                Chat Request
                     │
                     ▼
              Chat Application
                     │
                     ▼
              Agent Service
                     │
                     ▼
             Agent Orchestrator
                     │
          ┌──────────┼──────────┐
          │          │          │
          ▼          ▼          ▼
        Agent      Tool       State
        Graph     Registry   Manager
          │          │          │
          └──────────┼──────────┘
                     │
                     ▼
                 Execution
                     │
          ┌──────────┼──────────┐
          │          │          │
          ▼          ▼          ▼
        Tools     Evaluator   Observer
          │          │          │
          ▼          ▼          ▼
       Results   Feedback    Trace Events
          │          │          │
          └──────────┼──────────┘
                     │
                     ▼
                Final Result
7.2 Agent Orchestrator
Orchestrator 負責管理一次 Agent 任務的完整生命週期。

例如：

使用者輸入：

「幫我規劃一天的北投旅遊，想看自然景觀，也要考慮天氣。」

Agent Orchestrator 應：

建立 Run ID。

建立或取得 Conversation State。

執行 Agent。

監控工具調用。

收集工具結果。

執行 Evaluator。

根據評估結果決定是否重試。

產生結構化結果。

儲存 Trace。

回傳前端。

這些步驟應該集中管理，不要散落在 FastAPI Endpoint 裡。

7.3 Agent 任務狀態
建議定義：


python
from enum import Enum


class RunStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    EVALUATING = "evaluating"
    RETRYING = "retrying"
    PASSED = "passed"
    FAILED = "failed"
    CANCELLED = "cancelled"
狀態轉換：


text
PENDING
   │
   ▼
RUNNING
   │
   ▼
EVALUATING
   │
   ├──── PASSED
   │
   ├──── RETRYING
   │         │
   │         ▼
   │       RUNNING
   │
   └──── FAILED
這個狀態應由後端控制。

前端只能呈現狀態，不能自行決定 Agent 是否通過。

八、Tool Registry 設計
不要讓 Agent 直接依賴各個外部 API。

應該先建立標準化的 Tool Registry。

8.1 第一版工具清單
Tool Name

功能

內部服務

search_attractions

搜尋景點

AttractionService

get_attraction_detail

查詢景點詳情

AttractionService

get_weather

查詢天氣

WeatherService

get_route

查詢道路路線

TransportService

calculate_distance

計算距離

TransportService

未來才考慮加入：

recommend_attractions

validate_itinerary

compare_attractions

get_nearby_attractions

其中 recommend_attractions 可以先作為應用層服務，而不是一定要交給 LLM 自由決定所有排序邏輯。

8.2 Tool 輸入參數
例如景點搜尋：


python
class SearchAttractionsInput(BaseModel):
    city: Optional[str] = None
    district: Optional[str] = None
    category: Optional[str] = None

    keyword: Optional[str] = None

    limit: int = 20
例如交通查詢：


python
class GetRouteInput(BaseModel):
    origin_lat: float
    origin_lon: float

    destination_lat: float
    destination_lon: float

    profile: str = "driving"
這裡特別強調：

起點和目的地一定要分開。

不能再讓原本的 Agent 把「中正紀念堂」與「北投」混在同一個 city 欄位。

8.3 Tool 執行結果
每個 Tool 應統一輸出：


python
class ToolResult(BaseModel):
    tool_name: str

    success: bool

    data: Optional[dict] = None

    error_code: Optional[str] = None
    error_message: Optional[str] = None

    duration_ms: int
這樣 Agent、Evaluator、Observability 都能使用同一個結果格式。

8.4 Tool Calling 的重要限制
我建議增加以下規則：

工具輸入一律使用 Pydantic 驗證。

景點 ID 必須存在於正式資料集。

座標必須在合理範圍內。

限制單次查詢的筆數。

限制單次 Agent 的工具呼叫次數。

設定每個外部服務的 Timeout。

對重複呼叫進行必要的快取。

外部服務錯誤不能被包裝成成功結果。

另外，LLM 產生的 Tool Arguments 是不可信任輸入，不能直接拿來執行。

九、Evaluator 設計
Evaluator 不應只是檢查 AI 有沒有生成文字。

它應該真正驗證 Agent 的執行結果。

我建議將評估分成五大類。

9.1 評估架構

text
Agent Result
     │
     ▼
Evaluator
     │
     ├── Tool Correctness
     │
     ├── Groundedness
     │
     ├── Completeness
     │
     ├── Data Consistency
     │
     └── Response Validity
     │
     ▼
Evaluation Result
     │
     ├── PASSED
     │
     └── FAILED
             │
             ▼
         Retry Policy
9.2 五種評估項目
評估項目

檢查方式

Tool Correctness

是否使用符合任務的工具

Groundedness

景點是否有資料集依據

Completeness

是否完成使用者要求

Data Consistency

名稱、ID、座標是否一致

Response Validity

回傳 JSON 是否符合 Schema

我建議第一版優先實作可確定性驗證的項目。

例如：

景點 ID 是否存在。

回答中的景點名稱是否對應資料集。

座標是否正確。

工具呼叫是否成功。

結構化輸出是否符合 Pydantic Schema。

這些檢查不需要額外消耗 LLM 額度。

第二階段再加入 LLM-as-a-Judge，評估推薦理由及語意完整性。

9.3 評估結果格式

python
class EvaluationItem(BaseModel):
    name: str

    passed: bool

    score: Optional[float] = None

    reason: Optional[str] = None


class EvaluationResult(BaseModel):
    status: str

    items: list[EvaluationItem]

    retry_recommended: bool
重要的是：

passed 是實際檢查結果。

score 沒有真正計算時就是 None。

retry_recommended 不代表一定要重試。

評估結果必須保存。

不要再把 status == passed 自動轉換成 score = 1.0。

十、Retry & Recovery 設計
這個部分是 Harness Engineering 最值得展示的地方。

但我建議不要讓所有錯誤都觸發 Retry。

應該區分：

錯誤類型

處理方式

外部 API Timeout

有條件重試

HTTP 429

依服務規則退避重試

JSON 格式錯誤

修正格式或重新產生

景點不存在

回到資料搜尋，不可虛構

缺少使用者資訊

詢問使用者

Evaluator 未通過

根據失敗原因決定是否重試

超過重試上限

Fallback 或失敗

10.1 Retry Policy
建議第一版：


python
class RetryPolicy:

    MAX_RETRIES = 2

    def should_retry(
        self,
        error_type: str,
        retry_count: int
    ) -> bool:

        if retry_count >= self.MAX_RETRIES:
            return False

        retryable_errors = {
            "timeout",
            "rate_limit",
            "temporary_unavailable",
            "evaluation_failed"
        }

        return error_type in retryable_errors
這只是基本政策，正式版還需要根據錯誤種類區分是否可重試。

例如資料不存在不是單純的暫時性錯誤，不應盲目重試。

10.2 Recovery 策略
重試耗盡後不能讓整個網站無法使用。

例如：

天氣服務失敗：仍提供景點推薦，天氣欄位標記不可用。

OSRM 失敗：仍提供景點列表，不顯示路線估算。

Evaluator 失敗：不宣稱答案通過驗證。

景點查詢失敗：回傳清楚錯誤，請使用者調整搜尋條件。

這就是 Graceful Degradation。

十一、Agent State 與多輪對話管理
這是你原本 Streamlit 程式碼中值得優先重構的部分。

你之前的實作同時有：

自行讀取 history。

建立新的 Agent State。

使用 LangGraph Checkpoint。

使用 conversation_id 作為 thread ID。

這些機制如果沒有統一管理，很容易造成訊息重複。

11.1 建議採用單一主要狀態來源
我建議：

LangGraph Checkpoint 負責 Agent 執行狀態，Conversation Repository 負責應用程式對話紀錄。

兩者目的不同，不應無條件重複載入相同訊息。


text
Conversation Repository
        │
        ▼
Conversation ID
        │
        ▼
LangGraph Thread ID
        │
        ▼
Checkpoint Store
        │
        ▼
Agent State
建議將：


python
thread_id = conversation_id
作為基本對應，但正式使用還要加入使用者或 Session 權限隔離。

11.2 對話資料結構

python
class Conversation(BaseModel):
    id: str

    title: Optional[str] = None

    created_at: str
    updated_at: str

    status: str


class ConversationMessage(BaseModel):
    id: str

    conversation_id: str

    role: str
    content: str

    created_at: str
注意：工具執行事件可以另外存放，不要全部塞成一般的 Assistant Message。

11.3 多使用者隔離
即使第一版不需要註冊，也應該設計 Session 機制。

例如：


text
Browser
   │
   ▼
Anonymous Session
   │
   ▼
Session ID
   │
   ├── Conversation A
   ├── Conversation B
   ├── Favorites
   └── Itinerary
後端必須確認：

Conversation 是否屬於目前 Session。

Run 是否屬於該 Conversation。

是否能存取指定的 Agent Trace。

收藏及行程是否屬於該 Session。

不要只要知道 UUID 就可以讀取任何人的資料。

十二、Chat API 與 Agent 執行 API
這是前端與後端最重要的整合介面。

我建議將 API 分成兩種：

一般 REST API：搜尋、查詢、儲存。

Streaming API：Agent 執行及即時事件。

12.1 完整 API 規劃
統一使用 /api/v1，未來版本升級比較容易。

A. 系統 API
Method

Endpoint

功能

GET

/api/v1/health

健康檢查

GET

/api/v1/health/ready

服務就緒檢查

GET

/api/v1/system/info

系統版本及基本資訊

B. Chat API
Method

Endpoint

功能

POST

/api/v1/chat

一般對話

POST

/api/v1/chat/stream

SSE 串流對話

GET

/api/v1/conversations

對話列表

POST

/api/v1/conversations

建立對話

GET

/api/v1/conversations/{id}

對話詳情

GET

/api/v1/conversations/{id}/messages

訊息紀錄

DELETE

/api/v1/conversations/{id}

刪除對話

C. Attraction API
Method

Endpoint

功能

GET

/api/v1/attractions

搜尋景點

GET

/api/v1/attractions/{id}

景點詳情

GET

/api/v1/attractions/filters

篩選條件

GET

/api/v1/attractions/regions

地區列表

D. Weather API
Method

Endpoint

功能

GET

/api/v1/weather

查詢天氣

GET

/api/v1/weather/forecast

天氣預報

E. Transport API
Method

Endpoint

功能

POST

/api/v1/transport/route

路線查詢

POST

/api/v1/transport/distance

距離估算

F. Itinerary API
Method

Endpoint

功能

GET

/api/v1/itineraries

行程列表

POST

/api/v1/itineraries

建立行程

GET

/api/v1/itineraries/{id}

行程詳情

PATCH

/api/v1/itineraries/{id}

更新行程

DELETE

/api/v1/itineraries/{id}

刪除行程

POST

/api/v1/itineraries/{id}/items

新增景點

PATCH

/api/v1/itineraries/{id}/items/reorder

景點排序

DELETE

/api/v1/itineraries/{id}/items/{item_id}

移除景點

G. Favorites API
Method

Endpoint

功能

GET

/api/v1/favorites

收藏列表

POST

/api/v1/favorites

新增收藏

DELETE

/api/v1/favorites/{attraction_id}

移除收藏

H. Agent Observability API
Method

Endpoint

功能

GET

/api/v1/agent/metrics

執行統計

GET

/api/v1/agent/runs

執行紀錄

GET

/api/v1/agent/runs/{id}

執行詳情

GET

/api/v1/agent/runs/{id}/traces

Trace 事件

GET

/api/v1/agent/runs/{id}/tools

工具紀錄

GET

/api/v1/agent/runs/{id}/evaluation

評估結果

GET

/api/v1/agent/runs/{id}/retries

重試紀錄

POST

/api/v1/agent/test-runs

執行測試案例

注意：Agent Lab 的查詢 API 應有權限控制。公開 Demo 可以提供經過去識別化的測試執行紀錄，但不能讓訪客任意讀取其他使用者的私人對話。

12.2 Chat Request

json
{
  "conversation_id": "uuid",
  "message": "幫我規劃一天的北投旅遊",
  "options": {
    "include_weather": true,
    "include_transport": true
  }
}
12.3 Chat Response

json
{
  "conversation_id": "uuid",
  "run_id": "uuid",
  "status": "passed",
  "answer": "以下是北投一日旅遊建議。",
  "structured_data": {
    "attraction_ids": [
      "attraction_001",
      "attraction_002"
    ],
    "weather": null,
    "transport": null
  },
  "execution": {
    "retry_count": 0,
    "duration_ms": 1200
  }
}
正式版本還應包含：

API Schema Version。

回答生成時間。

資料來源資訊。

Evaluator 狀態。

部分資料失敗狀態。

而且要區分：

run status：Agent 是否執行成功。

evaluation status：品質評估是否通過。

兩者不應混為一個狀態。

十三、SSE Streaming Backend 設計
我認為這是後端第二重要的功能。

如果使用者傳送旅遊問題後，要等 10 秒才看到任何畫面，體驗會非常差。

因此應該使用 Server-Sent Events。

13.1 SSE 執行流程

text
React Frontend
      │
      │ POST /chat/stream
      ▼
FastAPI
      │
      ▼
Chat Service
      │
      ▼
Agent Harness
      │
      ├── status
      ├── tool_start
      ├── tool_end
      ├── evaluation
      ├── retry
      └── final
      │
      ▼
SSE Event Generator
      │
      ▼
React Frontend
13.2 SSE Event 規格
建議統一格式：


text
event: status
data: {
  "run_id": "uuid",
  "stage": "planning"
}

event: tool_start
data: {
  "tool_name": "search_attractions"
}

event: tool_end
data: {
  "tool_name": "search_attractions",
  "success": true,
  "duration_ms": 120
}

event: evaluation
data: {
  "status": "passed"
}

event: final
data: {
  "answer": "北投有幾個值得探索的景點。",
  "attraction_ids": [
    "attraction_001"
  ]
}
這些事件必須使用合法 JSON 序列化，正式實作時不要直接手動拼接 JSON 字串。

13.3 建議的事件種類
Event

說明

run_started

Agent 開始執行

status

執行階段更新

token

回答文字片段

tool_start

工具開始

tool_end

工具結束

evaluation

評估結果

retry

重試事件

final

最終回答

error

執行錯誤

run_completed

執行結束

每個事件應有：


json
{
  "event_id": "evt_001",
  "run_id": "run_001",
  "timestamp": "2026-11-28T10:00:00+08:00",
  "sequence": 1
}
如此一來：

前端能依序呈現事件。

Agent Lab 能建立 Trace。

後端能追蹤執行歷程。

斷線時可以根據事件 ID 設計續傳。

13.4 SSE 程式碼架構
FastAPI 可以使用 StreamingResponse：


python
from fastapi import APIRouter
from fastapi.responses import StreamingResponse
import json

router = APIRouter()


def format_sse(event: str, data: dict):
    payload = json.dumps(
        data,
        ensure_ascii=False
    )

    return (
        f"event: {event}\n"
        f"data: {payload}\n\n"
    )


@router.post("/chat/stream")
async def chat_stream(request: ChatRequest):

    async def event_generator():

        yield format_sse(
            "run_started",
            {"status": "running"}
        )

        # 此處由 Chat Service 執行 Agent，
        # 並將實際事件轉成 SSE。

        yield format_sse(
            "run_completed",
            {"status": "completed"}
        )

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no"
        }
    )
這裡只是 API 骨架，正式版還需要：

非同步事件佇列。

客戶端斷線處理。

任務取消。

Heartbeat。

SSE 事件持久化。

Nginx Buffering 關閉。

避免多次執行同一個請求。

另外，不能在 SSE 連線中斷時直接假設 Agent 已經停止；應該將 HTTP 連線生命週期與 Agent 任務生命週期分開管理。

十四、資料庫設計
我建議採用 SQLite 作為第一階段資料庫。

但要特別區分：

景點資料：來自指定的觀光資料集。

使用者資料：對話、收藏、行程。

Agent 資料：Run、Trace、Tool Call、Evaluation。

三者的用途不同，不應混在同一張資料表。

14.1 ERD 資料庫架構

text
Session
   │
   ├─────────────┐
   ▼             ▼
Conversation   Favorite
   │             │
   ▼             ▼
Message       Attraction
   │
   ▼
AgentRun
   │
   ├──────────────┐
   ▼              ▼
TraceEvent     Evaluation
   │
   ▼
ToolExecution

Session
   │
   ▼
Itinerary
   │
   ▼
ItineraryItem
   │
   ▼
Attraction
14.2 資料表規劃
Table

主要欄位

sessions

id、created_at、expires_at

conversations

id、session_id、title、created_at

messages

id、conversation_id、role、content

agent_runs

id、conversation_id、status、duration_ms

trace_events

id、run_id、sequence、event_type、payload

tool_executions

id、run_id、tool_name、input、output、status

evaluations

id、run_id、status、score、result

favorites

id、session_id、attraction_id

itineraries

id、session_id、title、travel_date

itinerary_items

id、itinerary_id、attraction_id、sort_order

另外可以加入：

created_at

updated_at

deleted_at（需要軟刪除時）

version（需要樂觀鎖定時）

14.3 Agent Run 資料表
這張表是 Agent Lab 的核心。

建議欄位：


sql
CREATE TABLE agent_runs (
    id TEXT PRIMARY KEY,

    conversation_id TEXT,

    status TEXT NOT NULL,

    started_at TEXT,
    completed_at TEXT,

    duration_ms INTEGER,

    retry_count INTEGER DEFAULT 0,

    evaluation_status TEXT,

    error_code TEXT,

    created_at TEXT NOT NULL
);
這樣可以直接計算：

執行次數。

成功率。

失敗率。

平均執行時間。

Retry Rate。

Evaluation Pass Rate。

但要注意統計分母：

例如 Evaluation Pass Rate 只應計算真正完成評估的 Run，而不是將所有執行紀錄都算進去。

### 14.4 Trace Event 資料表

Trace Event 是 Agent Lab 的重要資料來源。

它不只是一般系統 Log，而是用來還原一次 Agent Run 的完整執行過程。

建議使用獨立資料表保存。

sql

```sql
CREATE TABLE trace_events (
    id TEXT PRIMARY KEY,

    run_id TEXT NOT NULL,

    sequence INTEGER NOT NULL,

    event_type TEXT NOT NULL,

    node_name TEXT,

    payload TEXT,

    timestamp TEXT NOT NULL,

    duration_ms INTEGER,

    FOREIGN KEY (run_id)
        REFERENCES agent_runs(id),

    UNIQUE(run_id, sequence)
);
```

建議支援以下事件：

| Event Type | 說明 |
| --- | --- |
| run\_started | Agent 開始執行 |
| node\_started | Agent Node 開始 |
| node\_completed | Agent Node 完成 |
| tool\_started | 工具開始 |
| tool\_completed | 工具完成 |
| evaluation\_started | 開始評估 |
| evaluation\_completed | 評估完成 |
| retry\_started | 開始重試 |
| recovery\_started | 開始 Recovery |
| run\_completed | Agent 執行完成 |
| run\_failed | Agent 執行失敗 |

Trace 必須具備：

- 每次 Run 唯一識別碼。
- 每個事件的順序。
- 事件發生時間。
- 事件類型。
- 對應 Node 或 Tool。
- 必要的執行資訊。
- 執行耗時。

重要設計原則：

Trace Event 應該採用 Append-only 設計。

不要在 Agent 執行完成後，直接覆寫原本的 Trace。

這樣才能完整保留 Agent 的執行歷史。

另外，Trace Payload 不應保存 API Key、Cookie、Session Secret 或其他敏感資訊。

### 14.5 Tool Execution 資料表

Tool Execution 用來記錄每次工具調用。

sql

```sql
CREATE TABLE tool_executions (
    id TEXT PRIMARY KEY,

    run_id TEXT NOT NULL,

    tool_name TEXT NOT NULL,

    input TEXT,

    output TEXT,

    status TEXT NOT NULL,

    error_code TEXT,

    duration_ms INTEGER,

    started_at TEXT,

    completed_at TEXT,

    FOREIGN KEY (run_id)
        REFERENCES agent_runs(id)
);
```

建議記錄：

- 工具名稱。
- 輸入參數。
- 執行結果。
- 成功或失敗。
- 錯誤類型。
- 執行時間。
- 對應 Agent Run。

這些資料未來可以用來分析：

1. 哪個工具最常被呼叫。
2. 哪個工具最容易失敗。
3. 哪個工具平均耗時最高。
4. Agent 是否存在重複工具調用。
5. 哪些工具造成整體執行時間增加。

### 14.6 Evaluation 資料表

sql

```sql
CREATE TABLE evaluations (
    id TEXT PRIMARY KEY,

    run_id TEXT NOT NULL,

    status TEXT NOT NULL,

    score REAL,

    result TEXT,

    retry_recommended BOOLEAN,

    created_at TEXT NOT NULL,

    FOREIGN KEY (run_id)
        REFERENCES agent_runs(id)
);
```

建議將每個 Evaluation Item 一併保存於 result JSON。

例如：

json

```json
{
  "status": "failed",
  "items": [
    {
      "name": "groundedness",
      "passed": true,
      "score": null
    },
    {
      "name": "completeness",
      "passed": false,
      "score": null,
      "reason": "缺少天氣資訊"
    }
  ],
  "retry_recommended": true
}
```

不要只保存最後的 Evaluation Status。

保留完整評估細節，才能在 Agent Lab 中分析品質問題。

### 14.7 資料庫索引

建議建立以下索引：

sql

```sql
CREATE INDEX idx_conversations_session
ON conversations(session_id);

CREATE INDEX idx_messages_conversation
ON messages(conversation_id);

CREATE INDEX idx_agent_runs_conversation
ON agent_runs(conversation_id);

CREATE INDEX idx_agent_runs_status
ON agent_runs(status);

CREATE INDEX idx_trace_events_run
ON trace_events(run_id, sequence);

CREATE INDEX idx_tool_executions_run
ON tool_executions(run_id);

CREATE INDEX idx_evaluations_run
ON evaluations(run_id);

CREATE INDEX idx_favorites_session
ON favorites(session_id);

CREATE INDEX idx_itinerary_session
ON itineraries(session_id);
```

第一階段不需要過度設計資料庫索引。

等實際資料量增加，再根據 Query Performance 進行調整。

# 十五、Agent Observability 設計

這個部分是整個專案最值得保留及展示的功能之一。

Agent Observability 不應只是顯示幾個統計數字，而是必須能夠回答：

- Agent 做了什麼？
- 為什麼呼叫這個工具？
- 工具是否成功？
- Evaluator 為什麼通過或失敗？
- 為什麼觸發 Retry？
- 最後的答案是否有資料依據？

### 15.1 Observability 架構

text

```text
             Agent Execution
                    │
                    ▼
             Observability
                    │
       ┌────────────┼────────────┐
       │            │            │
       ▼            ▼            ▼
     Logger       Metrics       Tracer
       │            │            │
       ▼            ▼            ▼
   System Log   Run Metrics   Trace Events
       │            │            │
       └────────────┼────────────┘
                    │
                    ▼
               SQLite
                    │
                    ▼
                 Agent Lab
```

### 15.2 三種 Observability

| 類型 | 用途 |
| --- | --- |
| Logging | 記錄系統事件及錯誤 |
| Metrics | 統計執行效能及品質 |
| Tracing | 還原完整 Agent 執行流程 |

三者應該分開管理。

例如：

Logging：

text

```text
ERROR: Open-Meteo request timeout
```

Metrics：

json

```json
{
  "total_runs": 100,
  "successful_runs": 92,
  "failed_runs": 8,
  "average_duration_ms": 1850
}
```

Tracing：

text

```text
Run Started
    ↓
Search Attractions
    ↓
Get Weather
    ↓
Evaluation Failed
    ↓
Retry
    ↓
Evaluation Passed
    ↓
Run Completed
```

### 15.3 Agent Metrics

建議第一版提供以下指標：

| Metric | 說明 |
| --- | --- |
| Total Runs | 總執行次數 |
| Successful Runs | 成功次數 |
| Failed Runs | 失敗次數 |
| Success Rate | 執行成功率 |
| Average Duration | 平均執行時間 |
| P95 Duration | 第 95 百分位執行時間 |
| Retry Rate | 重試比例 |
| Average Retry Count | 平均重試次數 |
| Evaluation Pass Rate | 評估通過率 |
| Tool Failure Rate | 工具失敗率 |

計算方式：

$$
SuccessRate =
\frac{SuccessfulRuns}{TotalCompletedRuns}
\times 100
$$

$$
RetryRate =
\frac{RunsWithRetry}{TotalRuns}
\times 100
$$

$$
EvaluationPassRate =
\frac{PassedEvaluations}{CompletedEvaluations}
\times 100
$$

必須明確區分：

- 尚未完成的 Run。
- 執行失敗的 Run。
- 已執行但評估失敗的 Run。
- 完整通過的 Run。

否則統計數據會失去意義。

### 15.4 Structured Logging

建議使用 structlog。

python

```python
import structlog

logger = structlog.get_logger()

logger.info(
    "agent_run_started",
    run_id=run_id,
    conversation_id=conversation_id
)

logger.info(
    "tool_execution_completed",
    run_id=run_id,
    tool_name="search_attractions",
    duration_ms=120,
    success=True
)
```

建議所有重要 Log 都包含：

- timestamp
- run\_id
- conversation\_id
- event\_type
- component
- status
- duration\_ms

這樣可以快速從系統錯誤找到對應 Agent Run。

# 十六、FastAPI Application 實作

### 16.1 Main Application

`main.py` 應該保持簡潔。

不要把所有 API、Agent 邏輯和資料庫操作放在這個檔案。

建議：

python

```python
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api.router import api_router
from app.core.config import settings


@asynccontextmanager
async def lifespan(app: FastAPI):

    # Initialize database
    # Load attraction dataset
    # Initialize Agent Harness
    # Initialize external clients

    yield

    # Close HTTP clients
    # Close database connections
    # Release resources


app = FastAPI(
    title="Taiwan Tourism AI Agent API",
    version="1.0.0",
    lifespan=lifespan
)

app.include_router(
    api_router,
    prefix="/api/v1"
)


@app.get("/")
async def root():
    return {
        "name": "Taiwan Tourism AI Agent",
        "version": "1.0.0"
    }
```

### 16.2 Router 統一管理

`app/api/router.py`

python

```python
from fastapi import APIRouter

from app.api.v1 import (
    health,
    chat,
    conversation,
    attractions,
    weather,
    transport,
    favorite,
    itinerary,
    agent
)

api_router = APIRouter()

api_router.include_router(
    health.router,
    prefix="/health",
    tags=["Health"]
)

api_router.include_router(
    chat.router,
    prefix="/chat",
    tags=["Chat"]
)

api_router.include_router(
    conversation.router,
    prefix="/conversations",
    tags=["Conversations"]
)

api_router.include_router(
    attractions.router,
    prefix="/attractions",
    tags=["Attractions"]
)

api_router.include_router(
    weather.router,
    prefix="/weather",
    tags=["Weather"]
)

api_router.include_router(
    transport.router,
    prefix="/transport",
    tags=["Transport"]
)

api_router.include_router(
    favorite.router,
    prefix="/favorites",
    tags=["Favorites"]
)

api_router.include_router(
    itinerary.router,
    prefix="/itineraries",
    tags=["Itinerary"]
)

api_router.include_router(
    agent.router,
    prefix="/agent",
    tags=["Agent"]
)
```

### 16.3 Configuration Management

建議使用 Pydantic Settings 管理環境變數。

python

```python
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):

    APP_NAME: str = "Taiwan Tourism AI Agent"

    ENVIRONMENT: str = "development"

    DEBUG: bool = False

    DATABASE_URL: str = "sqlite:///./data/app.db"

    LLM_API_KEY: str = ""

    LLM_MODEL: str = ""

    OPEN_METEO_BASE_URL: str = (
        "https://api.open-meteo.com"
    )

    OSRM_BASE_URL: str = (
        "https://router.project-osrm.org"
    )

    REQUEST_TIMEOUT: int = 15

    MAX_AGENT_RETRIES: int = 2

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


settings = Settings()
```

注意：

- `.env` 不可提交到 Git。
- API Key 不可寫死在 Python 程式碼。
- Production 不應啟用 Debug。
- 不同環境應使用不同設定。
- 正式部署應驗證必要環境變數是否存在。

# 十七、API Error Handling 設計

前後端分離後，錯誤格式必須統一。

不要讓每個 Endpoint 自行決定錯誤回傳格式。

### 17.1 統一錯誤 Schema

python

```python
from pydantic import BaseModel
from typing import Optional


class ErrorResponse(BaseModel):

    code: str

    message: str

    details: Optional[dict] = None

    request_id: Optional[str] = None
```

### 17.2 HTTP Status Code

| HTTP Status | 使用情境 |
| --- | --- |
| 200 | 成功 |
| 201 | 建立成功 |
| 204 | 刪除成功，無回傳內容 |
| 400 | 請求參數錯誤 |
| 401 | 尚未驗證身分 |
| 403 | 無權限 |
| 404 | 資料不存在 |
| 409 | 資料衝突 |
| 422 | Schema 驗證失敗 |
| 429 | 請求過於頻繁 |
| 500 | 後端內部錯誤 |
| 502 | 外部服務回應異常 |
| 503 | 外部服務暫時不可用 |
| 504 | 外部服務逾時 |

### 17.3 統一 Exception Handler

python

```python
from fastapi import Request
from fastapi.responses import JSONResponse


async def integration_error_handler(
    request: Request,
    exc: IntegrationError
):
    return JSONResponse(
        status_code=503,
        content={
            "code": "INTEGRATION_UNAVAILABLE",
            "message": "外部資料服務暫時無法使用"
        }
    )
```

實際實作時，應根據不同 Integration Error 對應不同 HTTP Status。

另外，錯誤訊息必須適合前端閱讀。

不應直接暴露：

- API Key。
- Database Connection String。
- Python Stack Trace。
- 外部服務認證資訊。
- 內部檔案路徑。

# 十八、Security 設計

即使第一版是旅遊 Demo，也應該具備基本安全架構。

### 18.1 Session Security

建議第一版使用 Anonymous Session。

後端建立 Session ID，並透過安全 Cookie 或其他受控方式管理。

建議：

- Session ID 使用安全隨機值。
- Cookie 設定 HttpOnly。
- Production 使用 Secure。
- 適當設定 SameSite。
- Session 必須有過期時間。
- 不允許透過任意 UUID 存取其他使用者資料。

### 18.2 API Security

建議加入：

| 安全項目 | 說明 |
| --- | --- |
| CORS | 限制前端來源 |
| Rate Limiting | 限制請求頻率 |
| Input Validation | 驗證使用者輸入 |
| Session Isolation | 隔離使用者資料 |
| Secret Management | 安全保存 API Key |
| Request Size Limit | 限制請求大小 |
| Timeout | 限制外部請求時間 |

### 18.3 Agent Tool Security

Agent Tool Calling 必須特別注意。

LLM 不能直接取得任意系統權限。

建議：

1. Tool 只能呼叫已註冊的功能。
2. Tool Arguments 必須經過 Schema 驗證。
3. 限制單次 Run 的 Tool Call 數量。
4. 限制單次 Run 的執行時間。
5. 不允許 Agent 自行執行任意 Shell Command。
6. 不允許 Agent 任意讀寫檔案。
7. 外部資料必須視為不可信任輸入。
8. Tool 執行結果必須經過檢查。

這樣可以降低 Prompt Injection、Tool Misuse 及非預期資源使用的風險。

# 十九、前後端整合規格

後端開發不能只考慮 API 能不能執行，還必須確保前端能夠正確使用。

我建議在正式開發前，先定義前後端資料契約。

### 19.1 API Response 統一格式

一般查詢 API：

json

```json
{
  "data": {},
  "meta": {
    "request_id": "uuid",
    "timestamp": "2026-11-28T10:00:00+08:00"
  }
}
```

分頁 API：

json

```json
{
  "data": {
    "items": [],
    "pagination": {
      "total": 100,
      "limit": 20,
      "offset": 0
    }
  },
  "meta": {
    "request_id": "uuid"
  }
}
```

錯誤 API：

json

```json
{
  "error": {
    "code": "ATTRACTION_NOT_FOUND",
    "message": "找不到指定景點"
  }
}
```

以上是建議的資料契約，實際使用時應保持整個 API 系統一致。

### 19.2 前端功能與 API 對應

| 前端功能 | 後端 API |
| --- | --- |
| 首頁景點推薦 | GET /api/v1/attractions |
| Explore 景點搜尋 | GET /api/v1/attractions |
| 景點詳細頁 | GET /api/v1/attractions/{id} |
| AI Chat | POST /api/v1/chat/stream |
| AI 天氣資訊 | GET /api/v1/weather |
| 路線規劃 | POST /api/v1/transport/route |
| 建立行程 | POST /api/v1/itineraries |
| 儲存收藏 | POST /api/v1/favorites |
| Agent Lab Dashboard | GET /api/v1/agent/metrics |
| Agent Run Detail | GET /api/v1/agent/runs/{id} |
| Trace Timeline | GET /api/v1/agent/runs/{id}/traces |

### 19.3 前端需要的 Agent 狀態

建議 React 前端使用以下狀態：

typescript

```typescript
type AgentStatus =
  | "idle"
  | "connecting"
  | "planning"
  | "searching"
  | "calling_tool"
  | "evaluating"
  | "retrying"
  | "completed"
  | "failed";
```

這些狀態應該由後端事件映射而來。

不要讓前端自行推測 Agent 是否已經完成。

# 二十、Docker 與部署架構

第一階段建議使用 Docker 單容器部署。

不需要一開始就加入 Kubernetes。

### 20.1 Dockerfile

dockerfile

```dockerfile
FROM python:3.11-slim

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1

COPY requirements.txt .

RUN pip install --no-cache-dir \
    -r requirements.txt

COPY . .

RUN mkdir -p /app/data

EXPOSE 8000

CMD [
    "uvicorn",
    "main:app",
    "--host",
    "0.0.0.0",
    "--port",
    "8000"
]
```

### 20.2 Docker Compose

yaml

```yaml
services:

  backend:
    build: ./backend

    container_name: tourism-ai-backend

    ports:
      - "8000:8000"

    env_file:
      - ./backend/.env

    volumes:
      - ./backend/data:/app/data

    restart: unless-stopped
```

SQLite 資料庫必須使用持久化 Volume，否則容器重建時可能遺失資料。

### 20.3 建議部署架構

React Frontend

Web Application

FastAPI Backend

REST API / SSE

Agent Harness

LangGraph / Tools / Evaluator / Retry / Recovery

SQLite

Persistence

JSON Dataset

Tourism Data

External Services

Open-Meteo / OSRM / LLM Provider

### 20.4 Production 部署注意事項

- 使用 HTTPS。
- 設定正式 CORS Origin。
- 關閉 Debug。
- 設定資料庫備份。
- 設定 Log Rotation。
- 設定 API Rate Limit。
- 設定外部 API Timeout。
- 確保 SQLite Volume 持久化。
- 定期更新 Dependencies。

如果未來需要多個 Backend Worker、較高併發或跨服務共享 Checkpoint，再評估 PostgreSQL、Redis 等服務。

# 二十一、Testing Strategy

測試不能只測試 API 有沒有回傳 HTTP 200。

你的專案有 Agent Harness，因此必須同時驗證資料、工具、Agent 執行及品質評估。

### 21.1 測試分層

| 測試類型 | 測試內容 |
| --- | --- |
| Unit Test | Service、Repository、Schema |
| Integration Test | 外部 API、Database |
| API Test | FastAPI Endpoint |
| Agent Test | Agent Tool Calling |
| Evaluator Test | 評估規則 |
| Retry Test | 重試與 Recovery |
| E2E Test | 完整使用者流程 |

### 21.2 Unit Test

例如景點搜尋：

python

```python
def test_search_attractions():

    results = service.search(
        city="臺北市",
        limit=10
    )

    assert isinstance(results, list)

    assert len(results) <= 10
```

### 21.3 Evaluator Test

python

```python
def test_invalid_attraction_id():

    result = evaluator.evaluate(
        attraction_ids=[
            "invalid_id"
        ]
    )

    assert result.status == "failed"
```

### 21.4 Retry Test

python

```python
def test_retry_limit():

    policy = RetryPolicy()

    assert policy.should_retry(
        "timeout",
        0
    )

    assert policy.should_retry(
        "timeout",
        1
    )

    assert not policy.should_retry(
        "timeout",
        2
    )
```

### 21.5 Agent Integration Test

建議建立固定測試案例：

| 測試案例 | 預期行為 |
| --- | --- |
| 搜尋台北景點 | 呼叫景點工具 |
| 查詢景點天氣 | 呼叫景點與天氣工具 |
| 規劃北投一日遊 | 整合景點及天氣 |
| 查詢不存在的景點 | 不可虛構資料 |
| 天氣 API Timeout | 啟動 Recovery |
| OSRM 失敗 | 保留其他旅遊資訊 |
| Evaluator Failed | 根據政策決定 Retry |

建議使用 Mock 外部服務，避免每次測試都消耗 API 額度。

# 二十二、Backend Development Roadmap

我不建議一次完成所有 API。

應該按照依賴關係逐步開發。

1. Phase 1 — Backend Foundation
   最高優先級- 建立 FastAPI 專案。
   - 建立 Configuration。
   - 建立 Database。
   - 建立統一 Schema。
   - 建立 API Router。
   - 建立 Health Check。
2. Phase 2 — Tourism Data Layer
   - 下載交通部觀光署指定資料集。
   - 建立資料匯入程式。
   - 建立資料標準化流程。
   - 建立 Attraction Repository。
   - 建立 Attraction Service。
   - 完成景點搜尋 API。
3. Phase 3 — External Integrations
   - Open-Meteo Integration。
   - OSRM Integration。
   - HTTPX Client。
   - Timeout。
   - Retry。
   - Cache。
   - 統一錯誤處理。
4. Phase 4 — Agent Harness Integration
   核心差異化功能- 保留原本 Agent Harness。
   - 整合 LangGraph。
   - 建立 Tool Registry。
   - 建立 Agent Orchestrator。
   - 建立 State Manager。
   - 整合 Evaluator。
   - 整合 Retry & Recovery。
5. Phase 5 — Persistence & Observability
   - Conversation Repository。
   - Agent Run Repository。
   - Trace Event。
   - Tool Execution。
   - Evaluation。
   - Agent Metrics。
6. Phase 6 — Chat & Streaming API
   - POST /chat。
   - POST /chat/stream。
   - SSE Event。
   - Token Streaming。
   - Tool Event Streaming。
   - Retry Event。
   - Final Response。
7. Phase 7 — Travel Application APIs
   - Weather API。
   - Transport API。
   - Itinerary API。
   - Favorites API。
   - Session Isolation。
8. Phase 8 — Agent Lab API
   - Metrics Dashboard。
   - Run History。
   - Run Detail。
   - Trace Timeline。
   - Tool Execution。
   - Evaluation Result。
   - Retry History。
9. Phase 9 — Testing & Deployment
   - Unit Test。
   - Integration Test。
   - Agent Test。
   - E2E Test。
   - Docker。
   - Production Configuration。

# 二十三、Backend MVP 完成標準

我建議不要以「API 數量」作為後端完成的判斷標準。

應該以實際功能能否完整運作為依據。

| 功能 | MVP 完成標準 |
| --- | --- |
| FastAPI | 可以正常啟動 |
| Tourism Data | 可以匯入及查詢 |
| Attraction API | 支援篩選及分頁 |
| Weather API | 可以取得天氣 |
| Transport API | 可以取得道路路線 |
| Chat API | 可以正常對話 |
| Agent Harness | 可以執行完整 Agent 流程 |
| Tool Calling | 可以正確呼叫工具 |
| Evaluator | 可以檢查結果 |
| Retry | 可以依政策重試 |
| Recovery | 外部服務失敗時可以降級 |
| Persistence | 可以保存對話及執行紀錄 |
| SSE | 可以串流 Agent 事件 |
| Observability | 可以查看 Run、Trace、Metrics |
| Agent Lab | 可以查看執行歷程 |

## 23.1 最重要的端到端驗收案例

使用者輸入：

「幫我規劃一天的北投旅遊，希望有自然景觀，也要考慮當天天氣。」

預期後端流程：

text

```text
React Frontend
      │
      ▼
POST /api/v1/chat/stream
      │
      ▼
Chat Service
      │
      ▼
Create Agent Run
      │
      ▼
Agent Orchestrator
      │
      ▼
Search Attractions
      │
      ▼
Attraction Service
      │
      ▼
Tourism Dataset
      │
      ▼
Get Weather
      │
      ▼
Open-Meteo
      │
      ▼
Agent Result
      │
      ▼
Evaluator
      │
      ├── PASSED
      │
      └── FAILED
             │
             ▼
          Retry
      │
      ▼
Structured Response
      │
      ├── Save Conversation
      ├── Save Agent Run
      ├── Save Trace
      ├── Save Evaluation
      │
      ▼
SSE Final Event
      │
      ▼
React Frontend
```

驗收時必須確認：

1. 推薦的景點都能在指定觀光資料集中找到。
2. 景點 ID 與資料集一致。
3. 天氣查詢使用真實景點座標。
4. Agent 工具調用有完整紀錄。
5. Evaluator 能夠驗證結果。
6. Retry 次數符合設定。
7. 外部 API 失敗不會導致整個網站崩潰。
8. 前端能即時接收 SSE 事件。
9. Agent Run 能在 Agent Lab 中查詢。
10. 對話與執行紀錄可以正確保存。

# 二十四、最終後端架構建議

完成以上設計後，整個後端應該形成以下架構：

React Frontend

Explore · Chat · Itinerary · Agent Lab

FastAPI — API Layer

REST API · SSE · Session · Validation

Application Services

Chat · Attraction · Weather · Transport · Itinerary

Agent Service

Orchestration · State Management

Agent Harness

LangGraph

Tool Registry

Evaluator

Retry Policy

Recovery

State Manager

Data & Integrations

Tourism · Open-Meteo · OSRM

Observability

Logs · Metrics · Traces

Persistence Layer

SQLite · Conversation · Agent Runs · Trace · Itinerary · Favorites

## 最後的技術決策

我認為這個專案最重要的不是使用多少種後端技術，而是確保以下五件事情：

1. 保留既有 Agent Harness：不要為了改成 FastAPI 而重寫 Agent 核心。
2. 統一旅遊資料來源：所有景點推薦及查詢都必須能追溯至交通部觀光署指定資料集。
3. Agent 與一般 API 分離：一般 CRUD 和景點搜尋不需要經過 LLM。
4. 保留完整執行紀錄：Tool Calling、Evaluator、Retry、Recovery 都必須能追蹤。
5. 前後端使用統一資料契約：React、FastAPI、Agent Harness 必須使用一致的 Schema。

我的建議是：先完成 Phase 1～5，再開發 SSE 與前端整合。 這樣可以先確保資料層與 Agent 核心穩定，再處理使用者體驗。

另外，有三個正式開發前應補上的技術決策：

- 資料來源治理：確認觀光署指定資料集的實際 URL、授權、更新頻率及欄位版本。
- 非同步執行模型：明確區分 SSE 連線與 Agent 任務生命週期，避免斷線造成重複執行。
- 資料庫演進策略：SQLite 作為 MVP 可以，但 LangGraph Checkpoint、交易一致性及多 Worker 部署必須另外驗證。

這樣才會是一個真正具備 Agent Harness、Tool Calling、Evaluation、Retry & Recovery、Observability 的 Taiwan Tourism AI Agent Backend，而不只是提供旅遊資料的 FastAPI 網站。