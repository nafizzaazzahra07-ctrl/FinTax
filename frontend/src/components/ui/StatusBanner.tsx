import type { ReactNode } from "react";
import {
  CircleCheck,
  Info,
  ShieldAlert,
  TriangleAlert,
  type LucideIcon,
} from "lucide-react";
import { cx } from "../../lib/cx";

export type BannerTone = "success" | "warning" | "danger" | "info";

const TONES: Record<
  BannerTone,
  { wrap: string; icon: LucideIcon; iconColor: string }
> = {
  success: {
    wrap: "border-accent/45 bg-accent/[0.08]",
    icon: CircleCheck,
    iconColor: "text-accent",
  },
  warning: {
    wrap: "border-warning/50 bg-warning/[0.09]",
    icon: TriangleAlert,
    iconColor: "text-warning",
  },
  danger: {
    wrap: "border-destructive/55 bg-destructive/[0.1]",
    icon: ShieldAlert,
    iconColor: "text-destructive",
  },
  info: {
    wrap: "border-info/45 bg-info/[0.08]",
    icon: Info,
    iconColor: "text-info",
  },
};

interface StatusBannerProps {
  tone: BannerTone;
  title: string;
  children?: ReactNode;
  details?: ReactNode;
  className?: string;
}

export function StatusBanner({
  tone,
  title,
  children,
  details,
  className,
}: StatusBannerProps) {
  const { wrap, icon: Icon, iconColor } = TONES[tone];
  return (
    <div
      role={tone === "danger" ? "alert" : "status"}
      aria-live={tone === "danger" ? "assertive" : "polite"}
      aria-atomic="true"
      className={cx("rounded-lg border p-3.5", wrap, className)}
    >
      <div className="flex items-start gap-2.5">
        <Icon className={cx("mt-0.5 h-4 w-4 shrink-0", iconColor)} aria-hidden="true" />
        <div className="min-w-0 space-y-1">
          <p className="text-sm font-semibold text-foreground">{title}</p>
          {children ? (
            <div className="text-xs leading-relaxed text-muted-foreground">
              {children}
            </div>
          ) : null}
          {details ? <div className="pt-1">{details}</div> : null}
        </div>
      </div>
    </div>
  );
}
