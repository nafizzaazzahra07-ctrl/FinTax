import { useState } from "react";
import { Banknote, ChevronDown, LockKeyhole, ShieldCheck } from "lucide-react";
import { countryMeta, useLedger } from "../../state/LedgerContext";
import { resolveMoney } from "../../lib/money";
import { formatMoney, humanDate, parseAmount, todayISO } from "../../lib/format";
import type { ExpenseBucket, ExpenseResult } from "../../lib/types";
import { Button } from "../ui/Button";
import { Field, inputBase, selectBase } from "../ui/Field";
import { PanelHeader } from "../ui/Panel";
import { Badge } from "../ui/Badge";
import { StatusBanner } from "../ui/StatusBanner";
import { StatTile } from "../ui/rows";

const BUCKETS: Array<{
  value: ExpenseBucket;
  label: string;
  note: string;
  locked?: boolean;
}> = [
  {
    value: "needs",
    label: "Needs — essential living expenses",
    note: "Essential living costs funded by the 55% bucket.",
  },
  {
    value: "wants",
    label: "Wants — lifestyle spending",
    note: "Discretionary lifestyle spending funded by the 20% bucket.",
  },
  {
    value: "safety_growth",
    label: "Safety & Growth — emergency fund & investing",
    note: "Emergency reserve and investing, funded by the 25% bucket.",
  },
  {
    value: "tax_reserve",
    label: "Tax Reserve — LOCKED (guardrail test)",
    note: "Locked tax escrow. Any spend attempt is blocked by policy — try it to see the guardrail.",
    locked: true,
  },
];

