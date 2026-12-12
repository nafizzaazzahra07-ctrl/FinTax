import type { ComponentType, SVGProps } from "react";
import {
  Banknote,
  CircleAlert,
  Coins,
  ListChecks,
  LockKeyhole,
  PiggyBank,
  Receipt,
  ShieldCheck,
  TrendingUp,
  Wallet,
} from "lucide-react";
import { useLedger } from "../state/LedgerContext";
import { formatMoney, formatPercent, humanizeToken, shareOf } from "../lib/format";
import { resolveMoney } from "../lib/money";
import type { Balances } from "../lib/types";
import { cx } from "../lib/cx";
import { StatusBanner } from "./ui/StatusBanner";
import { Badge } from "./ui/Badge";
import { StatTile } from "./ui/rows";

interface BucketConfig {
  key: keyof Balances;
  label: string;
  rule: string;
  accent: string;
  bar: string;
  icon: ComponentType<SVGProps<SVGSVGElement>>;
  locked?: boolean;
}

const BUCKETS: BucketConfig[] = [
  {
    key: "tax_reserve",
    label: "Tax Reserve",
    rule: "Locked tax escrow",
    accent: "text-bucket-tax",
    bar: "bg-bucket-tax",
    icon: LockKeyhole,
    locked: true,
  },
  {
    key: "needs",
    label: "Needs",
    rule: "55% of net income",
    accent: "text-bucket-needs",
    bar: "bg-bucket-needs",
    icon: Wallet,
  },
  {
    key: "safety_growth",
    label: "Safety & Growth",
    rule: "25% of net income",
    accent: "text-bucket-growth",
    bar: "bg-bucket-growth",
    icon: PiggyBank,
  },
  {
    key: "wants",
    label: "Wants",
    rule: "20% of net income",
    accent: "text-bucket-wants",
    bar: "bg-bucket-wants",
    icon: Coins,
  },
];

const EMPTY_BALANCES: Balances = {
  tax_reserve: 0,
  needs: 0,
  safety_growth: 0,
  wants: 0,
};

function BucketCard({
  config,
  balance,
  total,
  symbol,
  currency,
  index,
}: {
  config: BucketConfig;
  balance: number;
  total: number;
  symbol: string;
  currency: string;
  index: number;
}) {
  const Icon = config.icon;
  const negative = balance < 0;
  const share = shareOf(Math.max(balance, 0), total);

  return (
    <div
      className="animate-rise rounded-xl border border-border/70 bg-surface/70 p-4 shadow-panel backdrop-blur-sm"
      style={{ animationDelay: `${index * 45}ms` }}
    >
      <div className="flex items-start justify-between gap-2">
        <div className="flex items-center gap-2">
          <span
            className={cx(
              "flex h-8 w-8 items-center justify-center rounded-md border border-border/60 bg-surface-2",
              config.accent,
            )}
          >
            <Icon className="h-4 w-4" aria-hidden="true" />
          </span>
          <span className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
            {config.label}
          </span>
        </div>
        {config.locked ? (
          <Badge tone="warning" icon={LockKeyhole}>
            Locked
          </Badge>
        ) : null}
      </div>

      <p
        className={cx(
          "mt-3 font-mono text-2xl font-semibold tabular-nums",
          negative ? "text-destructive" : "text-foreground",
        )}
      >
        {formatMoney(balance, symbol, currency)}
      </p>

      <p className="mt-0.5 text-[11px] text-muted-foreground">{config.rule}</p>

      <div className="mt-3 h-1.5 w-full overflow-hidden rounded-full bg-muted">
        <div
          className={cx("h-full rounded-full transition-[width] duration-500", config.bar)}
          style={{ width: `${Math.min(share * 100, 100)}%` }}
        />
      </div>

      <div className="mt-2 flex items-center justify-between">
        <span className="font-mono text-[11px] text-muted-foreground">
          {formatPercent(share)} of ledger
        </span>
        {negative ? (
          <span className="flex items-center gap-1 text-[11px] font-semibold text-destructive">
            <CircleAlert className="h-3 w-3" aria-hidden="true" />
            Overspent
          </span>
        ) : null}
      </div>
    </div>
  );
}

function KpiSkeleton() {
  return (
    <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
      {[0, 1, 2, 3].map((i) => (
        <div
          key={i}
          className="animate-pulse rounded-xl border border-border/60 bg-surface/50 p-4"
        >
          <div className="h-8 w-24 rounded bg-muted" />
          <div className="mt-4 h-7 w-32 rounded bg-muted" />
          <div className="mt-3 h-1.5 w-full rounded-full bg-muted" />
        </div>
      ))}
    </div>
  );
}

