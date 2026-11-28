import { cn } from "@/lib/utils";

export function Label({
  className,
  ...props
}: { className?: string } & React.LabelHTMLAttributes<HTMLLabelElement>) {
  return <label className={cn("px-2 py-1.5 text-sm font-semibold leading-none text-[#27332F]", className)} {...props} />;
}

export function Separator({
  className,
  ...props
}: { className?: string } & React.HTMLAttributes<HTMLHRElement>) {
  return <div className={cn("relative mx-4 h-[1px] w-full bg-[#DCE3DD]", className)} {...props} />;
}

export function InputGroup({ className, children }: { className?: string; children: React.ReactNode }) {
  return <div className={cn("relative flex w-full items-center", className)}>{children}</div>;
}

export function InputSlot({
  className,
  ...props
}: { className?: string } & React.HTMLAttributes<HTMLSpanElement>) {
  return <span className={cn("flex items-center px-3 text-[#9CA3AF]", className)} {...props} />;
}

export function ScrollArea({ className, children }: { className?: string; children: React.ReactNode }) {
  return <div className={cn("overflow-y-auto", className)}>{children}</div>;
}
