import { useUIStore } from "@/stores";
import { t } from "@/lib/i18n";

type Language = "zh-TW" | "en" | "ja";

export default function Footer() {
  const language = useUIStore((state) => state.language as Language);

  return (
    <footer className="border-t border-[#DCE3DD] bg-white mt-auto">
      <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-6">
        <div className="flex flex-col md:flex-row justify-between items-center gap-4 text-sm text-[#6B7280]">
          <p>{t(language, "footer_line1")}</p>
          <p>{t(language, "footer_line2")}</p>
        </div>
      </div>
    </footer>
  );
}
