以下我會將你的 **Taiwan Tourism AI Agent** 前端開發部分，進一步整理成可以直接交給前端工程師或 AI Coding Agent（例如 Cursor、Claude Code、Codex）執行的技術規格。

這次不只描述有哪些頁面，而是深入定義：

- 前端整體架構與技術選型。
- UI/UX 設計規範。
- 每個頁面的版面配置。
- React 元件拆分。
- API 串接方式。
- Zustand 狀態管理。
- SSE 即時串流。
- 地圖、景點卡片與行程互動。
- Agent Lab 執行追蹤介面。
- 響應式設計。
- 錯誤處理、載入狀態及驗收標準。

# Taiwan Tourism AI Agent — Frontend Development Specification

\<box gap={2}\> \<AsyncImageGroup query={\["modern Taiwan travel website UI desktop scenic tourism landing page design","modern AI travel assistant chat dashboard interface map cards UI","travel itinerary planner dashboard map timeline modern web design","AI agent observability dashboard execution trace developer interface dark mode"\]} aspectRatio="5:4" layout="bento"/\> \<title size="2xl"\>Taiwan Tourism AI\</title\> \*\*AI Travel Discovery · Intelligent Trip Planning · Agent Harness Visualization\*\*

\<row wrap="wrap" gap={2}\> \<badge color="success"\>React + Vite\</badge\> \<badge color="info"\>TypeScript\</badge\> \<badge\>Tailwind CSS\</badge\> \<badge\>Zustand\</badge\> \<badge\>TanStack Query\</badge\> \<badge\>Leaflet\</badge\> \</row\> \<text color="secondary" size="xs"\>Frontend Technical Specification · Version 1.0\</text\> \</box\>

# 一、前端產品定位與設計理念

我建議整個前端採取「旅遊產品優先，AI 技術能力融入其中」的設計理念。

不要讓網站看起來像一個工程師使用的管理系統，也不要讓它只是一般的 ChatGPT 聊天介面。

使用者進入網站時，應該感受到這是一個專業的台灣旅遊探索平台。

而當使用者進入 Agent Lab，則可以看到完整的 AI Agent 執行過程。

## 1.1 前端設計的兩種體驗

\<grid columns={2} gap={3}\> \<grid-item\> \<AsyncImage query="premium travel discovery website UI Taiwan travel scenic landscape warm white green interface" aspectRatio="5:4" width="100%"/\> \*\*Travel Experience\*\*

```
<text color="secondary" size="sm">一般使用者體驗</text>
- 旅遊探索
- AI 對話
- 景點推薦
- 行程規劃
```

\</grid-item\> \<grid-item\> \<AsyncImage query="dark AI agent observability dashboard workflow execution trace developer UI" aspectRatio="5:4" width="100%"/\> \*\*Agent Engineering\*\*

```
<text color="secondary" size="sm">技術展示體驗</text>
- Agent Trace
- Tool Calling
- Evaluator
- Retry & Recovery
```

\</grid-item\> \</grid\>

兩者應使用同一套設計系統，但視覺呈現可以有所區別：

- 旅遊區域：明亮、自然、舒適、圖片導向。
- Agent Lab：深色、資訊密集、工程監控風格。
- 共用：字體、品牌色、按鈕、表單、圓角及互動規範。

# 二、前端技術架構

## 2.1 技術選型

| 技術 | 用途 | 選擇理由 |
| --- | --- | --- |
| React | UI 框架 | 元件化、成熟生態 |
| Vite | 開發及建置 | 快速、部署簡單 |
| TypeScript | 型別系統 | 降低資料格式錯誤 |
| Tailwind CSS | CSS 樣式 | 快速建立一致設計 |
| shadcn/ui | UI 元件 | 可客製化、易維護 |
| React Router | 路由管理 | 多頁面切換 |
| Zustand | 全域狀態 | 管理收藏及行程 |
| TanStack Query | API 狀態 | 快取、重試、載入 |
| React Leaflet | 地圖 | 景點與路線呈現 |
| Recharts | 圖表 | Agent Metrics |
| Lucide React | Icon | 統一圖示風格 |
| Zod | 資料驗證 | API 回傳資料驗證 |

另外建議增加：

- `react-markdown`：顯示 AI Markdown 回答。
- `@dnd-kit`：行程景點拖曳排序。
- `date-fns`：日期及時間格式化。
- `sonner`：操作成功、失敗提示。
- `ky` 或 Axios：API HTTP Client。

## 2.2 前端架構圖

text

```text
React Application
│
├── App
│   ├── Router
│   ├── QueryProvider
│   ├── ThemeProvider
│   └── GlobalErrorBoundary
│
├── Layout
│   ├── MainNavbar
│   ├── Sidebar
│   ├── Footer
│   └── MobileNavigation
│
├── Pages
│   ├── HomePage
│   ├── ChatPage
│   ├── ExplorePage
│   ├── ItineraryPage
│   ├── AgentLabPage
│   └── AboutPage
│
├── Features
│   ├── Chat
│   ├── Attractions
│   ├── Weather
│   ├── Transport
│   ├── Itinerary
│   └── AgentObservability
│
├── Services
│   ├── apiClient
│   ├── chatService
│   ├── attractionService
│   ├── weatherService
│   ├── transportService
│   └── agentService
│
└── Stores
    ├── chatStore
    ├── itineraryStore
    ├── favoritesStore
    └── uiStore
```

這裡最重要的是採用 Feature-based Architecture。

不要將所有元件全部放在 `components/` 裡面。

