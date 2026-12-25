import * as React from "react";

import { cn } from "@/lib/utils";

export interface ButtonProps extends React.ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: "primary" | "secondary" | "outline" | "danger" | "ghost";
  size?: "sm" | "md";
}

export function Button({
  className,
  variant = "primary",
  size = "md",
  ...props
}: ButtonProps) {
  const variants: Record<NonNullable<ButtonProps["variant"]>, string> = {
    primary: "bg-sky-600 text-white hover:bg-sky-500 border-transparent",
    secondary: "bg-slate-800 text-slate-100 hover:bg-slate-700 border-[#2b3648]",
    outline: "bg-transparent text-slate-200 hover:bg-slate-800/60 border-[#2b3648]",
    danger: "bg-rose-600/90 text-white hover:bg-rose-500 border-transparent",
    ghost: "bg-transparent text-slate-300 hover:bg-slate-800/60 border-transparent",
  };
  const sizes: Record<NonNullable<ButtonProps["size"]>, string> = {
    sm: "h-8 px-3 text-xs",
    md: "h-9 px-4 text-sm",
  };
  return (
    <button
      className={cn(
        "inline-flex items-center justify-center gap-2 rounded-lg border font-medium transition-colors disabled:pointer-events-none disabled:opacity-50",
        variants[variant],
        sizes[size],
        className
      )}
      {...props}
    />
  );
}
