import { Link } from "react-router-dom";

export default function AboutPage() {
  return (
    <div className="max-w-4xl mx-auto px-4 sm:px-6 lg:px-8 py-12">
      <h1 className="text-3xl font-bold text-[#27332F] mb-8">關於本專案</h1>
      <Link
        to="/agent-lab"
        className="mb-8 inline-flex rounded-lg bg-[#183F35] px-4 py-2 text-sm font-medium text-white hover:bg-[#27594D]"
      >
        前往 Agent Lab：執行案例並檢視流程
      </Link>

      <section className="mb-12">
        <h2 className="text-xl font-bold text-[#27332F] mb-4">專案定位</h2>
        <p className="text-[#6B7280] leading-relaxed mb-4">
          這是一個「Agent Harness」設計專案，以「台北市觀光」為示範領域。重點不在於旅遊資訊本身，而在於：
        </p>
        <ul className="list-disc pl-6 text-[#6B7280] space-y-2 leading-relaxed mb-4">
          <li>Agent 如何取得<strong>可追溯的資料</strong>並提供資料依據？</li>
          <li>Agent 如何在資料不足、工具失敗時<strong>重試或拒答</strong>，而非亂編？</li>
          <li>整個流程是否<strong>可控、可驗證、可恢復</strong>？</li>
        </ul>
        <p className="text-[#6B7280] leading-relaxed">
          景點資料只是載體；重點在於 Agent 控制、評估與恢復能力。服務範圍僅限台北市。
        </p>
      </section>

      <section className="mb-12">
        <h2 className="text-xl font-bold text-[#27332F] mb-4">Harness 執行流程</h2>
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
          <li><strong>RAG 語意補充：</strong>語意模糊查詢（室內/雨天/適合/推薦等）時自動補充向量檢索結果，與規則式工具分派並行。</li>
          <li><strong>評估：</strong>確定性檢查為基礎，可選 LLM-as-a-Judge。</li>
          <li><strong>通過／重試／Fallback：</strong>評估未通過則依錯誤類型與重試上限決定；安全攔截不重試。</li>
        </ul>
      </section>

      <section className="mb-12">
        <h2 className="text-xl font-bold text-[#27332F] mb-4">支援功能</h2>
        <ul className="list-disc pl-6 text-[#6B7280] space-y-2 leading-relaxed mb-4">
          <li><strong>天氣查詢：</strong>台北市即時天氣與未來 7 天預報（溫度、降雨機率、天氣狀況）。</li>
          <li><strong>景點推薦：</strong>台北市景點搜尋，依行政區、類別與語意條件過濾，支援 RAG 語意檢索補充。</li>
          <li><strong>天氣＋景點組合查詢：</strong>同時查詢天氣與景點，Agent 自動協調兩項工具。</li>
        </ul>
      </section>

      <section className="mb-12">
        <h2 className="text-xl font-bold text-[#27332F] mb-4">資料來源與分類標準</h2>
        <ul className="list-disc pl-6 text-[#6B7280] space-y-2 leading-relaxed mb-4">
          <li>
            <strong>景點資料：</strong>政府資料開放平台「景點 - 觀光資訊資料庫」（交通部觀光署開放資料），資料集頁面：{" "}
            <a
              href="https://data.gov.tw/dataset/7777"
              target="_blank"
              rel="noopener noreferrer"
              className="text-[#183F35] underline"
            >
              https://data.gov.tw/dataset/7777
            </a>
            。本專案僅使用台北市景點資料，共 377 筆。
          </li>
          <li>
            <strong>分類標準：</strong>交通部觀光署「觀光資料標準 V2.1」（民國 114 年 11 月），原始 PDF：{" "}
            <a
              href="https://media.taiwan.net.tw/Upload/%E8%A7%80%E5%85%89%E8%B3%87%E6%96%99%E6%A8%99%E6%BA%96V2.1.pdf"
              target="_blank"
              rel="noopener noreferrer"
              className="text-[#183F35] underline"
            >
              觀光資料標準 V2.1.pdf
            </a>
            ，本專案已轉換為 Markdown：`data/standard.md`。
          </li>
          <li>
            <strong>分類依據：</strong>「景點類型代碼 (AttractionClassEnum)」共 23 類，包含文化類、生態類、文化資產類、宗教廟宇類、藝術類、商圈商店類、國家公園類、國家風景區類、休閒農業類、溫泉類、自然風景類、遊憩類、體育健身類、觀光工廠類、都會公園類、森林遊樂區類、平地森林園區類、國家自然公園類、公園綠地類、觀光遊樂業類、原住民文化類、客家文化類、交通場站類。
          </li>
        </ul>
        <p className="text-[#6B7280] leading-relaxed">
          資料分布：文化類 259 筆 (68.7%)、生態類 84 筆 (22.3%)、遊憩類 18 筆 (4.8%)、商圈商店類 7 筆 (1.9%)、自然風景類 3 筆 (0.8%)、藝術類/藝文場館類 各 2 筆 (0.5%)、宗教廟宇類 1 筆 (0.3%)。室內場館資料有限，「雨天室內景點」類查詢可能因資料不足而回傳 0 筆，此為資料邊界，非系統錯誤。
        </p>
      </section>

      <section className="mb-12">
        <h2 className="text-xl font-bold text-[#27332F] mb-4">專案限制</h2>
        <p className="text-[#6B7280] leading-relaxed mb-4">
          為確保回答可驗證且不編造資料，本 Agent 明確不支援以下功能：
        </p>
        <ul className="list-disc pl-6 text-[#6B7280] space-y-2 leading-relaxed mb-4">
          <li><strong>服務範圍限於台北市：</strong>非台北市的查詢會禮貌拒絕。</li>
          <li><strong>交通路線查詢：</strong>不支援開車/步行/騎車路線與交通時間查詢。</li>
          <li><strong>多日行程規劃：</strong>不提供 Day 1 / Day 2 等多天排程，僅支援單次查詢。</li>
          <li><strong>多站點路線：</strong>不支援多個景點串聯或路線規劃。</li>
          <li><strong>即時房價與預訂：</strong>住宿與餐廳為靜態資料集，無即時房態與訂位。</li>
          <li><strong>即時營業狀態：</strong>不提供餐廳、景點目前是否營業。</li>
          <li><strong>超過 7 天天氣：</strong>天氣預報上限為 7 天。</li>
          <li><strong>大眾運輸時刻表：</strong>不支援公車、火車時刻。</li>
        </ul>
        <p className="text-[#6B7280] leading-relaxed">
          若使用者詢問上述不支援功能，Agent 會誠實拒答並說明可支援的單項查詢範圍。
        </p>
      </section>
    </div>
  );
}