例如 Chat 相關的元件就放在 `features/chat/`，景點相關的元件放在 `features/attractions/`。

未來增加功能時，比較容易維護。

# 三、整體 UI/UX 設計規範

## 3.1 品牌視覺

我建議採用「Taiwan Nature + Modern AI」的風格。

\<box border radius="xl" padding={3} gap={3}\> \*\*Color System\*\*

\<grid columns={4} gap={2}\> {#each \[{c:"#183F35",n:"Forest Green"},{c:"#4D8068",n:"Natural Green"},{c:"#E9F0E9",n:"Soft Sage"},{c:"#E9B96E",n:"Warm Gold"},{c:"#F7F8F5",n:"Background"},{c:"#FFFFFF",n:"Surface"},{c:"#27332F",n:"Text"},{c:"#DCE3DD",n:"Border"}\] as x} \<grid-item\> \<box background={x.c} radius="md" height="48px" border/\> \<text size="xs" weight="medium"\>{x.n}\</text\> \<caption color="secondary"\>{x.c}\</caption\> \</grid-item\> {/each} \</grid\> \<divider color="subtle"/\> \*\*Typography\*\* \- 英文：Inter \- 中文：Noto Sans TC \- 數字：Inter Tabular \<divider color="subtle"/\> \*\*Component Style\*\* \- 卡片圓角：12–18px \- 按鈕圓角：8–12px \- 頁面最大寬度：1440px \- 內容區塊間距：24–32px \- 基礎間距系統：4px \</box\>

## 3.2 響應式設計

必須從一開始就支援 Desktop、Tablet、Mobile。

| 裝置 | 寬度 | 設計方式 |
| --- | --- | --- |
| Mobile | 320–767px | 單欄、底部導覽 |
| Tablet | 768–1023px | 雙欄、可收合側欄 |
| Desktop | 1024–1439px | 完整頁面 |
| Large Desktop | 1440px+ | 最大寬度限制 |

特別注意：

- Chat 的三欄版面在手機不能硬塞。
- 地圖在手機應可切換全螢幕。
- Agent Lab 的 Trace 與 JSON 面板應改成可收合。
- 表格應支援橫向捲動或改為資訊卡片。

# 四、首頁 `/` 詳細設計

\<AsyncImageGroup query={\["premium travel website hero Taiwan mountains landscape modern minimal web design","travel destination discovery homepage destination cards clean white green UI","travel website search destination hero section modern responsive UI"\]} aspectRatio="16:9" layout="bento"/\>

首頁的目標是讓使用者在 5 秒內理解這個網站的用途。

## 4.1 頁面結構

text

```text
HomePage
│
├── Navbar
│   ├── Logo
│   ├── Navigation
│   └── CTA Button
│
├── HeroSection
│   ├── Background Image
│   ├── Main Title
│   ├── Description
│   └── AISearchBox
│
├── QuickExploreSection
│   ├── Northern Taiwan
│   ├── Central Taiwan
│   ├── Southern Taiwan
│   └── Eastern Taiwan
│
├── FeaturedAttractions
│
├── AIIntroduction
│
├── PopularTravelIdeas
│
├── AgentTechnologySection
│
└── Footer
```

## 4.2 Hero Section

主標題：

**探索台灣，讓 AI 為你的旅程找到更多可能。**

副標題：

從景點探索、天氣查詢到智慧行程規劃，透過 AI 助理，輕鬆發現台灣每個值得造訪的地方。

中央放置大型搜尋框：

\<box border radius="2xl" padding={3} gap={3}\> \<title size="xl"\>今天想去哪裡走走？\</title\> \<text color="secondary" size="sm"\>告訴 AI 你的旅遊想法，讓它幫你探索台灣。\</text\> {@body const \[q,setQ\] = DIL.useState("幫我規劃一天的北投旅遊行程")} \<input value={q} onChange={setQ} placeholder="例如：推薦台北附近的自然景點"/\> \<row align="center" justify="between"\> \<text color="secondary" size="xs"\>AI Travel Assistant\</text\> \<button onClick={()=\>GenUI.issueNewTurn("請幫我透過 Taiwan Tourism AI 規劃旅遊："+q)} disabled={\!q.trim()}\> 開始探索 \<icon name="arrow-right" size="xs"/\> \</button\> \</row\> \</box\>

## 4.3 快速探索區

使用四個台灣地區入口：

\<grid columns={2} gap={3}\> \<grid-item\> \<AsyncImage query="Taipei Taiwan city skyline 101 mountain scenery" aspectRatio="16:9" width="100%"/\> \*\*北部地區\*\*

```
<text color="secondary" size="xs">台北、新北、基隆、桃園</text>
```

\</grid-item\> \<grid-item\> \<AsyncImage query="Sun Moon Lake Nantou Taiwan landscape" aspectRatio="16:9" width="100%"/\> \*\*中部地區\*\*

```
<text color="secondary" size="xs">台中、南投、彰化、苗栗</text>
```

\</grid-item\> \<grid-item\> \<AsyncImage query="Kaohsiung Taiwan harbor sunset" aspectRatio="16:9" width="100%"/\> \*\*南部地區\*\*

```
<text color="secondary" size="xs">台南、高雄、屏東、嘉義</text>
```

\</grid-item\> \<grid-item\> \<AsyncImage query="Hualien Taiwan Taroko mountains coast landscape" aspectRatio="16:9" width="100%"/\> \*\*東部地區\*\*

```
<text color="secondary" size="xs">花蓮、台東、宜蘭</text>
```

\</grid-item\> \</grid\>

點擊區域後，導向：

`/explore?region=north`

這裡的區域分類應由前端固定的行政區對照表管理，不應讓 LLM 決定；`ExplorePage` 收到 `region` 參數後，應透過該對照表轉換為對應縣市列表再向後端查詢（或由後端 `/api/v1/attractions/regions` 提供對照）。

## 4.4 推薦景點區

使用 `FeaturedAttractions` 元件。

每張景點卡片需要：

- 景點圖片。
- 景點名稱。
- 縣市及行政區。
- 景點類型。
- 簡短介紹。
- 收藏按鈕。
- 查看詳情按鈕。

景點資料必須來自指定的 data.gov.tw 資料集。

如果資料沒有圖片，就使用一致的預設景點圖片或分類圖，不可虛構資料。

# 五、AI Chat `/chat` 詳細設計

這是整個產品的核心功能。

\<AsyncImageGroup query={\["AI travel assistant chat interface desktop three column layout map travel cards","modern travel AI chatbot UI with attraction recommendation cards","AI chatbot map side panel travel dashboard desktop"\]} aspectRatio="5:4"/\>

## 5.1 Desktop 版面

建議使用三欄式架構。

\<box border radius="xl" clip gap={0}\> \<box background="#183F35" theme="dark" padding={3}\> \<row align="center" justify="between"\> \*\*Taiwan Tourism AI\*\* \<badge color="success"\>AI Online\</badge\> \</row\> \</box\> \<row align="stretch" gap={0}\> \<box background="surface-secondary" width="22%" padding={2} gap={2}\> \<text weight="semibold" size="xs"\>CONVERSATIONS\</text\> \<badge\>+ New Chat\</badge\> \<text size="xs"\>北投一日遊\</text\> \<text size="xs"\>台北自然景點\</text\> \<text size="xs"\>台南美食探索\</text\> \<spacer/\> \<text size="xs" color="secondary"\>對話紀錄\</text\> \</box\> \<box flex="1" padding={2} gap={3}\> \<title size="lg"\>北投旅遊推薦\</title\> \<box background="surface-secondary" radius="lg" padding={2}\> \<text size="xs" color="secondary"\>YOU\</text\> 我想去北投走走，有什麼推薦？ \</box\> \<box background="surface" border radius="lg" padding={2} gap={2}\> \<text size="xs" color="success" weight="semibold"\>AI ASSISTANT\</text\> 可以先從北投的景點探索開始，以下是符合搜尋條件的推薦結果。 \<box background="surface-secondary" radius="md" padding={2}\> \*\*景點推薦卡片\*\*

```
      <text color="secondary" size="xs">景點資訊、推薦原因、收藏操作</text>
    </box>
  </box>
  <spacer/>
  <box border radius="lg" padding={2}>
    <text color="secondary" size="xs">輸入旅遊問題...</text>
  </box>
</box>
<box background="surface-secondary" width="23%" padding={2} gap={2}>
  <text weight="semibold" size="xs">TRAVEL INFO</text>
  <box background="surface" radius="md" padding={2}>
    **地圖**

    <icon name="map-pin" color="success" size="xl"/>
    <text color="secondary" size="xs">景點位置</text>
  </box>
  <box background="surface" radius="md" padding={2}>
    **天氣資訊**
    <text size="xs" color="secondary">溫度與資料時間</text>
  </box>
  <box background="surface" radius="md" padding={2}>
    **我的行程**
    <text size="xs" color="secondary">已加入景點</text>
  </box>
</box>
```

\</row\> \</box\> \<caption color="secondary"\>概念性版面示意，正式實作時使用真實 API 資料。\</caption\>

建議寬度：

| 區域 | 寬度 |
| --- | --- |
| 左側對話紀錄 | 240px |
| 中央聊天區 | minmax(400px, 1fr) |
| 右側資訊區 | 320px |

中央聊天區應有獨立捲動，不應讓整個網站跟著聊天內容一起移動。

## 5.2 Chat 元件拆分

text

```text
features/chat/
│
├── components/
│   ├── ChatSidebar.tsx
│   ├── ChatHeader.tsx
│   ├── ChatMessageList.tsx
│   ├── UserMessage.tsx
│   ├── AssistantMessage.tsx
│   ├── ChatInput.tsx
│   ├── StreamingIndicator.tsx
│   ├── AgentProgress.tsx
│   └── SuggestedPrompts.tsx
│
├── cards/
│   ├── AttractionCard.tsx
│   ├── WeatherCard.tsx
│   ├── TransportCard.tsx
│   └── ItineraryPreviewCard.tsx
│
├── hooks/
│   ├── useChat.ts
│   └── useChatStream.ts
│
└── services/
    └── chatService.ts
```

## 5.3 聊天訊息的資料型別

typescript

```typescript
export type ChatRole = "user" | "assistant";

export interface ChatMessage {
  id: string;
  role: ChatRole;
  content: string;
  createdAt: string;

  structuredData?: {
    attractionIds?: string[];
    weather?: WeatherData | null;
    transport?: TransportData | null;
  };

  status?: "sending" | "streaming" | "completed" | "failed";
}
```

我建議將自然語言內容與結構化資料分開。

`AssistantMessage` 負責顯示 AI 回答。

`AttractionCard` 負責顯示景點。

`WeatherCard` 負責顯示天氣。

如此一來，AI 回答格式即使改變，也不會影響整個前端。

## 5.4 SSE 串流功能

聊天不能使用一般的同步 HTTP 等待方式作為主要體驗。

建議：

text

```text
User Input
    ↓
POST /api/v1/chat/stream
    ↓
FastAPI SSE
    ↓
Frontend Event Handler
    ↓
Update Chat UI
    ↓
Display Agent Progress
    ↓
Render Final Structured Data
```

前端應支援以下事件：

| Event | 前端行為 |
| --- | --- |
| `status` | 顯示 Agent 執行階段 |
| `token` | 更新文字回答 |
| `tool_start` | 顯示工具執行中 |
| `tool_end` | 更新工具執行結果 |
| `evaluation` | 顯示評估狀態 |
| `retry` | 顯示重試資訊 |
| `final` | 顯示最終回答 |
| `error` | 顯示錯誤及重試入口 |

特別提醒：如果使用 POST 傳送聊天內容，瀏覽器原生 `EventSource` 並不支援 POST，應使用 `fetch()` 搭配 `ReadableStream` 讀取 SSE。

另外要實作：

- 中止生成。
- 網路中斷提示。
- 串流結束檢查。
- 重複事件避免。
- 重新連線或重新送出策略。

## 5.5 Agent 執行進度

聊天時可以顯示一個簡潔的執行狀態：

\<box border radius="lg" padding={3} gap={3}\> \<row align="center" justify="between"\> \*\*AI 正在規劃旅程\*\* \<badge color="info"\>執行中\</badge\> \</row\> \<list connector="solid" marker="number" gap={2}\> \<list-item\> \*\*理解旅遊需求\*\*

```
  <text color="secondary" size="xs">辨識目的地及旅遊條件</text>
</list-item>
<list-item>
  **搜尋景點資料**

  <badge color="success">Completed</badge>
</list-item>
<list-item>
  **查詢天氣資訊**

  <badge color="info">Running</badge>
</list-item>
<list-item>
  **驗證推薦結果**

  <text color="secondary" size="xs">等待工具執行完成</text>
</list-item>
```

\</list\> \</box\>

這個進度必須來自後端 SSE 事件，不可以用前端固定的動畫假裝 Agent 正在執行。

# 六、景點探索 `/explore` 詳細設計

\<AsyncImageGroup query={\["travel destination search listing with interactive map sidebar modern web interface","travel map exploration UI cards list map split screen","modern attraction search filters sidebar tourism website"\]} aspectRatio="5:4"/\>

## 6.1 頁面布局

我建議採用左右分割設計：

text

```text
ExplorePage
│
├── PageHeader
│
├── SearchToolbar
│   ├── SearchInput
│   ├── CityFilter
│   ├── DistrictFilter
│   └── CategoryFilter
│
└── ExploreContent
    ├── AttractionList
    │   ├── ResultCount
    │   ├── SortSelector
    │   └── AttractionCard[]
    │
    └── AttractionMap
        ├── MapMarkers
        ├── MapPopup
        └── MapControls
```

Desktop 建議：

- 左側列表 45%。
- 右側地圖 55%。
- 地圖固定在可視區域內。
- 列表獨立捲動。

## 6.2 篩選功能

需要支援：

1. 縣市。
2. 行政區。
3. 景點類別。
4. 關鍵字。
5. 是否具有有效座標。

篩選條件透過 URL Query Parameters 保存。

例如：

text

```text
/explore?city=新北市
&district=北投區
&category=nature
&keyword=溫泉
```

這樣使用者可以分享搜尋結果，也能在重新整理頁面後保留條件。

## 6.3 AttractionCard

\<box border radius="xl" padding={2} gap={2}\> \<AsyncImage query="Beitou Thermal Valley Taipei Taiwan turquoise geothermal hot spring scenery" aspectRatio="16:9" width="100%"/\> \<row align="center" justify="between"\> \*\*景點示意：地熱谷\*\* \<icon name="heart" color="secondary"/\> \</row\> \<text color="secondary" size="xs"\>台北市 · 北投區\</text\> \<text size="sm"\>顯示來自指定資料集的景點描述與分類。\</text\> \<row wrap="wrap" gap={2}\> \<badge\>自然景觀\</badge\> \<badge\>溫泉\</badge\> \</row\> \<divider color="subtle"/\> \<row justify="between"\> \<text size="xs" color="secondary"\>景點資料來源\</text\> \<text size="xs" color="success"\>資料集紀錄\</text\> \</row\> \<row gap={2}\> \<box flex="1"\> \<button block color="secondary" variant="outline" size="lg"\>查看詳情\</button\> \</box\> \<box flex="1"\> \<button block size="lg"\>加入行程\</button\> \</box\> \</row\> \</box\> \<caption color="secondary"\>以上圖片是 UI 示意，不代表資料集已包含該景點或所有欄位。\</caption\>

## 6.4 地圖功能

使用 React Leaflet + OpenStreetMap。

需要實作：

- 景點 Marker。
- Marker Popup。
- 點擊卡片時同步移動地圖。
- 點擊 Marker 時高亮景點卡片。
- 多個景點聚合。
- 地圖縮放。
- 重新定位搜尋區域。

建議使用一個共用的 `AttractionMap`，讓 Explore、Chat、Itinerary 共用。

不要每一頁各自寫一套 Leaflet。

# 七、行程規劃 `/itinerary` 詳細設計

\<AsyncImageGroup query={\["modern travel itinerary planner dashboard timeline map UI","travel trip planner drag and drop itinerary cards desktop UI","day trip itinerary schedule map split interface"\]} aspectRatio="5:4"/\>

這個頁面應該是使用者真正可以完成旅遊規劃的地方。

## 7.1 頁面配置

text

```text
ItineraryPage
│
├── ItineraryHeader
│   ├── TripName
│   ├── TravelDate
│   └── ShareButton
│
├── ItineraryToolbar
│   ├── AddAttraction
│   ├── StartLocation
│   └── GenerateSummary
│
└── MainContent
    ├── ItineraryTimeline
    │   ├── DaySection
    │   ├── ItineraryItem[]
    │   └── AddStopButton
    │
    └── ItineraryMap
        ├── RouteLine
        ├── AttractionMarkers
        └── TransportInfo
```

## 7.2 行程景點卡片

每個景點需要：

- 景點名稱。
- 景點圖片。
- 預計抵達時間。
- 預計停留時間。
- 景點之間的交通估算。
- 拖曳排序。
- 移除景點。
- 查看詳情。

## 7.3 行程互動

最重要的是支援 Drag & Drop。

例如：

text

```text
09:00  新北投捷運站
  ↓
09:15  北投公園
  ↓
10:00  北投圖書館
  ↓
11:00  地熱谷
  ↓
12:00  午餐時間
```

上述僅為示意，正式行程必須依據實際景點資料、座標與交通估算產生。

當使用者移動景點時：

1. 更新前端排序。
2. 重新計算相鄰景點的交通估算。
3. 更新地圖路線。
4. 顯示是否有不合理的移動安排。
5. 儲存新行程。

第一版先完成單日行程即可。

另外，OSRM 的道路路線估算不等於大眾運輸資訊或即時路況，介面必須清楚標示。

# 八、Agent Lab `/agent-lab` 詳細設計

這個頁面是整個專案最重要的技術展示區。

我建議不要單純模仿一般 Admin Dashboard，而是採用 Observability Platform 的設計。

\<AsyncImageGroup query={\["AI agent execution tracing dashboard dark theme workflow nodes interface","developer observability dashboard traces spans logs dark interface","LLM agent tool calling inspector dashboard interface"\]} aspectRatio="5:4"/\>

## 8.1 整體版面

text

```text
AgentLabPage
│
├── AgentLabHeader
│
├── MetricsOverview
│   ├── TotalRuns
│   ├── SuccessRate
│   ├── AvgDuration
│   ├── RetryRate
│   └── ErrorRate
│
├── TabNavigation
│   ├── Overview
│   ├── Execution Trace
│   ├── Tool Inspector
│   ├── Evaluator
│   └── Retry & Recovery
│
└── TabContent
```

## 8.2 Overview

顯示六項核心數據：

| Metric | 定義 |
| --- | --- |
| Total Runs | 總執行次數 |
| Success Rate | 執行成功比例 |
| Evaluation Pass Rate | 品質評估通過比例 |
| Average Duration | 平均執行時間 |
| Retry Rate | 重試比例 |
| Tool Success Rate | 工具成功比例 |

圖表使用 Recharts。

建議圖表：

- Agent 執行次數趨勢：Line Chart。
- 工具使用次數：Bar Chart。
- 執行狀態分布：Pie Chart。
- 執行耗時分布：Bar Chart。

數據必須從 `/api/agent/metrics` 取得。

不要用前端寫死的百分比。

## 8.3 Execution Trace

\<box border radius="xl" padding={3} gap={3}\> \<row align="center" justify="between"\> \*\*Run: 8f3a...\*\* \<badge color="success"\>Passed\</badge\> \</row\> \<text size="xs" color="secondary"\>北投景點推薦 · Execution Timeline 示意\</text\> \<list connector="solid" marker="number" gap={3}\> \<list-item\> \*\*Intent Detection\*\*

```
  <row justify="between">
    <text color="secondary" size="xs">識別旅遊需求</text>
    <text size="xs" tabularNums>120 ms</text>
  </row>
</list-item>
<list-item>
  **Agent Planning**

  <row justify="between">
    <text color="secondary" size="xs">選擇需要的工具</text>
    <text size="xs" tabularNums>250 ms</text>
  </row>
</list-item>
<list-item>
  **Tool Calling**

  <row justify="between">
    <text color="secondary" size="xs">search_attractions</text>
    <badge color="success">Success</badge>
  </row>
</list-item>
<list-item>
  **Evaluator**

  <row justify="between">
    <text color="secondary" size="xs">資料依據與格式驗證</text>
    <badge color="success">Passed</badge>
  </row>
</list-item>
<list-item>
  **Final Response**

  <text color="secondary" size="xs">產生最終回答</text>
</list-item>
```

\</list\> \<caption color="secondary"\>執行節點為展示用資料，正式頁面須由後端真實 Trace 事件產生。\</caption\> \</box\>

## 8.4 Tool Inspector

這裡需要特別重視資訊呈現。

每次 Tool Calling 應提供：

| 欄位 | 內容 |
| --- | --- |
| Tool Name | 工具名稱 |
| Input | 工具輸入參數 |
| Output | 工具回傳 |
| Duration | 執行時間 |
| Status | 成功或失敗 |
| Error | 錯誤原因 |

建議使用可展開的 Accordion。

JSON 使用語法高亮元件呈現。

另外應該提供 Copy JSON 功能。

## 8.5 Evaluator

建議將評估結果以卡片呈現：

\<box border radius="lg" padding={3} gap={3}\> \<row justify="between" align="center"\> \*\*Groundedness\*\* \<badge color="success"\>Passed\</badge\> \</row\> \<text color="secondary" size="sm"\>確認推薦內容是否有景點資料集作為依據。\</text\> \<divider color="subtle"/\> \<row justify="between" align="center"\> \*\*Tool Correctness\*\* \<badge color="success"\>Passed\</badge\> \</row\> \<text color="secondary" size="sm"\>確認工具選擇及參數是否符合任務需求。\</text\> \<divider color="subtle"/\> \<row justify="between" align="center"\> \*\*Completeness\*\* \<badge color="warning"\>Needs Review\</badge\> \</row\> \<text color="secondary" size="sm"\>確認是否完整回答使用者要求。\</text\> \</box\>

每一項評估都應該顯示：

- 評估結果。
- 實際分數（若有）。
- 評估理由。
- 失敗項目。
- 評估時間。

沒有實際分數就顯示 N/A，不應自行補成 100 分。

## 8.6 Retry & Recovery

這個區塊要能呈現 Agent 如何從失敗中恢復。

例如：

text

```text
Run #001
    │
    ▼
Tool Calling
    │
    ▼
Tool Failure
    │
    ▼
Evaluator Feedback
    │
    ▼
Retry Policy
    │
    ▼
Run #002
    │
    ▼
Evaluation Passed
    │
    ▼
Final Response
```

建議支援：

- Retry 次數。
- 失敗原因。
- Evaluator Feedback。
- 重試前後的工具參數差異。
- 恢復結果。
- 最終狀態。

這裡應展示可觀察的執行資料，而非模型隱藏的內部推理過程。

## 8.7 測試案例模式

這是我非常推薦增加的功能。

\<box border radius="lg" padding={3} gap={3}\> \*\*Agent Test Playground\*\* \<text color="secondary" size="sm"\>選擇測試案例，觀察 Agent 的執行與恢復能力。\</text\> {@body const cases = \[{id:"normal",name:"一般景點推薦",desc:"測試正常景點搜尋流程"},{id:"missing",name:"缺少地點資訊",desc:"測試必要資訊不足時的處理"},{id:"empty",name:"無搜尋結果",desc:"測試空結果處理"},{id:"failure",name:"工具執行失敗",desc:"測試錯誤處理與 Retry"},{id:"partial",name:"不完整資料",desc:"測試資料驗證及回答限制"},{id:"multi",name:"多工具混合查詢",desc:"測試多工具協作"}\]} {@body const \[selected,setSelected\] = DIL.useState("normal")} \<radio-group direction="col" value={selected} onChange={setSelected}\> {#each cases as c} \<radio value={c.id}\> \<box gap={0}\> \*\*{c.name}\*\* \<text color="secondary" size="xs"\>{c.desc}\</text\> \</box\> \</radio\> {/each} \</radio-group\> \<button block onClick={()=\>GenUI.issueNewTurn("請幫我設計 Taiwan Tourism AI Agent Lab 的測試案例："+cases.find(c=\>c.id===selected).name+"。請提供前後端實作規格及驗收條件。")}\>查看測試案例實作規格\</button\> \</box\>

正式產品中，這個測試功能應呼叫獨立的測試 API，例如 `/api/v1/agent/test-runs`，並且使用受控的測試環境，不應讓前端自行假造失敗事件。

# 九、前端狀態管理

這是整個前端能否長期維護的關鍵。

我建議採取：

**TanStack Query 管理 Server State，Zustand 管理 Client State。**

不要把所有 API 資料都塞進 Zustand。

## 9.1 Zustand

負責：

| Store | 負責資料 |
| --- | --- |
| `useChatStore` | 目前對話 UI 狀態 |
| `useFavoriteStore` | 收藏景點 ID |
| `useItineraryStore` | 行程景點與順序 |
| `useUIStore` | Sidebar、Modal、Theme |

## 9.2 TanStack Query

負責：

- 景點列表。
- 景點詳細資料。
- 天氣資料。
- Agent Metrics。
- Agent Run List。
- Tool Execution Details。

例如：

typescript

```typescript
export const attractionKeys = {
  all: ["attractions"] as const,

  list: (filters: AttractionFilters) =>
    ["attractions", "list", filters] as const,

  detail: (id: string) =>
    ["attractions", "detail", id] as const,
};
```

如此一來，搜尋條件改變時，TanStack Query 可以自動管理快取。

## 9.3 LocalStorage 保存

第一版建議保存：

text

```text
LocalStorage
│
├── taiwan-ai-favorites
├── taiwan-ai-itinerary
└── taiwan-ai-ui-preferences
```

注意：LocalStorage 只能作為前端便利性保存方式。

正式的 Agent Run、工具紀錄及敏感對話資料，仍由後端負責管理。

# 十、前端 API 串接設計

建議建立統一的 API Client。

typescript

```typescript
const API_BASE_URL =
  import.meta.env.VITE_API_BASE_URL || "/api";

export async function apiFetch<T>(
  path: string,
  options?: RequestInit
): Promise<T> {
  const response = await fetch(
    `${API_BASE_URL}${path}`,
    options
  );

  if (!response.ok) {
    throw new Error(
      `API Error: ${response.status}`
    );
  }

  return response.json() as Promise<T>;
}
```

正式版本還要補上：

- Timeout。
- AbortController。
- 錯誤格式解析。
- Zod Schema Validation。
- 401 / 403 / 429 / 500 的處理。
- 請求追蹤 ID。

## API 與前端頁面的對應

統一對接後端 `/api/v1` 介面（若同時保留 `/api` 相容路由，應以 `/api/v1` 為主契約；後端回傳之 snake_case 欄位如 `attraction_ids`、`conversation_id`、`run_id` 應於 Service / Mapper 層轉為前端 camelCase 型別）：

| 頁面 | API |
| --- | --- |
| Home | `GET /api/v1/attractions` |
| Chat | `POST /api/v1/chat/stream`、`GET /api/v1/conversations` |
| Explore | `GET /api/v1/attractions`、`GET /api/v1/attractions/filters` |
| Attraction Detail | `GET /api/v1/attractions/{id}` |
| Weather | `GET /api/v1/weather` |
| Transport | `POST /api/v1/transport/route` |
| Itinerary | `GET/POST /api/v1/itineraries`、`PATCH /api/v1/itineraries/{id}/items/reorder` |
| Favorites | `GET/POST /api/v1/favorites`、`DELETE /api/v1/favorites/{attraction_id}` |
| Agent Overview | `GET /api/v1/agent/metrics` |
| Agent Runs / Trace / Tools | `GET /api/v1/agent/runs`、`GET /api/v1/agent/runs/{id}`、`GET /api/v1/agent/runs/{id}/traces` |

建議 API Response 統一採用 JSON Schema，並將 API 型別定義放在 `types/` 中。

# 十一、前端完整目錄結構

這是我建議正式採用的版本：

text

```text
frontend/
│
├── public/
│   ├── images/
│   ├── icons/
│   └── logo.svg
│
├── src/
│   │
│   ├── app/
│   │   ├── App.tsx
│   │   ├── router.tsx
│   │   ├── providers.tsx
│   │   └── queryClient.ts
│   │
│   ├── layouts/
│   │   ├── MainLayout.tsx
│   │   ├── ChatLayout.tsx
│   │   └── AgentLabLayout.tsx
│   │
│   ├── pages/
│   │   ├── HomePage.tsx
│   │   ├── ChatPage.tsx
│   │   ├── ExplorePage.tsx
│   │   ├── AttractionDetailPage.tsx
│   │   ├── ItineraryPage.tsx
│   │   ├── AgentLabPage.tsx
│   │   ├── AboutPage.tsx
│   │   └── NotFoundPage.tsx
│   │
│   ├── components/
│   │   ├── ui/
│   │   ├── navigation/
│   │   ├── common/
│   │   └── feedback/
│   │
│   ├── features/
│   │   │
│   │   ├── chat/
│   │   │   ├── components/
│   │   │   ├── cards/
│   │   │   ├── hooks/
│   │   │   ├── services/
│   │   │   └── types.ts
│   │   │
│   │   ├── attractions/
│   │   │   ├── components/
│   │   │   ├── hooks/
│   │   │   ├── services/
│   │   │   └── types.ts
│   │   │
│   │   ├── maps/
│   │   │   ├── AttractionMap.tsx
│   │   │   ├── MapMarker.tsx
│   │   │   ├── MapPopup.tsx
│   │   │   └── RouteLayer.tsx
│   │   │
│   │   ├── itinerary/
│   │   │   ├── components/
│   │   │   ├── hooks/
│   │   │   └── types.ts
│   │   │
│   │   └── agent-lab/
│   │       ├── overview/
│   │       ├── traces/
│   │       ├── tools/
│   │       ├── evaluator/
│   │       ├── recovery/
│   │       └── types.ts
│   │
│   ├── stores/
│   │   ├── chatStore.ts
│   │   ├── favoriteStore.ts
│   │   ├── itineraryStore.ts
│   │   └── uiStore.ts
│   │
│   ├── services/
│   │   ├── apiClient.ts
│   │   └── streamClient.ts
│   │
│   ├── hooks/
│   │
│   ├── types/
│   │   ├── api.ts
│   │   ├── attraction.ts
│   │   ├── weather.ts
│   │   └── transport.ts
│   │
│   ├── lib/
│   │   ├── utils.ts
│   │   ├── constants.ts
│   │   └── validators.ts
│   │
│   ├── styles/
│   │   ├── globals.css
│   │   └── theme.css
│   │
│   └── main.tsx
│
├── .env.example
├── package.json
├── tsconfig.json
├── vite.config.ts
└── README.md
```

# 十二、前端開發階段與優先順序

我建議不要六個頁面同時開發，而是依照使用者操作流程完成。

\<list connector="solid" marker="number" gap={3}\> \<list-item\> \*\*Phase 1 — Frontend Foundation\*\*

```
<badge color="success">最高優先</badge>

- 初始化 React + Vite + TypeScript。
- 安裝 Tailwind CSS、shadcn/ui。
- 建立 Router。
- 建立 MainLayout。
- 建立共用 UI 元件。
- 設定 API Client。
- 設定 Zustand 和 TanStack Query。

預估 2–3 天。
```

\</list-item\> \<list-item\> \*\*Phase 2 — AI Chat\*\*

```
- Chat Layout。
- 對話列表。
- 訊息元件。
- SSE Streaming。
- Agent Progress。
- 景點推薦卡片。
- 天氣及交通卡片。

預估 3–5 天。
```

\</list-item\> \<list-item\> \*\*Phase 3 — Explore\*\*

```
- 景點搜尋。
- 縣市及行政區篩選。
- 景點卡片。
- 景點詳情。
- Leaflet 地圖。
- 地圖與列表互動。

預估 3–4 天。
```

\</list-item\> \<list-item\> \*\*Phase 4 — Itinerary\*\*

```
- 收藏功能。
- 行程新增及刪除。
- Drag & Drop。
- 交通估算。
- 地圖路線。
- LocalStorage 保存。

預估 3–4 天。
```

\</list-item\> \<list-item\> \*\*Phase 5 — Agent Lab\*\*

```
- Overview Metrics。
- Execution Trace。
- Tool Inspector。
- Evaluator。
- Retry & Recovery。
- 測試案例展示。

預估 4–5 天。
```

\</list-item\> \<list-item\> \*\*Phase 6 — Optimization & Deployment\*\*

```
- RWD。
- API 錯誤處理。
- Loading / Empty / Error State。
- 前端效能。
- Accessibility。
- Docker 部署測試。

預估 2–3 天。
```

\</list-item\> \</list\>

\<box border radius="lg" padding={3} gap={2}\> \*\*前端預估開發時間\*\*

\<title size="2xl" color="success" tabularNums\>17–24 天\</title\> \<text color="secondary" size="xs"\>以一位熟悉 React 的開發者、後端 API 已有明確契約為前提，不含大幅修改後端的時間。\</text\> \</box\>

# 十三、前端品質驗收標準

完成後，我會用以下標準驗收。

| 分類 | 驗收條件 |
| --- | --- |
| UI | 六個頁面正常顯示 |
| RWD | 手機、平板、桌面正常 |
| Router | URL 可直接進入 |
| Chat | 多輪對話正常 |
| Streaming | SSE 可持續更新 |
| Chat Cards | 正確呈現結構化資料 |
| Explore | 篩選與搜尋正常 |
| Map | Marker 與卡片同步 |
| Favorites | 新增、刪除、保存正常 |
| Itinerary | 新增、排序、刪除正常 |
| Agent Lab | 顯示真實執行資料 |
| Error Handling | API 錯誤有清楚提示 |
| Loading | 有 Skeleton 或 Loading State |
| Security | 不暴露 API Key |
| Performance | 不必要的重新渲染受到控制 |

測試方面建議：

- Vitest：單元測試。
- React Testing Library：元件測試。
- Playwright：完整使用流程測試。

---

# 十四、我最推薦的實際開發順序

雖然我們規劃了六個頁面，但真正開始寫程式時，我會優先完成以下五個核心元件。

\<grid columns={2} gap={3}\> \<grid-item\> \<AsyncImage query="modern travel AI chatbot interface clean white green" aspectRatio="16:9" width="100%"/\> \*\*1. ChatInterface\*\*

```
<text color="secondary" size="xs">AI 對話與 SSE 串流</text>
```

\</grid-item\> \<grid-item\> \<AsyncImage query="travel destination search listing map interface" aspectRatio="16:9" width="100%"/\> \*\*2. AttractionExplorer\*\*

```
<text color="secondary" size="xs">景點搜尋與地圖</text>
```

\</grid-item\> \<grid-item\> \<AsyncImage query="travel itinerary planner timeline map web dashboard" aspectRatio="16:9" width="100%"/\> \*\*3. ItineraryPlanner\*\*

```
<text color="secondary" size="xs">行程管理與排序</text>
```

\</grid-item\> \<grid-item\> \<AsyncImage query="dark agent tracing dashboard workflow visualization" aspectRatio="16:9" width="100%"/\> \*\*4. AgentTraceViewer\*\*

```
<text color="secondary" size="xs">Agent 執行追蹤</text>
```

\</grid-item\> \<grid-item\> \<AsyncImage query="modern tourism website homepage scenic travel hero UI" aspectRatio="16:9" width="100%"/\> \*\*5. HomeDashboard\*\*

```
<text color="secondary" size="xs">首頁與產品入口</text>
```

\</grid-item\> \</grid\>

這五個元件完成後，就已經具備產品的主要功能骨架。

我會特別強調一個原則：

**不要先把所有頁面做漂亮，再來串接後端。**

正確的開發方式應該是：

1. 先建立 API Type。
2. 完成一個元件。
3. 串接真實 API。
4. 驗證資料呈現。
5. 補上 Loading、Empty、Error。
6. 完成互動。
7. 再進入下一個功能。

這樣才能避免最後出現 UI 很完整，但資料無法正確呈現的問題。

# 十五、建議的第一個開發任務

我建議正式進入程式碼開發時，第一個里程碑設定為：

\<box border radius="xl" padding={3} gap={3}\> \<badge color="success"\>Milestone 01\</badge\> \<title size="xl"\>建立 React Frontend Foundation\</title\> \*\*目標：完成可啟動、可路由、可連接 FastAPI 的前端基礎架構。\*\*

任務清單：

- [ ]建立 `frontend/`。
- [ ]初始化 Vite + React + TypeScript。
- [ ]安裝 Tailwind CSS。
- [ ]設定 shadcn/ui。
- [ ]安裝 React Router。
- [ ]安裝 Zustand。
- [ ]安裝 TanStack Query。
- [ ]建立共用 API Client。
- [ ]建立 MainLayout。
- [ ]建立六個頁面路由。
- [ ]建立 Navbar 與 Sidebar。
- [ ]完成基本 RWD。
- [ ]成功呼叫 `/api/health`。 \<divider color="subtle"/\> **完成條件**

React 前端能夠正常啟動，六個路由可以切換，並成功連接 FastAPI Health Check。 \</box\>

**我的建議是先不要一次生成整個前端專案。** 先完成 Foundation，再按照 Chat → Explore → Itinerary → Agent Lab → Home 的順序逐步開發。這樣更容易讓 AI Coding Agent 理解既有程式碼、遵循統一架構，也更容易除錯。

下一步可以直接進入 **Phase 1：React + Vite + TypeScript 前端基礎架構的完整實作**，包括初始化指令、套件安裝、設定檔、目錄建立、Layout、Router，以及第一個 FastAPI API 串接。