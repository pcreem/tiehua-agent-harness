import { cn } from "@/lib/utils";

type BadgeVariant = "default" | "success" | "warning" | "error";

export function Badge({
  className,
  variant = "default",
  children,
}: {
  className?: string;
  variant?: BadgeVariant;
  children: React.ReactNode;
}) {
  const variants: Record<BadgeVariant, string> = {
    default: "bg-[#E9F0E9] text-[#183F35] border border-[#DCE3DD]",
    success: "bg-[#DCFCE7] text-[#16a34a] border border-[#86efac]",
    warning: "bg-[#FEF3C7] text-[#d97706] border border-[#fde047]",
    error: "bg-[#FEE2E2] text-[#dc2626] border border-[#fecaca]",
  };
  return (
    <span className={cn("inline-flex items-center px-2 py-0.5 rounded-full text-xs font-medium border", variants[variant], className)}>
      {children}
    </span>
  );
}
