import type { ComponentType, ReactNode, SVGProps } from "react";
import { cx } from "../../lib/cx";

type Tone = "default" | "accent" | "danger" | "warning" | "muted";

const VALUE_TONE: Record<Tone, string> = {
  default: "text-foreground",
  accent: "text-accent",
  danger: "text-destructive",
  warning: "text-warning",
  muted: "text-muted-foreground",
};

interface LineItemProps {
  label: ReactNode;
  value: ReactNode;
  hint?: ReactNode;
  emphasis?: boolean;
  tone?: Tone;
  className?: string;
}

export function LineItem({
  label,
  value,
  hint,
  emphasis,
  tone = "default",
  className,
}: LineItemProps) {
  return (
    <div className={cx("flex items-baseline justify-between gap-4 py-1.5", className)}>
      <span
        className={cx(
          "text-xs",
          emphasis ? "font-semibold text-foreground" : "text-muted-foreground",
        )}
      >
        {label}
      </span>
      <span className="text-right">
        <span
          className={cx(
            "font-mono text-sm tabular-nums",
            emphasis && "font-semibold",
            VALUE_TONE[tone],
          )}
        >
          {value}
        </span>
        {hint ? (
          <span className="mt-0.5 block text-[11px] text-muted-foreground">
            {hint}
          </span>
        ) : null}
      </span>
    </div>
  );
}

interface StatTileProps {
  label: string;
  value: ReactNode;
  icon?: ComponentType<SVGProps<SVGSVGElement>>;
  tone?: Tone;
  hint?: ReactNode;
  className?: string;
}

export function StatTile({
  label,
  value,
  icon: Icon,
  tone = "default",
  hint,
  className,
}: StatTileProps) {
  return (
    <div
      className={cx(
        "rounded-lg border border-border/60 bg-surface-2/60 px-3.5 py-3",
        className,
      )}
    >
      <div className="flex items-center gap-1.5 text-[10px] font-semibold uppercase tracking-wider text-muted-foreground">
        {Icon ? <Icon className="h-3.5 w-3.5" aria-hidden="true" /> : null}
        <span className="truncate">{label}</span>
      </div>
      <p
        className={cx(
          "mt-1.5 font-mono text-lg font-semibold tabular-nums",
          VALUE_TONE[tone],
        )}
      >
        {value}
      </p>
      {hint ? (
        <p className="mt-0.5 text-[11px] text-muted-foreground">{hint}</p>
      ) : null}
    </div>
  );
}
