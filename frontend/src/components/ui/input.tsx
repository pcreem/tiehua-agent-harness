import { cn } from "@/lib/utils";

export function Input({
  className,
  ...props
}: { className?: string } & React.InputHTMLAttributes<HTMLInputElement>) {
  return (
    <input
      className={cn(
        "flex h-10 w-full rounded-lg border border-[#DCE3DD] bg-white px-3 py-2 text-sm shadow-sm transition-colors file:border-0 file:px-4 file:py-2 file:mr-4 file:text-sm file:font-medium file:bg-[#E9F0E9] file:text-[#27332F] placeholder:text-[#9CA3AF] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#4D8068] focus-visible:border-[#4D8068] disabled:cursor-not-allowed disabled:opacity-50",
        className
      )}
      {...props}
    />
  );
}
