import { useEffect, useRef } from "react";
import { Terminal, Trash2 } from "lucide-react";
import { useLedger } from "../state/LedgerContext";
import { cx } from "../lib/cx";
import { Panel, PanelHeader } from "./ui/Panel";
import { Badge } from "./ui/Badge";
import { Button } from "./ui/Button";
import type { LogLevel } from "../lib/log";

/** Rail colour + text colour per log level. */
const LEVEL_STYLE: Record<LogLevel, { rail: string; text: string }> = {
  info: { rail: "border-border/50", text: "text-foreground/85" },
  warn: {
    rail: "border-warning/60 bg-warning/[0.06]",
    text: "text-warning",
  },
  error: {
    rail: "border-destructive/70 bg-destructive/[0.06]",
    text: "text-destructive",
  },
};

export function AuditLogPanel() {
  const { log, clearLog } = useLedger();
  const scrollRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const el = scrollRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [log.length]);

  return (
    <Panel as="aside" className="flex flex-col xl:sticky xl:top-[84px] xl:max-h-[calc(100vh-108px)]">
      <PanelHeader
        icon={Terminal}
        title="Immutable Execution & Audit Log"
        subtitle="Every engine response, in order"
        actions={
          <>
            <Badge tone="muted" mono>
              {log.length}
            </Badge>
            <Button
              variant="ghost"
              size="sm"
              onClick={clearLog}
              disabled={log.length === 0}
              aria-label="Clear audit log"
            >
              <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
              Clear
            </Button>
          </>
        }
      />

      <div
        ref={scrollRef}
        role="log"
        aria-label="Execution and audit log"
        aria-live="polite"
        className="scroll-slim min-h-[240px] flex-1 overflow-y-auto bg-[oklch(0.105_0.028_265)] p-3 font-mono text-[11px] leading-relaxed xl:min-h-0"
      >
        {log.length === 0 ? (
          <div className="flex h-full flex-col items-start justify-center gap-2 px-2 py-10 text-muted-foreground">
            <span className="flex items-center gap-2 text-muted-foreground/70">
              <span className="h-2 w-2 animate-pulse-dot rounded-full bg-accent" />
              awaiting first execution…
            </span>
            <p className="max-w-[34ch] text-muted-foreground/60">
              Analyze income, record an expense, or calculate tax — every engine
              log line streams in here chronologically.
            </p>
          </div>
        ) : (
          <ol className="space-y-2.5">
            {log.map((entry) => {
              const style = LEVEL_STYLE[entry.level];
              return (
              <li
                key={entry.id}
                className={cx("rounded border-l-2 pl-2.5", style.rail)}
              >
                <div className="flex flex-wrap items-center gap-2 text-[10px] uppercase tracking-wider">
                  <span className="text-muted-foreground/60">
                    {entry.clock ?? "--:--:--"}
                  </span>
                  {entry.tag ? (
                    <span className="rounded border border-border/70 bg-surface-2 px-1.5 py-0.5 text-muted-foreground">
                      {entry.tag}
                    </span>
                  ) : null}
                  <span className="text-muted-foreground/50">{entry.tool}</span>
                </div>
                <p
                  className={cx(
                    "mt-1 whitespace-pre-wrap break-words",
                    style.text,
                  )}
                >
                  {entry.message}
                </p>
              </li>
              );
            })}
          </ol>
        )}
      </div>
    </Panel>
  );
}