export function ExpenseGuardrailTab() {
  const { country, status, runTool, refresh } = useLedger();
  const { symbol, currency } = resolveMoney(
    status,
    country,
    countryMeta(country).currency,
  );

  const [amount, setAmount] = useState("");
  const [bucket, setBucket] = useState<ExpenseBucket>("needs");
  const [description, setDescription] = useState("");
  const [date, setDate] = useState(todayISO());
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [formError, setFormError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [result, setResult] = useState<ExpenseResult | null>(null);

  const amountNum = parseAmount(amount);
  const activeBucket = BUCKETS.find((b) => b.value === bucket)!;
  const balances = result?.balances;

  const handleRecord = async () => {
    const nextErrors: Record<string, string> = {};
    if (amountNum <= 0) nextErrors.amount = "Enter an amount greater than zero.";
    if (!date) nextErrors.date = "Pick the date of the expense.";
    setErrors(nextErrors);
    if (Object.keys(nextErrors).length) return;

    setSubmitting(true);
    setFormError(null);
    setResult(null);
    try {
      const response = await runTool<ExpenseResult>("record_personal_expense", {
        amount: amountNum,
        bucket,
        description,
        tx_date: date,
      });
      setResult(response);
      await refresh();
    } catch (err) {
      setFormError(
        err instanceof Error ? err.message : "The engine rejected the expense.",
      );
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="space-y-5">
      <PanelHeader
        icon={ShieldCheck}
        title="Expense Guardrail"
        subtitle="Bucket-level policy enforcement before any money leaves the ledger"
        className="px-0 pt-0"
      />

      <div className="grid gap-4 sm:grid-cols-2">
        <Field
          id="expense-amount"
          label="Expense Amount"
          required
          error={errors.amount}
          hint={
            amountNum > 0
              ? `≈ ${formatMoney(amountNum, symbol, currency)}`
              : "Amount you are about to spend."
          }
        >
          {({ describedBy, invalid }) => (
            <input
              id="expense-amount"
              type="text"
              inputMode="decimal"
              autoComplete="off"
              placeholder="0"
              value={amount}
              onChange={(event) => {
                setAmount(event.target.value);
                setResult(null);
              }}
              aria-describedby={describedBy}
              aria-invalid={invalid || undefined}
              className={inputBase}
            />
          )}
        </Field>

        <Field
          id="expense-bucket"
          label="Target Bucket"
          required
          hint={activeBucket.note}
        >
          {({ describedBy }) => (
            <div className="relative">
              <select
                id="expense-bucket"
                value={bucket}
                onChange={(event) => {
                  setBucket(event.target.value as ExpenseBucket);
                  setResult(null);
                }}
                aria-describedby={describedBy}
                className={selectBase}
              >
                {BUCKETS.map((b) => (
                  <option key={b.value} value={b.value}>
                    {b.label}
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

        <Field id="expense-description" label="Description">
          {({ describedBy }) => (
            <input
              id="expense-description"
              type="text"
              autoComplete="off"
              placeholder="e.g. Groceries, rent, laptop"
              value={description}
              onChange={(event) => {
                setDescription(event.target.value);
                setResult(null);
              }}
              aria-describedby={describedBy}
              className={inputBase}
            />
          )}
        </Field>

        <Field id="expense-date" label="Transaction Date" required error={errors.date}>
          {({ describedBy, invalid }) => (
            <input
              id="expense-date"
              type="date"
              value={date}
              onChange={(event) => {
                setDate(event.target.value);
                setResult(null);
              }}
              aria-describedby={describedBy}
              aria-invalid={invalid || undefined}
              className={inputBase}
            />
          )}
        </Field>
      </div>

      {bucket === "tax_reserve" ? (
        <div className="flex items-center gap-2 rounded-md border border-warning/40 bg-warning/[0.08] px-3 py-2 text-xs text-warning">
          <LockKeyhole className="h-4 w-4 shrink-0" aria-hidden="true" />
          Tax Reserve is locked. Submitting will let the engine demonstrate the
          guardrail by rejecting the spend.
        </div>
      ) : null}

      <div className="flex flex-wrap items-center gap-3">
        <Button onClick={() => void handleRecord()} loading={submitting}>
          <Banknote className="h-4 w-4" aria-hidden="true" />
          Record Expense
        </Button>
      </div>

      {formError ? (
        <StatusBanner tone="danger" title="Execution failed">
          {formError}
        </StatusBanner>
      ) : null}

      {result ? (
        <div className="animate-rise space-y-4">
          {!result.allowed ? (
            <StatusBanner
              tone="danger"
              title="Guardrail blocked — policy violation"
              details={
                <div className="flex flex-wrap items-center gap-2">
                  <Badge tone="danger" icon={LockKeyhole}>
                    {humanDate(result.tx_date)}
                  </Badge>
                  <span className="font-mono text-xs text-muted-foreground">
                    {formatMoney(result.amount, symbol, currency)} →{" "}
                    {result.bucket.replace("_", " ")}
                  </span>
                </div>
              }
            >
              {result.error ??
                "This bucket is protected by policy and cannot be spent from."}
            </StatusBanner>
          ) : result.overspent ? (
            <StatusBanner
              tone="warning"
              title="Overspending alert — bucket went negative"
              details={
                <div className="flex flex-wrap items-center gap-2">
                  <Badge tone="warning">Shortfall</Badge>
                  <span className="font-mono text-xs text-muted-foreground">
                    {formatMoney(result.previous_balance ?? 0, symbol, currency)} →{" "}
                    {formatMoney(result.new_balance ?? 0, symbol, currency)} · gap{" "}
                    {formatMoney(result.shortfall ?? 0, symbol, currency)}
                  </span>
                </div>
              }
            >
              {result.warnings?.length
                ? result.warnings.join(" ")
                : `The ${result.bucket.replace("_", " ")} bucket is now negative.`}
            </StatusBanner>
          ) : (
            <StatusBanner
              tone="success"
              title="Expense recorded"
              details={
                <div className="flex flex-wrap items-center gap-2">
                  <Badge tone="accent">Recorded</Badge>
                  <span className="font-mono text-xs text-muted-foreground">
                    {formatMoney(result.previous_balance ?? 0, symbol, currency)} →{" "}
                    {formatMoney(result.new_balance ?? 0, symbol, currency)}
                  </span>
                </div>
              }
            >
              {formatMoney(result.amount, symbol, currency)} booked to{" "}
              {result.bucket.replace("_", " ")}
              {result.description ? ` · ${result.description}` : ""}.
            </StatusBanner>
          )}

          {balances ? (
            <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
              <StatTile
                label="Tax Reserve"
                value={formatMoney(balances.tax_reserve, symbol, currency)}
                hint="Locked escrow"
              />
              <StatTile
                label="Needs"
                value={formatMoney(balances.needs, symbol, currency)}
              />
              <StatTile
                label="Safety & Growth"
                value={formatMoney(balances.safety_growth, symbol, currency)}
              />
              <StatTile
                label="Wants"
                value={formatMoney(balances.wants, symbol, currency)}
              />
            </div>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}
