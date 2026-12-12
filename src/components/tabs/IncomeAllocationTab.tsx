import { useState } from "react";
import { ArrowDownUp, Check, ChevronDown, Sparkles, X } from "lucide-react";
import { countryMeta, useLedger } from "../../state/LedgerContext";
import { resolveMoney } from "../../lib/money";
import {
  formatMoney,
  formatPercent,
  humanDate,
  parseAmount,
  shareOf,
  todayISO,
} from "../../lib/format";
import type {
  AllocationProposal,
  AuthorizationResult,
  IncomeCategory,
} from "../../lib/types";
import { cx } from "../../lib/cx";
import { Button } from "../ui/Button";
import { Field, inputBase, selectBase } from "../ui/Field";
import { PanelHeader } from "../ui/Panel";
import { Badge } from "../ui/Badge";
import { StatusBanner } from "../ui/StatusBanner";
import { LineItem } from "../ui/rows";

const CATEGORIES: Array<{
  value: IncomeCategory;
  label: string;
  hint: string;
}> = [
  {
    value: "taxable_gross",
    label: "Taxable — gross (no withholding)",
    hint: "A tax reserve is skimmed off the top before the personal split.",
  },
  {
    value: "taxable_withheld",
    label: "Taxable — tax withheld by client",
    hint: "Withholding is recorded as a tax credit; no extra reserve is taken.",
  },
  {
    value: "non_taxable",
    label: "Non-taxable income",
    hint: "Not a tax object — no reserve skimmed and no withholding credit.",
  },
];

interface SplitRowProps {
  label: string;
  value: number;
  total: number;
  color: string;
  symbol: string;
  currency: string;
}

function SplitRow({ label, value, total, color, symbol, currency }: SplitRowProps) {
  const share = shareOf(Math.max(value, 0), total);
  return (
    <div className="py-1.5">
      <div className="flex items-baseline justify-between gap-3">
        <span className="text-xs text-muted-foreground">{label}</span>
        <span className="font-mono text-sm tabular-nums text-foreground">
          {formatMoney(value, symbol, currency)}
        </span>
      </div>
      <div className="mt-1.5 flex items-center gap-2">
        <div className="h-1.5 flex-1 overflow-hidden rounded-full bg-muted">
          <div
            className={cx("h-full rounded-full transition-[width] duration-500", color)}
            style={{ width: `${share * 100}%` }}
          />
        </div>
        <span className="w-10 shrink-0 text-right font-mono text-[11px] text-muted-foreground">
          {formatPercent(share)}
        </span>
      </div>
    </div>
  );
}

