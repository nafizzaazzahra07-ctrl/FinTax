import type { ComponentType, ReactNode, SVGProps } from "react";
import { cx } from "../../lib/cx";

export type BadgeTone =
  | "neutral"
  | "accent"
  | "warning"
  | "danger"
  | "info"
  | "muted";

const TONES: Record<BadgeTone, string> = {
  neutral: "border-border bg-surface-2 text-muted-foreground",
  accent: "border-accent/40 bg-accent/12 text-accent",
  warning: "border-warning/40 bg-warning/12 text-warning",
  danger: "border-destructive/45 bg-destructive/12 text-destructive",
  info: "border-info/40 bg-info/12 text-info",
  muted: "border-border bg-muted/60 text-muted-foreground",
};

interface BadgeProps {
  children: ReactNode;
  tone?: BadgeTone;
  icon?: ComponentType<SVGProps<SVGSVGElement>>;
  className?: string;
  mono?: boolean;
}

export function Badge({
  children,
  tone = "neutral",
  icon: Icon,
  className,
  mono,
}: BadgeProps) {
  return (
    <span
      className={cx(
        "inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-[11px] font-semibold leading-5",
        mono && "font-mono",
        TONES[tone],
        className,
      )}
    >
      {Icon ? <Icon className="h-3 w-3" aria-hidden="true" /> : null}
      {children}
    </span>
  );
}