export function KpiSection() {
  const { status, loading, error, country, refresh } = useLedger();
  const { symbol, currency } = resolveMoney(status, country, "IDR");
  const balances = status?.balances ?? EMPTY_BALANCES;
  const total = BUCKETS.reduce(
    (sum, bucket) => sum + Math.max(balances[bucket.key] ?? 0, 0),
    0,
  );

  const threshold = status?.tax_free_threshold ?? 0;
  const ytd = status?.ytd_taxable_gross ?? 0;
  const ratio = threshold > 0 ? Math.min(ytd / threshold, 1) : 0;
  const below = (status?.threshold_status ?? "").startsWith("BELOW");

  return (
    <section aria-labelledby="ledger-heading" className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <ListChecks className="h-4 w-4 text-accent" aria-hidden="true" />
          <h2
            id="ledger-heading"
            className="font-heading text-xs font-semibold uppercase tracking-[0.14em] text-muted-foreground"
          >
            Multi-Bucket Ledger
          </h2>
        </div>
        <span className="font-mono text-[11px] text-muted-foreground">
          Jurisdiction: {country} · {currency}
        </span>
      </div>

      {error && !status ? (
        <StatusBanner
          tone="danger"
          title="Ledger status unavailable"
          details={
            <button
              type="button"
              onClick={() => void refresh()}
              className="cursor-pointer rounded-md border border-destructive/50 bg-destructive/10 px-3 py-1.5 text-xs font-semibold text-destructive transition-colors duration-150 hover:bg-destructive/20 active:scale-[0.97]"
            >
              Retry connection
            </button>
          }
        >
          {error}
        </StatusBanner>
      ) : null}

      {loading && !status ? (
        <KpiSkeleton />
      ) : (
        <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
          {BUCKETS.map((config, index) => (
            <BucketCard
              key={config.key}
              config={config}
              balance={balances[config.key] ?? 0}
              total={total}
              symbol={symbol}
              currency={currency}
              index={index}
            />
          ))}
        </div>
      )}

      <div className="animate-rise rounded-xl border border-border/70 bg-surface/70 p-5 shadow-panel backdrop-blur-sm">
        <div className="grid gap-5 lg:grid-cols-12">
          <div className="lg:col-span-7">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <TrendingUp className="h-4 w-4 text-accent" aria-hidden="true" />
                <h3 className="text-sm font-semibold text-foreground">
                  Tax-Free Threshold Progress
                </h3>
              </div>
              <Badge
                tone={below ? "accent" : "warning"}
                icon={below ? ShieldCheck : CircleAlert}
              >
                {humanizeToken(status?.threshold_status ?? "unknown")}
              </Badge>
            </div>

            <div className="mt-4">
              <div className="flex items-baseline justify-between gap-3">
                <span className="font-mono text-sm font-semibold tabular-nums text-foreground">
                  {formatMoney(ytd, symbol, currency)}
                </span>
                <span className="font-mono text-xs tabular-nums text-muted-foreground">
                  of {formatMoney(threshold, symbol, currency)}
                </span>
              </div>

              <div
                role="progressbar"
                aria-valuemin={0}
                aria-valuemax={100}
                aria-valuenow={Math.round(ratio * 100)}
                aria-label="Year-to-date taxable gross against the tax-free threshold"
                className="mt-2 h-2.5 w-full overflow-hidden rounded-full bg-muted"
              >
                <div
                  className={cx(
                    "h-full rounded-full transition-[width] duration-700",
                    below ? "bg-accent" : "bg-warning",
                  )}
                  style={{ width: `${ratio * 100}%` }}
                />
              </div>

              <div className="mt-2 flex flex-wrap items-center justify-between gap-2 text-[11px] text-muted-foreground">
                <span className="font-mono">{formatPercent(ratio)} used</span>
                <span>
                  {status && status.threshold_remaining >= 0
                    ? `${formatMoney(status.threshold_remaining, symbol, currency)} of headroom remaining`
                    : `${formatMoney(status?.threshold_excess ?? 0, symbol, currency)} over the threshold`}
                </span>
              </div>
            </div>
          </div>

          <div className="grid gap-3 sm:grid-cols-3 lg:col-span-5">
            <StatTile
              label="Tax Credits"
              icon={Receipt}
              tone="accent"
              value={formatMoney(
                status?.tax_credit_collected ?? 0,
                symbol,
                currency,
              )}
              hint="Collected withholding"
            />
            <StatTile
              label="Safe to Spend"
              icon={Banknote}
              value={formatMoney(status?.safe_to_spend ?? 0, symbol, currency)}
              hint="Across unlocked buckets"
            />
            <StatTile
              label="Pending Gate"
              icon={ListChecks}
              tone={
                (status?.pending_proposals_count ?? 0) > 0
                  ? "warning"
                  : "muted"
              }
              value={String(status?.pending_proposals_count ?? 0)}
              hint="Awaiting approval"
            />
          </div>
        </div>
      </div>
    </section>
  );
}
