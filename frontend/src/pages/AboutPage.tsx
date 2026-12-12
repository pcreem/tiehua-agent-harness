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
        <h2 className="text-xl font-bold text-[#27332F] mb-4">作品定位</h2>
        <p className="text-[#6B7280] leading-relaxed mb-4">
          這是一個「Agent Harness」設計作品。重點不在於旅遊資訊，而在於：
        </p>
        <ul className="list-disc pl-6 text-[#6B7280] space-y-2 leading-relaxed mb-4">
          <li>Agent 如何取得<strong>可追溯的資料</strong>並提供資料依據？</li>
          <li>Agent 如何在資料不足、工具失敗時<strong>重試或拒答</strong>，而非亂編？</li>
          <li>整個流程是否<strong>可控、可驗證、可恢復</strong>？</li>
        </ul>
        <p className="text-[#6B7280] leading-relaxed">
          景點資料只是載體；重點在於 Agent 控制、評估與恢復能力。
        </p>
      </section>

      <section className="mb-12">
        <h2 className="text-xl font-bold text-[#27332F] mb-4">Harness 流程</h2>
        <div className="flex flex-col sm:flex-row sm:flex-wrap gap-2 items-center text-[#6B7280] text-sm font-mono mb-6">
          <span className="text-[#27332F] font-bold">使用者問題</span>
          <span>→</span>
          <span className="text-[#27332F] font-bold">語言／意圖判斷</span>
          <span>→</span>
          <span className="text-[#27332F] font-bold">輸入安全檢查 (Harness 單一入口)</span>
          <span>→</span>
          <span className="text-[#27332F] font-bold">Agent／工具／RAG</span>
          <span>→</span>
          <span className="text-[#27332F] font-bold">輸出安全檢查</span>
          <span>→</span>
          <span className="text-[#27332F] font-bold">評估</span>
          <span>→</span>
          <span className="text-[#27332F] font-bold">通過／重試／Fallback</span>
        </div>
        <ul className="list-disc pl-6 text-[#6B7280] space-y-2 leading-relaxed">
          <li><strong>語言／意圖判斷：</strong>辨識查詢語言與任務類型；輸出語言強制與查詢一致。</li>
          <li><strong>安全檢查：</strong>輸入與輸出均經護欄，Prompt Injection 規則 + 向量相似度，異常時保守處理；由 Harness 層統一負責，避免重複檢查。</li>
          <li><strong>RAG 語意補充：</strong>語意模糊查詢（室內/雨天/適合/推薦等）時自動補充向量檢索結果。</li>
          <li><strong>評估：</strong>確定性檢查為基礎，可選 LLM-as-a-Judge。</li>
          <li><strong>通過／重試／Fallback：</strong>評估未通過則依錯誤類型與重試上限決定；安全攔截不重試。</li>
        </ul>
      </section>

      <section className="mb-12">
        <h2 className="text-xl font-bold text-[#27332F] mb-4">技術架構</h2>
        <div className="grid md:grid-cols-2 gap-6">
          <div className="card p-4 border border-[#DCE3DD] rounded bg-[#F7F8F5]">
            <h3 className="font-semibold text-[#27332F] mb-2">後端</h3>
            <ul className="text-sm text-[#6B7280] space-y-1">
              <li>Python 3.11+ + FastAPI</li>
              <li>LangGraph（Agent 工作流 / Harness 控制）</li>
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

      <section className="mb-12">
        <h2 className="text-xl font-bold text-[#27332F] mb-4">延伸能力</h2>
        <p className="text-[#6B7280] leading-relaxed">
          除景點外，尚支援住宿、餐飲、天氣（Open-Meteo）與開車路線（OSRM）查詢，屬延伸功能。
        </p>
      </section>
    </div>
  );
}
