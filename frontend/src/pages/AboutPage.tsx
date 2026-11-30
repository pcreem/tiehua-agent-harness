export default function AboutPage() {
  return (
    <div className="max-w-4xl mx-auto px-4 sm:px-6 lg:px-8 py-12">
      <h1 className="text-3xl font-bold text-[#27332F] mb-8">關於本專案</h1>

      <section className="mb-12">
        <h2 className="text-xl font-bold text-[#27332F] mb-4">產品定位</h2>
        <p className="text-[#6B7280] leading-relaxed mb-4">
          <strong>Taiwan Tourism AI Agent</strong> 是一個結合「AI 旅遊探索 × 智慧行程規劃 × Agent Harness 技術展示」的平台。
        </p>
        <p className="text-[#6B7280] leading-relaxed">
          一般使用者可以將其當作好用的台灣旅遊網站；技術愛好者與評審則可以進入
          <strong>Agent Lab</strong> 區域，觀察 Agent 如何選擇工具、執行任務、驗證答案、失敗重試及狀態恢復。
        </p>
      </section>

      <section className="mb-12">
        <h2 className="text-xl font-bold text-[#27332F] mb-4">核心功能</h2>
        <ul className="list-disc pl-6 text-[#6B7280] space-y-2">
          <li>多輪對話記憶：跨輪延續城市與景點實體，支援條件追問（例如「宜蘭」→「家庭景點」→「下雨天」）</li>
          <li>三種角色切換：在地導遊（親切口語）、專業客服（結構化正式）、文化專家（文化解說深度），工具呼叫與資料正確性保持一致</li>
          <li>語義模糊搜尋：關鍵字規則優先，未匹配時自動啟動向量檢索（ChromaDB + sentence-transformers）作為後備</li>
          <li>條件篩選：依城市、價格區間、星等、類別、日期等欄位篩選景點、住宿、餐廳、活動</li>
          <li>開車路線：兩地間里程與預估行駛時間（OSRM + OpenStreetMap）</li>
          <li>天氣預報：即時天氣與未來 7 天預報（溫度、降雨機率、天氣狀況）</li>
        </ul>
      </section>

      <section className="mb-12">
        <h2 className="text-xl font-bold text-[#27332F] mb-4">資料來源</h2>
        <ul className="list-disc pl-6 text-[#6B7280] space-y-2">
          <li>景點資料：交通部觀光署開放資料，共 6,312 筆景點（全台 22 個縣市）</li>
          <li>住宿資料：台灣觀光局 Hotel-json，共 15,700 筆飯店/民宿（含價格、星等、地址、電話、經緯度）</li>
          <li>餐飲資料：台灣觀光局 Restaurant-json，共 4,650 筆餐廳/小吃（含菜色類別、地址、電話、經緯度）</li>
          <li>活動資料：台灣觀光局 Event-json，共 1,211 筆節慶/活動（含日期、地點、費用、經緯度）</li>
          <li>天氣資料：Open-Meteo API（免費，無需註冊），支援即時天氣與未來 7 天預報</li>
          <li>交通路線：OSRM 公開伺服器（免費，無需 API Key）</li>
          <li>地圖底圖：OpenStreetMap（Leaflet）</li>
          <li>向量檢索：ChromaDB + sentence-transformers（用於景點語義搜尋與 Prompt Injection 向量預篩）</li>
        </ul>
      </section>

      <section className="mb-12">
        <h2 className="text-xl font-bold text-[#27332F] mb-4">安全防護</h2>
        <ul className="list-disc pl-6 text-[#6B7280] space-y-2">
          <li>輸入端安全防護：Prompt Injection 偵測於 Agent 處理前執行，fail-closed（保守攔截）</li>
          <li>Prompt Injection 偵測：regex 關鍵字匹配（三層模式，涵蓋中英文變體，新增資料編造與驗證繞過規則）</li>
          <li>向量相似度預篩：與已知注入樣本庫做 cosine similarity 比對，高相似度直接攔截</li>
          <li>LLM-as-a-Judge 二次確認：向量不確定區間交由 LLM 判斷，減少誤正攔截正常教育性查詢</li>
          <li>多層防禦順序：regex → 向量相似度 → LLM Judge，失敗則 fail-closed（保守攔截）</li>
          <li>能力邊界誠實拒絕：多日行程、多站點路線、即時房價、預訂、總預算等超出範圍需求會明確說明限制</li>
        </ul>
      </section>

      <section className="mb-12">
        <h2 className="text-xl font-bold text-[#27332F] mb-4">技術架構</h2>
        <div className="grid md:grid-cols-2 gap-6">
          <div className="card p-4">
            <h3 className="font-semibold text-[#27332F] mb-2">後端</h3>
            <ul className="text-sm text-[#6B7280] space-y-1">
              <li>Python 3.14 + FastAPI</li>
              <li>LangGraph（Agent 工作流）</li>
              <li>LangChain Core</li>
              <li>Pydantic（資料驗證）</li>
              <li>ChromaDB + sentence-transformers（向量檢索）</li>
            </ul>
          </div>
          <div className="card p-4">
            <h3 className="font-semibold text-[#27332F] mb-2">前端</h3>
            <ul className="text-sm text-[#6B7280] space-y-1">
              <li>React 18 + Vite + TypeScript</li>
              <li>Tailwind CSS</li>
              <li>TanStack React Query v5（伺服器狀態快取）</li>
              <li>Leaflet + OpenStreetMap（地圖）</li>
              <li>Zustand（用戶端狀態管理）</li>
            </ul>
          </div>
        </div>
      </section>

      <section>
        <h2 className="text-xl font-bold text-[#27332F] mb-4">四個主要區域</h2>
        <table className="w-full text-left border-collapse border border-[#DCE3DD]">
          <thead>
            <tr className="bg-[#F7F8F5] border-b border-[#DCE3DD]">
              <th className="px-4 py-2 font-medium text-[#6B7280]">頁面</th>
              <th className="px-4 py-2 font-mono text-xs">路徑</th>
              <th className="px-4 py-2 font-medium text-[#6B7280]">主要用途</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-[#DCE3DD]">
            <tr>
              <td className="px-4 py-2">首頁</td>
              <td className="px-4 py-2 font-mono text-xs">/</td>
              <td className="px-4 py-2">產品介紹、快速開始</td>
            </tr>
            <tr>
              <td className="px-4 py-2">AI 助理</td>
              <td className="px-4 py-2 font-mono text-xs">/chat</td>
              <td className="px-4 py-2">自然語言問答、景點、住宿、餐飲、活動、天氣、交通</td>
            </tr>
            <tr>
              <td className="px-4 py-2">Agent Lab</td>
              <td className="px-4 py-2 font-mono text-xs">/agent-lab</td>
              <td className="px-4 py-2">Tool Calling、Evaluator、Retry、Tracing</td>
            </tr>
            <tr>
              <td className="px-4 py-2">專案介紹</td>
              <td className="px-4 py-2 font-mono text-xs">/about</td>
              <td className="px-4 py-2">架構、資料來源、技術說明、安全防護</td>
            </tr>
          </tbody>
        </table>
      </section>
    </div>
  );
}
