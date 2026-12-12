import { useEffect, useRef, useState, type KeyboardEvent } from "react";
import { ChevronDown, RefreshCw, ShieldCheck } from "lucide-react";
import {
  COUNTRIES,
  countryMeta,
  useLedger,
  type EngineState,
} from "../state/LedgerContext";
import { ENGINE_ORIGIN } from "../lib/api";
import type { CountryCode } from "../lib/types";
import { cx } from "../lib/cx";

function LogoMark() {
  return (
    <svg
      viewBox="0 0 32 32"
      className="h-9 w-9 shrink-0"
      role="img"
      aria-label="FinTax"
    >
      <defs>
        <linearGradient id="ng-logo" x1="0" y1="0" x2="1" y2="1">
          <stop offset="0" stopColor="oklch(0.7227 0.192 149.58)" />
          <stop offset="1" stopColor="oklch(0.735 0.128 240)" />
        </linearGradient>
      </defs>
      <path
        d="M16 2.5 5.5 6.8v9c0 6.2 4.3 11.5 10.5 13.9 6.2-2.4 10.5-7.7 10.5-13.9v-9L16 2.5Z"
        fill="url(#ng-logo)"
        opacity="0.16"
        stroke="url(#ng-logo)"
        strokeWidth="1.4"
      />
      <path
        d="M10.5 18.8 14 15.2l3 2.6 4.6-5.6"
        fill="none"
        stroke="url(#ng-logo)"
        strokeWidth="2"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
      <path
        d="M18.6 12.2h3.3v3.3"
        fill="none"
        stroke="url(#ng-logo)"
        strokeWidth="2"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  );
}

const CONNECTION: Record<
  EngineState,
  { dot: string; label: string; text: string; title: string }
> = {
  online: {
    dot: "bg-accent",
    label: "Engine online",
    text: "text-accent",
    title: `GET /health returned 200 · ${ENGINE_ORIGIN}`,
  },
  connecting: {
    dot: "bg-warning",
    label: "Connecting",
    text: "text-warning",
    title: `Probing ${ENGINE_ORIGIN}/health`,
  },
  degraded: {
    dot: "bg-warning",
    label: "Ledger unavailable",
    text: "text-warning",
    title: `The engine is reachable, but get_wallet_and_tax_status failed after every retry · ${ENGINE_ORIGIN}`,
  },
  offline: {
    dot: "bg-destructive",
    label: "Engine offline",
    text: "text-destructive",
    title: `Could not reach ${ENGINE_ORIGIN}/health`,
  },
};

function ConnectionPill({ state }: { state: EngineState }) {
  const config = CONNECTION[state];
  return (
    <span
      title={config.title}
      className="hidden items-center gap-2 rounded-full border border-border/70 bg-surface-2/70 px-3 py-1.5 sm:inline-flex"
    >
      <span className="relative flex h-2 w-2">
        <span
          className={cx(
            "h-2 w-2 rounded-full",
            config.dot,
            state !== "offline" && "animate-pulse-dot",
          )}
        />
      </span>
      <span className={cx("text-[11px] font-semibold", config.text)}>
        {config.label}
      </span>
    </span>
  );
}

