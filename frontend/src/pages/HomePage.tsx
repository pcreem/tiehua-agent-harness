import { Link, useNavigate } from "react-router-dom";
import { Database, Languages, Search, ShieldCheck, type LucideIcon } from "lucide-react";
import { useUIStore } from "@/stores";
import { t } from "@/lib/i18n";

type Language = "zh-TW" | "en" | "ja";

const capabilityCards: Array<{
  titleKey: string;
  descKey: string;
  queryKey: string;
  icon: LucideIcon;
  mock?: boolean;
}> = [
  {
    titleKey: "cap1_title",
    descKey: "cap1_desc",
    queryKey: "cap1_query",
    icon: Search,
  },
  {
    titleKey: "cap2_title",
    descKey: "cap2_desc",
    queryKey: "cap2_query",
    icon: Database,
  },
  {
    titleKey: "cap3_title",
    descKey: "cap3_desc",
    queryKey: "cap3_query",
    icon: ShieldCheck,
  },
  {
    titleKey: "cap4_title",
    descKey: "cap4_desc",
    queryKey: "cap4_query",
    icon: Languages,
  },
];

const flowSteps = [
  "flow_user",
  "flow_intent",
  "flow_retrieve",
  "flow_safety",
  "flow_evaluate",
  "flow_outcome",
];

export default function HomePage() {
  const navigate = useNavigate();
  const language = useUIStore((state) => state.language as Language);

  const goToChat = (query: string) => {
    const role = language !== "zh-TW" ? "professional_cs" : "local_guide";
    navigate(`/chat?q=${encodeURIComponent(query)}&role=${role}`);
  };

  return (
    <div>
      <section className="relative bg-[#183F35] py-20 lg:py-32 overflow-hidden">
        <div className="absolute inset-0 bg-cover bg-center opacity-50" style={{
          backgroundImage: "url('https://images.unsplash.com/photo-1526485727488-1e29091f9a93?auto=format&fit=crop&w=1920&q=80')"
        }} />
        <div className="relative z-10 max-w-4xl mx-auto px-4 sm:px-6 lg:px-8 text-center">
          <h1 className="text-4xl md:text-6xl font-bold text-white mb-4 tracking-tight">
            {t(language, "home_title")}
          </h1>
          <p className="text-lg md:text-xl text-[#E9F0E9] mb-8 max-w-2xl mx-auto px-4">
            {t(language, "home_subtitle")}
          </p>
          <div className="flex flex-col sm:flex-row justify-center gap-4">
            <Link to="/agent-lab" className="px-8 py-3 text-lg font-semibold text-[#183F35] bg-white rounded-xl hover:bg-[#E9F0E9] transition-colors">
              {t(language, "home_start_lab")}
            </Link>
            <Link to="/chat" className="px-8 py-3 text-lg font-semibold text-white border border-white/60 rounded-xl hover:bg-white/10 transition-colors">
              {t(language, "home_start_chat")}
            </Link>
          </div>
        </div>
      </section>

      <section className="py-16 bg-white">
        <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
          <div className="text-center mb-12">
            <h2 className="text-2xl font-bold text-[#27332F]">{t(language, "home_section2_title")}</h2>
            <p className="text-[#6B7280] mt-2">{t(language, "home_section2_desc")}</p>
          </div>
          <div className="grid md:grid-cols-2 lg:grid-cols-4 gap-6">
            {capabilityCards.map((card, i) => {
              const q = t(language, card.queryKey);
              return (
                <div
                  key={i}
                  className="card p-6 flex flex-col gap-3 hover:bg-[#E9F0E9] transition-colors cursor-pointer"
                  onClick={() => goToChat(q)}
                >
                  <div className="w-10 h-10 rounded bg-[#F7F8F5] flex items-center justify-center text-[#0ea5e9]">
                    <card.icon className="w-5 h-5" />
                  </div>
                  <h3 className="font-semibold text-[#27332F]">{t(language, card.titleKey)}</h3>
                  {card.mock && (
                    <span className="text-[10px] font-bold bg-[#FEF3C7] text-[#92400e] px-2 py-0.5 rounded">
                      Mock Fault Injection
                    </span>
                  )}
                  <p className="text-sm text-[#6B7280] line-clamp-3">{t(language, card.descKey)}</p>
                  <span className="text-xs font-medium text-[#0ea5e9] mt-auto">{t(language, "start_chat")}</span>
                </div>
              );
            })}
          </div>
        </div>
      </section>

      <section className="py-16 bg-[#F7F8F5]">
        <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
          <div className="text-center mb-12">
            <h2 className="text-2xl font-bold text-[#27332F]">{t(language, "home_section3_title")}</h2>
            <p className="text-[#6B7280] mt-2">{t(language, "home_section3_desc")}</p>
          </div>
          <div className="grid grid-cols-2 md:grid-cols-3 lg:grid-cols-6 gap-3">
            {flowSteps.map((key, i) => (
              <div key={key} className="relative text-center p-4 bg-white rounded-xl border border-[#DCE3DD]">
                <div className="w-8 h-8 rounded-full bg-[#E9F0E9] flex items-center justify-center text-[#0ea5e9] mx-auto mb-3 text-sm font-bold">
                  {i + 1}
                </div>
                <div className="text-sm font-semibold text-[#27332F]">{t(language, key)}</div>
              </div>
            ))}
          </div>
          <p className="text-center text-sm text-[#6B7280] mt-6">
            {t(language, "home_flow_note")}{" "}
            <Link to="/agent-lab" className="text-[#0ea5e9] font-medium hover:underline">
              {t(language, "home_flow_link")}
            </Link>
          </p>
        </div>
      </section>
    </div>
  );
}
