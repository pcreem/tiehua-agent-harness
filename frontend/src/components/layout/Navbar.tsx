import { Link, useLocation } from "react-router-dom";
import { useState } from "react";
import { MessageSquare, Activity, Home, Info, Globe, ChevronDown } from "lucide-react";
import { useUIStore } from "@/stores";
import { t, LANGUAGE_OPTIONS } from "@/lib/i18n";

type Language = "zh-TW" | "en" | "ja";

const routes = [
  { path: "/", key: "nav_home", icon: Home },
  { path: "/chat", key: "nav_chat", icon: MessageSquare },
  { path: "/agent-lab", key: "nav_agent_lab", icon: Activity },
  { path: "/about", key: "nav_about", icon: Info },
];

export default function Navbar() {
  const location = useLocation();
  const language = useUIStore((state) => state.language as Language);
  const setLanguage = useUIStore((state) => state.setLanguage);
  const [isOpen, setIsOpen] = useState(false);

  const languageLabel = language === "zh-TW" ? "繁體中文" : language === "en" ? "English" : "日本語";

  return (
    <nav className="sticky top-0 z-50 bg-white border-b border-[#DCE3DD]">
      <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
        <div className="flex justify-between items-center h-16">
          <div className="flex items-center gap-2">
            <div className="w-8 h-8 rounded bg-[#183F35] flex items-center justify-center text-white font-bold text-lg">
              T
            </div>
            <Link to="/" className="flex items-center gap-1">
              <span className="font-bold text-xl text-[#27332F]">Taipei Tourism</span>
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
                {t(language as Language, r.key)}
              </Link>
            ))}
          </div>
          <div className="flex items-center gap-3">
            <div className="relative">
              <button
                onClick={() => setIsOpen((prev) => !prev)}
                aria-expanded={isOpen}
                className="flex items-center gap-1 px-3 py-2 text-sm font-medium rounded-lg border border-[#DCE3DD] bg-white text-[#27332F] hover:bg-[#E9F0E9]"
              >
                <Globe className="w-4 h-4" />
                <span>{languageLabel}</span>
                <ChevronDown className={`w-3 h-3 transition-transform ${isOpen ? "rotate-180" : ""}`} />
              </button>
              {isOpen && (
                <div className="absolute right-0 mt-1 w-32 bg-white border border-[#DCE3DD] rounded-lg shadow-lg py-1 z-50">
                  {LANGUAGE_OPTIONS.map((o) => (
                    <button
                      key={o.value}
                      onClick={() => {
                        setLanguage(o.value as Language);
                        setIsOpen(false);
                      }}
                      className={`w-full text-left px-3 py-2 text-sm ${
                        o.value === language
                          ? "bg-[#E9F0E9] font-semibold text-[#0ea5e9]"
                          : "text-[#27332F] hover:bg-[#F7F8F5]"
                      }`}
                    >
                      {o.label}
                    </button>
                  ))}
                </div>
              )}
            </div>
            <Link to="/chat" className="btn-primary hidden sm:block">
              {t(language as Language, "nav_start_chat")}
            </Link>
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
