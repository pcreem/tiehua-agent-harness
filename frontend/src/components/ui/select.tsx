import { cn } from "@/lib/utils";

export function Select({
  className,
  children,
  ...props
}: { className?: string; children: React.ReactNode } & React.SelectHTMLAttributes<HTMLSelectElement>) {
  return (
    <select className={cn("flex h-10 w-full rounded-lg border border-[#DCE3DD] bg-white px-3 py-2 text-sm shadow-sm transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#4D8068] focus-visible:border-[#4D8068] disabled:cursor-not-allowed disabled:opacity-50", className)} {...props}>
      {children}
    </select>
  );
}
