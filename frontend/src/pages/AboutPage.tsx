import { Link } from "react-router-dom";

export default function AboutPage() {
  return (
    <div className="max-w-4xl mx-auto px-4 sm:px-6 lg:px-8 py-12">
      <h1 className="text-3xl font-bold text-[#27332F] mb-8">關於本作品</h1>
      <Link
        to="/agent-lab"
        className="mb-8 inline-flex rounded-lg bg-[#183F35] px-4 py-2 text-sm font-medium text-white hover:bg-[#27594D]"
      >
        前往 Agent Lab：執行案例並檢視流程
      </Link>

      <section className="mb-12">
        <h2 className="text-xl font-bold text-[#27332F] mb-4">作品定位：要解決什麼問題</h2>
        <p className="text-[#6B7280] leading-relaxed mb-4">
          這是一個「景點資訊 × Agent Harness」的面試展示作品。它想回答的不是「一個旅遊網站能做什麼」，而是：
        </p>
        <ul className="list-disc pl-6 text-[#6B7280] space-y-2 leading-relaxed">
          <li>
            景點推薦 Agent 如何取得<strong>可追溯的資料</strong>，並提供可檢視的資料依據？
          </li>
          <li>
            Agent 如何<strong>檢查回答品質</strong>，在資料不足、工具失敗或不確定時<strong>重試或拒答</strong>，而非亂編？
          </li>
          <li>
            整個流程是否<strong>可控、可驗證、可恢復</strong>（Harness Engineering）？
          </li>
        </ul>
        <p className="text-[#6B7280] leading-relaxed mt-4">
          景點資料只是載體；面試重點在於 Agent 控制、評估與恢復能力。住宿、餐飲、天氣、交通等延伸功能見頁面下方「延伸能力」。
        </p>
      </section>

      <section className="mb-12">
        <h2 className="text-xl font-bold text-[#27332F] mb-4">Harness 流程：從問題到答案</h2>
        <p className="text-[#6B7280] leading-relaxed mb-6 text-sm">
          使用者提問後，Agent 不直接產出答案，而是經過可追蹤的控制流程：
        </p>
        <div className="flex flex-col sm:flex-row sm:flex-wrap gap-3 items-center text-[#6B7280] text-sm font-mono mb-6">
          <span className="text-[#27332F] font-bold">使用者問題</span>
          <span>→</span>
          <span className="text-[#27332F] font-bold">語言／意圖判斷</span>
          <span>→</span>
          <span className="text-[#27332F] font-bold">輸入安全檢查</span>
          <span>→</span>
          <span className="text-[#27332F] font-bold">Agent／工具／RAG</span>
          <span>→</span>
          <span className="text-[#27332F] font-bold">輸出安全檢查</span>
          <span>→</span>
          <span className="text-[#27332F] font-bold">評估（Evaluator）</span>
          <span>→</span>
          <span className="text-[#27332F] font-bold">通過／重試／Fallback</span>
        </div>
        <ul className="list-disc pl-6 text-[#6B7280] space-y-2 leading-relaxed">
          <li>
            <strong>語言／意圖判斷：</strong>辨識查詢語言與任務類型，決定後續處理路徑。
          </li>
          <li>
            <strong>景點搜尋／RAG：</strong>依查詢選擇結構化景點工具或語意知識搜尋；Agent Lab 可檢視實際呼叫的工具與結果。
          </li>
          <li>
            <strong>安全檢查：</strong>輸入與輸出均經安全護欄；Prompt Injection 偵測可結合規則、向量相似度與 LLM Judge，檢查器異常時採保守處理。
          </li>
          <li>
            <strong>評估：</strong>以確定性檢查為基礎，LLM-as-a-Judge 可選擇性啟用，檢查回答品質與證據支持。
          </li>
          <li>
            <strong>通過／重試／Fallback：</strong>評估未通過時依錯誤類型與重試上限決定是否重試；安全攔截不走一般重試，達限制時進入受控的結束或備援處理。
          </li>
        </ul>
      </section>

      <section className="mb-12">
        <h2 className="text-xl font-bold text-[#27332F] mb-4">景點資料案例：資料長什麼樣、怎麼檢索</h2>
        <ul className="list-disc pl-6 text-[#6B7280] space-y-2 leading-relaxed">
          <li>
            <strong>來源與涵蓋：</strong>以專案目前匯入的結構化景點資料為例；實際筆數、縣市涵蓋與來源依資料集內容及更新狀態為準，不宣稱完整涵蓋全台。
          </li>
          <li>
            <strong>分類：</strong>sightseeing、activity、nature、service、accommodation、food。
          </li>
          <li>
            <strong>欄位：</strong>依來源提供名稱、城市、區域、類別、標籤、描述、地址、經緯度、家庭友善、室內/室外、收費、服務時間、電話、網址或圖片等資訊。
          </li>
          <li>
            <strong>檢索方式：</strong>依查詢內容使用結構化欄位篩選或 ChromaDB + sentence-transformers 語意搜尋；實際使用方式以 Agent 選擇的工具為準。
          </li>
          <li>
            <strong>可追溯性：</strong>景點工具結果可包含 source 與 source_url 等來源欄位，可在 Agent Lab 的工具輸出中檢視；回答是否逐筆顯示引用，依目前回答格式而定。
          </li>
        </ul>
      </section>

      <section className="mb-12">
        <h2 className="text-xl font-bold text-[#27332F] mb-4">延伸能力（簡述）</h2>
        <p className="text-[#6B7280] leading-relaxed">
          除景點外，作品尚支援住宿、餐飲、活動、天氣（Open-Meteo）與開車路線（OSRM + OpenStreetMap）查詢，這些在本作品中屬延伸功能，不在此頁逐項展開。
        </p>
      </section>

      <section className="mb-12">
        <h2 className="text-xl font-bold text-[#27332F] mb-4">技術架構</h2>
        <div className="grid md:grid-cols-2 gap-6">
          <div className="card p-4 border border-[#DCE3DD] rounded bg-[#F7F8F5]">
            <h3 className="font-semibold text-[#27332F] mb-2">後端</h3>
            <ul className="text-sm text-[#6B7280] space-y-1">
              <li>Python 3.11+ + FastAPI</li>
              <li>LangGraph（Agent 工作流 / Harness 控制）</li>
              <li>LangChain Core、Pydantic（資料驗證）</li>
              <li>ChromaDB + sentence-transformers（向量檢索）</li>
            </ul>
          </div>
          <div className="card p-4 border border-[#DCE3DD] rounded bg-[#F7F8F5]">
            <h3 className="font-semibold text-[#27332F] mb-2">前端</h3>
            <ul className="text-sm text-[#6B7280] space-y-1">
              <li>React 18 + Vite + TypeScript</li>
              <li>Tailwind CSS</li>
              <li>TanStack React Query v5、Zustand</li>
              <li>Leaflet + OpenStreetMap（地圖）</li>
            </ul>
          </div>
        </div>
      </section>

      <section>
        <h2 className="text-xl font-bold text-[#27332F] mb-4">頁面與路徑</h2>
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
              <td className="px-4 py-2">自然語言問答、景點推薦</td>
            </tr>
            <tr>
              <td className="px-4 py-2">Agent Lab</td>
              <td className="px-4 py-2 font-mono text-xs">/agent-lab</td>
              <td className="px-4 py-2">Tool Calling、Evaluator、Retry、Tracing（Harness 核心展示區）</td>
            </tr>
            <tr>
              <td className="px-4 py-2">作品說明</td>
              <td className="px-4 py-2 font-mono text-xs">/about</td>
              <td className="px-4 py-2">作品定位、Harness 流程、景點資料、技術架構</td>
            </tr>
          </tbody>
        </table>
      </section>
    </div>
  );
}
