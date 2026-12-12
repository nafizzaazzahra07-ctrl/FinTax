import type { ComponentType, ReactNode, SVGProps } from "react";
import { cx } from "../../lib/cx";

interface PanelProps {
  children: ReactNode;
  className?: string;
  as?: "section" | "aside" | "div";
}

export function Panel({ children, className, as: Tag = "section" }: PanelProps) {
  return (
    <Tag
      className={cx(
        "rounded-xl border border-border/70 bg-surface/70 shadow-panel backdrop-blur-sm",
        className,
      )}
    >
      {children}
    </Tag>
  );
}

interface PanelHeaderProps {
  icon?: ComponentType<SVGProps<SVGSVGElement>>;
  title: string;
  subtitle?: ReactNode;
  actions?: ReactNode;
  className?: string;
}

export function PanelHeader({
  icon: Icon,
  title,
  subtitle,
  actions,
  className,
}: PanelHeaderProps) {
  return (
    <div
      className={cx(
        "flex flex-wrap items-start justify-between gap-3 border-b border-border/60 px-5 py-4",
        className,
      )}
    >
      <div className="flex items-start gap-3">
        {Icon ? (
          <span className="mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-md border border-border/70 bg-surface-2 text-accent">
            <Icon className="h-4 w-4" aria-hidden="true" />
          </span>
        ) : null}
        <div>
          <h2 className="font-heading text-sm font-semibold tracking-tight text-foreground">
            {title}
          </h2>
          {subtitle ? (
            <p className="mt-0.5 text-xs text-muted-foreground">{subtitle}</p>
          ) : null}
        </div>
      </div>
      {actions ? <div className="flex items-center gap-2">{actions}</div> : null}
    </div>
  );
}