function CountrySwitcher() {
  const { country, setCountry } = useLedger();
  const [open, setOpen] = useState(false);
  const [activeIndex, setActiveIndex] = useState(0);
  const rootRef = useRef<HTMLDivElement>(null);
  const buttonRef = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    const idx = COUNTRIES.findIndex((c) => c.code === country);
    if (idx >= 0) setActiveIndex(idx);
  }, [country]);

  useEffect(() => {
    if (!open) return;
    const handlePointerDown = (event: PointerEvent) => {
      if (rootRef.current && !rootRef.current.contains(event.target as Node)) {
        setOpen(false);
      }
    };
    document.addEventListener("pointerdown", handlePointerDown);
    return () => document.removeEventListener("pointerdown", handlePointerDown);
  }, [open]);

  const select = (code: CountryCode) => {
    setCountry(code);
    setOpen(false);
    buttonRef.current?.focus();
  };

  const handleKeyDown = (event: KeyboardEvent<HTMLButtonElement>) => {
    switch (event.key) {
      case "ArrowDown":
      case "ArrowUp": {
        event.preventDefault();
        if (!open) {
          setOpen(true);
          return;
        }
        const delta = event.key === "ArrowDown" ? 1 : -1;
        setActiveIndex(
          (prev) => (prev + delta + COUNTRIES.length) % COUNTRIES.length,
        );
        break;
      }
      case "Home":
        if (open) {
          event.preventDefault();
          setActiveIndex(0);
        }
        break;
      case "End":
        if (open) {
          event.preventDefault();
          setActiveIndex(COUNTRIES.length - 1);
        }
        break;
      case "Enter":
      case " ":
        event.preventDefault();
        if (!open) setOpen(true);
        else select(COUNTRIES[activeIndex].code);
        break;
      case "Escape":
        if (open) {
          event.preventDefault();
          setOpen(false);
        }
        break;
      case "Tab":
        if (open) setOpen(false);
        break;
      default:
        break;
    }
  };

  const meta = countryMeta(country);

  return (
    <div ref={rootRef} className="relative">
      <span id="country-label" className="sr-only">
        Jurisdiction
      </span>
      <button
        ref={buttonRef}
        type="button"
        role="combobox"
        aria-haspopup="listbox"
        aria-expanded={open}
        aria-controls="country-listbox"
        aria-labelledby="country-label country-value"
        aria-activedescendant={
          open ? `country-opt-${COUNTRIES[activeIndex].code}` : undefined
        }
        onClick={() => setOpen((o) => !o)}
        onKeyDown={handleKeyDown}
        className={cx(
          "flex cursor-pointer items-center gap-2.5 rounded-lg border bg-surface-2/80 py-1.5 pl-2 pr-2.5 text-left transition-colors duration-150",
          "hover:border-muted-foreground/50",
          open ? "border-accent/60 ring-2 ring-accent/20" : "border-border/80",
        )}
      >
        <span className="flex h-7 w-7 items-center justify-center rounded-md border border-border/70 bg-background font-mono text-xs font-semibold text-accent">
          {meta.code}
        </span>
        <span className="hidden flex-col leading-tight sm:flex">
          <span
            id="country-value"
            className="text-sm font-semibold text-foreground"
          >
            {meta.name}
          </span>
          <span className="font-mono text-[11px] text-muted-foreground">
            {meta.currency}
          </span>
        </span>
        <ChevronDown
          className={cx(
            "h-4 w-4 text-muted-foreground transition-transform duration-200",
            open && "rotate-180",
          )}
          aria-hidden="true"
        />
      </button>

      {open ? (
        <ul
          id="country-listbox"
          role="listbox"
          aria-labelledby="country-label"
          className="animate-fade absolute right-0 z-40 mt-2 w-64 overflow-hidden rounded-lg border border-border/80 bg-surface p-1.5 shadow-[0_20px_50px_-16px_rgba(0,0,0,0.85)]"
        >
          {COUNTRIES.map((c, index) => {
            const selected = c.code === country;
            const active = index === activeIndex;
            return (
              <li key={c.code}>
                <button
                  type="button"
                  id={`country-opt-${c.code}`}
                  role="option"
                  aria-selected={selected}
                  tabIndex={-1}
                  onMouseEnter={() => setActiveIndex(index)}
                  onMouseDown={(event) => event.preventDefault()}
                  onClick={() => select(c.code)}
                  className={cx(
                    "flex w-full cursor-pointer items-center gap-3 rounded-md px-2.5 py-2 text-left transition-colors duration-100",
                    active ? "bg-muted" : "bg-transparent",
                  )}
                >
                  <span
                    className={cx(
                      "flex h-7 w-7 items-center justify-center rounded-md border font-mono text-xs font-semibold",
                      selected
                        ? "border-accent/50 bg-accent/12 text-accent"
                        : "border-border/70 bg-surface-2 text-muted-foreground",
                    )}
                  >
                    {c.code}
                  </span>
                  <span className="flex-1">
                    <span className="block text-sm font-medium text-foreground">
                      {c.name}
                    </span>
                    <span className="block font-mono text-[11px] text-muted-foreground">
                      {c.currency}
                    </span>
                  </span>
                  {selected ? (
                    <ShieldCheck className="h-4 w-4 text-accent" aria-hidden="true" />
                  ) : null}
                </button>
              </li>
            );
          })}
        </ul>
      ) : null}
    </div>
  );
}

export function Header() {
  const { connection, loading, refresh } = useLedger();

  return (
    <header className="sticky top-0 z-30 border-b border-border/60 bg-background/85 backdrop-blur-lg">
      <div className="mx-auto flex w-full max-w-[1520px] flex-wrap items-center justify-between gap-3 px-4 py-3 sm:px-6 lg:px-8">
        <div className="flex items-center gap-3">
          <LogoMark />
          <div>
            <h1 className="font-heading text-sm font-semibold leading-tight tracking-tight text-foreground sm:text-base">
              FinTax — Autonomous Tax &amp; Cashflow Guardrail
            </h1>
            <p className="text-[11px] text-muted-foreground sm:text-xs">
              Execution &amp; Guardrail Control Panel
            </p>
          </div>
        </div>

        <div className="flex items-center gap-2 sm:gap-3">
          <ConnectionPill state={connection} />
          <CountrySwitcher />
          <button
            type="button"
            onClick={() => void refresh()}
            aria-label="Refresh ledger status"
            className="flex h-9 w-9 cursor-pointer items-center justify-center rounded-lg border border-border/80 bg-surface-2/80 text-muted-foreground transition-colors duration-150 hover:border-muted-foreground/50 hover:text-foreground active:scale-[0.97]"
          >
            <RefreshCw
              className={cx("h-4 w-4", loading && "animate-spin")}
              aria-hidden="true"
            />
          </button>
        </div>
      </div>
    </header>
  );
}
