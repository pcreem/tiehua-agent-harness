import { Link } from "react-router-dom";
import { MapPin, Zap, Activity } from "lucide-react";

const quickSpots = [
  { name: "北投溫泉區", region: "北部", desc: "日據時代溫泉文化，親子適合" },
  { name: "九份老街", region: "北部", desc: "山城風情，夜景燈籠" },
  { name: "日月潭", region: "中部", desc: "湖光山色，纜車環湖" },
  { name: "阿里山", region: "中部", desc: "森林鐵道，雲海日出" },
  { name: "墾丁", region: "南部", desc: "熱帶海岸，珊瑚礁景觀" },
  { name: "太魯閣", region: "東部", desc: "大理石峽谷，步道健行" },
];

export default function HomePage() {
  return (
    <div>
      <section className="relative bg-[#183F35] text-white py-20 lg:py-32 overflow-hidden">
        <div className="absolute inset-0 bg-cover bg-center opacity-60" style={{
          backgroundImage: "url('https://images.unsplash.com/photo-1526485727488-1e29091f9a93?auto=format&fit=crop&w=1920&q=80')"
        }} />
        <div className="relative z-10 max-w-4xl mx-auto px-4 sm:px-6 lg:px-8 text-center">
          <h1 className="text-4xl md:text-6xl font-bold mb-4 tracking-tight">
            台灣旅遊 AI 助理
          </h1>
          <p className="text-lg md:text-xl text-[#27332F] bg-[#E9F0E9] mb-8 max-w-2xl mx-auto">
            AI 能理解你的旅遊需求、搜尋景點、整合天氣與交通、協助規劃行程。
            同時展示 Agent Harness 技術：工具選擇、執行驗證、失敗重試與狀態恢復。
          </p>
          <div className="flex flex-col sm:flex-row justify-center gap-4">
            <Link to="/chat" className="btn-primary px-8 py-3 text-lg">
              開始與 AI 對話
            </Link>
            <Link to="/explore" className="btn-outline px-8 py-3 text-lg">
              探索景點地圖
            </Link>
          </div>
        </div>
      </section>

      <section className="py-16 bg-white">
        <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
          <div className="flex items-center justify-between mb-8">
            <h2 className="text-2xl font-bold text-[#27332F]">快速入口</h2>
            <Link to="/explore" className="text-sm font-medium text-[#0ea5e9] hover:underline">
              瀏覽全部景點 →
            </Link>
          </div>
          <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
            {quickSpots.map((spot, i) => (
              <div key={i} className="card flex flex-col gap-2">
                <div className="flex items-center gap-2">
                  <MapPin className="w-5 h-5 text-[#0ea5e9]" />
                  <span className="text-xs font-medium bg-[#E9F0E9] text-[#0ea5e9] px-2 py-1 rounded">
                    {spot.region}
                  </span>
                </div>
                <h3 className="font-semibold text-[#27332F]">{spot.name}</h3>
                <p className="text-sm text-[#6B7280] line-clamp-2">{spot.desc}</p>
                <Link
                  to="/chat"
                  className="text-xs font-medium text-[#0ea5e9] hover:underline mt-2"
                  onClick={(e) => {
                    e.preventDefault();
                    window.location.href = `/chat?q=${encodeURIComponent(`到${spot.name}有什麼推薦？`)}`;
                  }}
                >
                  問 AI 關於這裡 →
                </Link>
              </div>
            ))}
          </div>
        </div>
      </section>

      <section className="py-16 bg-[#F7F8F5]">
        <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
          <div className="text-center mb-12">
            <h2 className="text-2xl font-bold text-[#27332F]">三大核心能力</h2>
            <p className="text-[#6B7280] mt-2">不只是聊天，是可驗證、可恢復的旅遊 AI</p>
          </div>
          <div className="grid md:grid-cols-3 gap-6">
            <FeatureCard icon={MapPin} title="景點探索" desc="搜尋全台 6,000+ 景點，地圖視覺化，詳細資料與圖片" />
            <FeatureCard icon={Zap} title="AI 智慧規劃" desc="自然語言下單，Agent 自動選擇工具、整合天氣與交通" />
            <FeatureCard icon={Activity} title="Agent Lab" desc="查看工具呼叫、評估結果、重試與恢復過程" />
          </div>
        </div>
      </section>
    </div>
  );
}

function FeatureCard({ icon: Icon, title, desc }: { icon: any; title: string; desc: string }) {
  return (
    <div className="card p-6">
      <div className="w-10 h-10 rounded bg-[#E9F0E9] flex items-center justify-center text-[#0ea5e9] mb-4">
        <Icon className="w-5 h-5" />
      </div>
      <h3 className="font-semibold text-[#27332F] mb-2">{title}</h3>
      <p className="text-sm text-[#6B7280]">{desc}</p>
    </div>
  );
}