export function IncomeAllocationTab() {
  const { country, status, runTool, refresh } = useLedger();
  const { symbol, currency } = resolveMoney(
    status,
    country,
    countryMeta(country).currency,
  );

  const [amount, setAmount] = useState("");
  const [description, setDescription] = useState("");
  const [date, setDate] = useState(todayISO());
  const [category, setCategory] = useState<IncomeCategory>("taxable_gross");
  const [withheld, setWithheld] = useState("");
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [formError, setFormError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [proposal, setProposal] = useState<AllocationProposal | null>(null);
  const [deciding, setDeciding] = useState(false);
  const [decision, setDecision] = useState<AuthorizationResult | null>(null);

  const amountNum = parseAmount(amount);
  const activeCategory = CATEGORIES.find((c) => c.value === category)!;
  const withheldNum = parseAmount(withheld);

  const handlePropose = async () => {
    const nextErrors: Record<string, string> = {};
    if (amountNum <= 0) nextErrors.amount = "Enter an amount greater than zero.";
    if (!date) nextErrors.date = "Pick the date the income landed.";
    if (category === "taxable_withheld" && withheldNum < 0)
      nextErrors.withheld = "Withheld tax cannot be negative.";
    setErrors(nextErrors);
    if (Object.keys(nextErrors).length) return;

    setSubmitting(true);
    setFormError(null);
    setDecision(null);
    try {
      const result = await runTool<AllocationProposal>(
        "propose_income_allocation",
        {
          amount: amountNum,
          income_category: category,
          withheld_tax: category === "taxable_withheld" ? withheldNum : 0,
          description,
          tx_date: date,
          country_code: country,
        },
      );
      setProposal(result);
    } catch (err) {
      setFormError(
        err instanceof Error ? err.message : "The engine rejected the proposal.",
      );
    } finally {
      setSubmitting(false);
    }
  };

  const handleDecision = async (approved: boolean) => {
    if (!proposal) return;
    setDeciding(true);
    setFormError(null);
    try {
      const result = await runTool<AuthorizationResult>(
        "authorize_income_allocation",
        { proposal_id: proposal.proposal_id, approved },
      );
      setDecision(result);
      setProposal(null);
      await refresh();
    } catch (err) {
      setFormError(
        err instanceof Error ? err.message : "The engine rejected the decision.",
      );
    } finally {
      setDeciding(false);
    }
  };

  const splitTotal = proposal
    ? Math.max(proposal.allocation.needs, 0) +
      Math.max(proposal.allocation.safety_growth, 0) +
      Math.max(proposal.allocation.wants, 0)
    : 0;

  return (
    <div className="space-y-5">
      <PanelHeader
        icon={ArrowDownUp}
        title="Income Allocation"
        subtitle="Tax-first waterfall with a mandatory human approval gate"
        className="px-0 pt-0"
      />

      <div className="grid gap-4 sm:grid-cols-2">
        <Field
          id="income-amount"
          label="Amount"
          required
          error={errors.amount}
          hint={
            amountNum > 0
              ? `≈ ${formatMoney(amountNum, symbol, currency)}`
              : "Full income amount received."
          }
        >
          {({ describedBy, invalid }) => (
            <input
              id="income-amount"
              type="text"
              inputMode="decimal"
              autoComplete="off"
              placeholder="0"
              value={amount}
              onChange={(event) => setAmount(event.target.value)}
              aria-describedby={describedBy}
              aria-invalid={invalid || undefined}
              className={inputBase}
            />
          )}
        </Field>

        <Field
          id="income-category"
          label="Income Category"
          required
          hint={activeCategory.hint}
        >
          {({ describedBy, invalid }) => (
            <div className="relative">
              <select
                id="income-category"
                value={category}
                onChange={(event) => {
                  setCategory(event.target.value as IncomeCategory);
                  setProposal(null);
                }}
                aria-describedby={describedBy}
                aria-invalid={invalid || undefined}
                className={selectBase}
              >
                {CATEGORIES.map((c) => (
                  <option key={c.value} value={c.value}>
                    {c.label}
                  </option>
                ))}
              </select>
              <ChevronDown
                className="pointer-events-none absolute right-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground"
                aria-hidden="true"
              />
            </div>
          )}
        </Field>

        <Field
          id="income-description"
          label="Source Description"
          hint="Who paid you, and for what."
        >
          {({ describedBy }) => (
            <input
              id="income-description"
              type="text"
              autoComplete="off"
              placeholder="e.g. Freelance client — brand refresh"
              value={description}
              onChange={(event) => setDescription(event.target.value)}
              aria-describedby={describedBy}
              className={inputBase}
            />
          )}
        </Field>

        <Field
          id="income-date"
          label="Transaction Date"
          required
          error={errors.date}
        >
          {({ describedBy, invalid }) => (
            <input
              id="income-date"
              type="date"
              value={date}
              onChange={(event) => setDate(event.target.value)}
              aria-describedby={describedBy}
              aria-invalid={invalid || undefined}
              className={inputBase}
            />
          )}
        </Field>

        {category === "taxable_withheld" ? (
          <Field
            id="income-withheld"
            label="Withheld Tax Amount"
            error={errors.withheld}
            hint="Tax your client already deducted and remitted."
          >
            {({ describedBy, invalid }) => (
              <input
                id="income-withheld"
                type="text"
                inputMode="decimal"
                autoComplete="off"
                placeholder="0"
                value={withheld}
                onChange={(event) => setWithheld(event.target.value)}
                aria-describedby={describedBy}
                aria-invalid={invalid || undefined}
                className={inputBase}
              />
            )}
          </Field>
        ) : null}
      </div>

      <div className="flex flex-wrap items-center gap-3">
        <Button onClick={() => void handlePropose()} loading={submitting}>
          <Sparkles className="h-4 w-4" aria-hidden="true" />
          Analyze &amp; Propose Split
        </Button>
        {proposal ? (
          <span className="text-xs text-muted-foreground">
            Proposal is staged — nothing is committed until you approve.
          </span>
        ) : null}
      </div>

      {formError ? (
        <StatusBanner tone="danger" title="Execution failed">
          {formError}
        </StatusBanner>
      ) : null}

      {proposal ? (
        <div className="animate-rise space-y-4 rounded-lg border border-accent/40 bg-accent/[0.04] p-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <Badge tone="warning">Pending approval</Badge>
              <span className="font-mono text-xs text-muted-foreground">
                {proposal.proposal_id}
              </span>
            </div>
            <span className="text-[11px] text-muted-foreground">
              {humanDate(proposal.tx_date)} · {proposal.description || "No description"}
            </span>
          </div>

          <div className="rounded-md border border-border/60 bg-surface/60 px-3 py-2">
            <LineItem
              label="Incoming amount"
              value={formatMoney(proposal.amount, symbol, currency)}
            />
            {proposal.withheld_tax > 0 ? (
              <LineItem
                label="Withheld tax → tax credit"
                tone="accent"
                value={formatMoney(proposal.withheld_tax, symbol, currency)}
              />
            ) : null}
            {proposal.tax_reserve_add > 0 ? (
              <LineItem
                label={`Tax reserve skimmed (${proposal.reserve_rate_pct}%)`}
                tone="warning"
                value={`−${formatMoney(proposal.tax_reserve_add, symbol, currency)}`}
              />
            ) : null}
            <div className="mt-1 border-t border-border/60 pt-1">
              <LineItem
                emphasis
                label="Net disposable"
                value={formatMoney(proposal.net_disposable, symbol, currency)}
              />
            </div>
          </div>

          <div>
            <p className="mb-1 text-[11px] font-semibold uppercase tracking-wider text-muted-foreground">
              Personal split preview
            </p>
            <SplitRow
              label="Needs (55%)"
              value={proposal.allocation.needs}
              total={splitTotal}
              color="bg-bucket-needs"
              symbol={symbol}
              currency={currency}
            />
            <SplitRow
              label="Safety & Growth (25%)"
              value={proposal.allocation.safety_growth}
              total={splitTotal}
              color="bg-bucket-growth"
              symbol={symbol}
              currency={currency}
            />
            <SplitRow
              label="Wants (20%)"
              value={proposal.allocation.wants}
              total={splitTotal}
              color="bg-bucket-wants"
              symbol={symbol}
              currency={currency}
            />
          </div>

          <div className="flex flex-wrap items-center gap-2 border-t border-border/60 pt-3">
            <Button
              variant="primary"
              onClick={() => void handleDecision(true)}
              loading={deciding}
            >
              <Check className="h-4 w-4" aria-hidden="true" />
              Approve &amp; Commit
            </Button>
            <Button
              variant="secondary"
              onClick={() => void handleDecision(false)}
              disabled={deciding}
            >
              <X className="h-4 w-4" aria-hidden="true" />
              Reject
            </Button>
          </div>
        </div>
      ) : null}

      {decision ? (
        <StatusBanner
          tone={decision.approved ? "success" : "info"}
          title={decision.approved ? "Allocation committed" : "Proposal rejected"}
        >
          {decision.approved && decision.applied_allocation ? (
            <span>
              Ledger updated — needs{" "}
              {formatMoney(decision.applied_allocation.needs, symbol, currency)}, growth{" "}
              {formatMoney(decision.applied_allocation.safety_growth, symbol, currency)}, wants{" "}
              {formatMoney(decision.applied_allocation.wants, symbol, currency)}.
            </span>
          ) : (
            <span>
              {decision.proposal_id} was declined. Balances were left untouched.
            </span>
          )}
        </StatusBanner>
      ) : null}
    </div>
  );
}
