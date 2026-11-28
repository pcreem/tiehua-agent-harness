import { Link, useLocation } from "react-router-dom";
import { MessageSquare, Activity, Home, Info, Globe } from "lucide-react";
import { useUIStore } from "@/stores";

const routes = [
  { path: "/", label: "首頁", icon: Home },
  { path: "/chat", label: "AI 助理", icon: MessageSquare },
  { path: "/agent-lab", label: "Agent Lab", icon: Activity },
  { path: "/about", label: "專案介紹", icon: Info },
];

const LANGUAGE_OPTIONS: Array<{ value: "zh-TW" | "en" | "ja"; label: string }> = [
  { value: "zh-TW", label: "繁體中文" },
  { value: "en", label: "English" },
  { value: "ja", label: "日本語" },
];

export default function Navbar() {
  const location = useLocation();
  const language = useUIStore((state) => state.language);
  const setLanguage = useUIStore((state) => state.setLanguage);

  return (
    <nav className="sticky top-0 z-50 bg-white border-b border-[#DCE3DD]">
      <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
        <div className="flex justify-between items-center h-16">
          <div className="flex items-center gap-2">
            <div className="w-8 h-8 rounded bg-[#183F35] flex items-center justify-center text-white font-bold text-lg">
              T
            </div>
            <Link to="/" className="flex items-center gap-1">
              <span className="font-bold text-xl text-[#27332F]">Taiwan Tourism</span>
              <span className="text-sm text-[#0ea5e9] font-medium">AI Agent</span>
            </Link>
          </div>
          <div className="hidden md:flex items-center gap-6">
            {routes.map((r) => (
              <Link
                key={r.path}
                to={r.path}
                className={`flex items-center gap-2 px-3 py-2 text-sm font-medium rounded-lg transition-colors ${
                  location.pathname === r.path
                    ? "bg-[#E9F0E9] text-[#0ea5e9]"
                    : "text-[#27332F] hover:bg-[#E9F0E9] hover:text-[#0ea5e9]"
                }`}
              >
                <r.icon className="w-4 h-4" />
                {r.label}
              </Link>
            ))}
          </div>
          <div className="flex items-center gap-3">
            <div className="relative">
              <button
                onClick={() => {}}
                className="flex items-center gap-1 px-3 py-2 text-sm font-medium rounded-lg border border-[#DCE3DD] bg-white text-[#27332F] hover:bg-[#E9F0E9]"
              >
                <Globe className="w-4 h-4" />
                <span>{language === "zh-TW" ? "繁體中文" : language === "en" ? "English" : "日本語"}</span>
              </button>
              <div className="absolute right-0 mt-1 w-32 bg-white border border-[#DCE3DD] rounded-lg shadow-lg py-1 z-50">
                {LANGUAGE_OPTIONS.map((o) => (
                  <button
                    key={o.value}
                    onClick={() => setLanguage(o.value)}
                    className={`w-full text-left px-3 py-2 text-sm ${
                      o.value === language ? "bg-[#E9F0E9] font-semibold text-[#0ea5e9]" : "text-[#27332F] hover:bg-[#F7F8F5]"
                    }`}
                  >
                    {o.label}
                  </button>
                ))}
              </div>
            </div>
            <Link to="/chat" className="btn-primary hidden sm:block">開始對話</Link>
            <button
              onClick={() => {}}
              className="md:hidden p-2 text-[#27332F] hover:bg-[#E9F0E9] rounded-lg"
            >
              <span className="sr-only">選單</span>
              <svg className="w-5 h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M4 6h16M4 12h16M4 18h16" />
              </svg>
            </button>
          </div>
        </div>
      </div>
    </nav>
  );
}
