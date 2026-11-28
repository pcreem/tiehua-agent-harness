import { cn } from "@/lib/utils";

type ButtonVariant = "primary" | "outline";
type ButtonSize = "default" | "sm" | "lg";

export function Button({
  className,
  variant = "primary",
  size = "default",
  disabled,
  children,
}: {
  className?: string;
  variant?: ButtonVariant;
  size?: ButtonSize;
  disabled?: boolean;
  children: React.ReactNode;
}) {
  const base = "inline-flex items-center justify-center rounded-lg font-medium transition-colors focus:outline-none focus:ring-2 focus:ring-offset-2 disabled:opacity-50 disabled:pointer-events-none";
  const variants: Record<ButtonVariant, string> = {
    primary: "bg-[#183F35] text-white hover:bg-[#4D8068] focus:ring-[#4D8068]",
    outline: "bg-white border border-[#DCE3DD] text-[#27332F] hover:bg-[#E9F0E9] focus:ring-[#4D8068]",
  };
  const sizes: Record<ButtonSize, string> = {
    default: "h-10 px-4 py-2 text-sm",
    sm: "h-9 px-3 text-xs",
    lg: "h-11 px-8 text-base",
  };
  return (
    <button className={cn(base, variants[variant], sizes[size], className)} disabled={disabled}>
      {children}
    </button>
  );
}
