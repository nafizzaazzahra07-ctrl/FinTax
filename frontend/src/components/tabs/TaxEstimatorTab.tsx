import { useState } from "react";
import { Calculator, CircleAlert, Receipt } from "lucide-react";
import { countryMeta, useLedger } from "../../state/LedgerContext";
import { resolveMoney } from "../../lib/money";
import {
  formatMoney,
  formatNumber,
  humanizeToken,
  parseAmount,
} from "../../lib/format";
import type { TaxEstimate } from "../../lib/types";
import type { BadgeTone } from "../ui/Badge";
import { Badge } from "../ui/Badge";
import { Button } from "../ui/Button";
import { Field, inputBase } from "../ui/Field";
import { PanelHeader } from "../ui/Panel";
import { StatusBanner } from "../ui/StatusBanner";
import { LineItem, StatTile } from "../ui/rows";

function positionTone(position: string): BadgeTone {
  if (position === "TAX_DUE") return "danger";
  if (position === "REFUND") return "info";
  return "accent";
}

export function TaxEstimatorTab() {
  const { country, status, runTool } = useLedger();
  const { symbol, currency } = resolveMoney(
    status,
    country,
    countryMeta(country).currency,
  );

  const [grossIncome, setGrossIncome] = useState("");
  const [expenses, setExpenses] = useState("");
  const [taxCredit, setTaxCredit] = useState("");
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [formError, setFormError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [estimate, setEstimate] = useState<TaxEstimate | null>(null);

  const grossNum = parseAmount(grossIncome);

  const handleCalculate = async () => {
    const nextErrors: Record<string, string> = {};
    if (grossNum <= 0)
      nextErrors.gross = "Enter your annual gross income to estimate tax.";
    setErrors(nextErrors);
    if (Object.keys(nextErrors).length) return;

    setSubmitting(true);
    setFormError(null);
    try {
      const result = await runTool<TaxEstimate>("calculate_global_freelance_tax", {
        country_code: country,
        gross_income: grossNum,
        deductible_expenses: parseAmount(expenses),
        tax_credit: parseAmount(taxCredit),
      });
      setEstimate(result);
    } catch (err) {
      setFormError(
        err instanceof Error ? err.message : "The engine rejected the estimate.",
      );
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="space-y-5">
      <PanelHeader
        icon={Calculator}
        title="Global Freelance Tax Estimator"
        subtitle={`Deterministic estimate for ${countryMeta(country).name} (${country})`}
        className="px-0 pt-0"
      />

      <div className="grid gap-4 sm:grid-cols-3">
        <Field
          id="tax-gross"
          label="Annual Gross Income"
          required
          error={errors.gross}
          hint={
            grossNum > 0
              ? `≈ ${formatMoney(grossNum, symbol, currency)}`
              : "Total invoiced for the year."
          }
        >
          {({ describedBy, invalid }) => (
            <input
              id="tax-gross"
              type="text"
              inputMode="decimal"
              autoComplete="off"
              placeholder="0"
              value={grossIncome}
              onChange={(event) => setGrossIncome(event.target.value)}
              aria-describedby={describedBy}
              aria-invalid={invalid || undefined}
              className={inputBase}
            />
          )}
        </Field>

        <Field
          id="tax-expenses"
          label="Deductible Business Expenses"
          hint="Costs, if the jurisdiction allows itemised deductions."
        >
          {({ describedBy }) => (
            <input
              id="tax-expenses"
              type="text"
              inputMode="decimal"
              autoComplete="off"
              placeholder="0"
              value={expenses}
              onChange={(event) => setExpenses(event.target.value)}
              aria-describedby={describedBy}
              className={inputBase}
            />
          )}
        </Field>

        <Field
          id="tax-credit"
          label="Collected Tax Credits"
          hint="Withholding already remitted by clients."
        >
          {({ describedBy }) => (
            <input
              id="tax-credit"
              type="text"
              inputMode="decimal"
              autoComplete="off"
              placeholder="0"
              value={taxCredit}
              onChange={(event) => setTaxCredit(event.target.value)}
              aria-describedby={describedBy}
              className={inputBase}
            />
          )}
        </Field>
      </div>

      <div className="flex flex-wrap items-center gap-3">
        <Button onClick={() => void handleCalculate()} loading={submitting}>
          <Calculator className="h-4 w-4" aria-hidden="true" />
          Calculate Tax
        </Button>
      </div>

      {formError ? (
        <StatusBanner tone="danger" title="Calculation failed">
          {formError}
        </StatusBanner>
      ) : null}

      {estimate ? (
        <div className="animate-rise space-y-5">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h3 className="text-sm font-semibold text-foreground">
              Estimate result
            </h3>
            <Badge tone={positionTone(estimate.position)}>
              {humanizeToken(estimate.position)}
            </Badge>
          </div>

          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <StatTile
              label="Taxable Income"
              value={formatMoney(estimate.taxable_income, symbol, currency)}
            />
            <StatTile
              label="Tax Before Credit"
              value={formatMoney(estimate.tax_before_credit, symbol, currency)}
            />
            <StatTile
              label="Tax Credit"
              icon={Receipt}
              tone="accent"
              value={formatMoney(estimate.tax_credit, symbol, currency)}
            />
            <StatTile
              label={
                estimate.position === "REFUND" ? "Refund Due" : "Tax Payable"
              }
              tone={estimate.position === "TAX_DUE" ? "danger" : "accent"}
              value={formatMoney(estimate.tax_payable, symbol, currency)}
            />
          </div>

          {estimate.steps?.length ? (
            <div className="rounded-lg border border-border/60 bg-surface/60 p-4">
              <p className="mb-2 text-[11px] font-semibold uppercase tracking-wider text-muted-foreground">
                Calculation steps
              </p>
              <ol className="space-y-2">
                {estimate.steps.map((step, index) => (
                  <li
                    key={`${step.step}-${index}`}
                    className="flex items-start justify-between gap-4 border-b border-border/40 pb-2 last:border-0 last:pb-0"
                  >
                    <span className="flex items-start gap-2.5">
                      <span className="mt-0.5 flex h-5 w-5 shrink-0 items-center justify-center rounded-full border border-border/70 bg-surface-2 font-mono text-[10px] text-muted-foreground">
                        {index + 1}
                      </span>
                      <span>
                        <span className="block text-xs font-medium text-foreground">
                          {step.step}
                        </span>
                        {step.formula ? (
                          <span className="block font-mono text-[11px] text-muted-foreground">
                            {step.formula}
                          </span>
                        ) : null}
                      </span>
                    </span>
                    <span className="shrink-0 font-mono text-sm tabular-nums text-foreground">
                      {typeof step.value === "number"
                        ? formatNumber(step.value)
                        : step.value}
                    </span>
                  </li>
                ))}
              </ol>
            </div>
          ) : null}

          {estimate.brackets?.length ? (
            <div className="overflow-hidden rounded-lg border border-border/60">
              <table className="w-full text-sm">
                <caption className="sr-only">
                  Progressive tax brackets applied to this estimate
                </caption>
                <thead>
                  <tr className="bg-surface-2/60 text-[11px] uppercase tracking-wider text-muted-foreground">
                    <th scope="col" className="px-3 py-2 text-left font-semibold">
                      Band
                    </th>
                    <th scope="col" className="px-3 py-2 text-right font-semibold">
                      Rate
                    </th>
                    <th scope="col" className="px-3 py-2 text-right font-semibold">
                      Taxable
                    </th>
                    <th scope="col" className="px-3 py-2 text-right font-semibold">
                      Tax
                    </th>
                  </tr>
                </thead>
                <tbody className="font-mono tabular-nums">
                  {estimate.brackets.map((bracket, index) => (
                    <tr
                      key={`${bracket.from}-${index}`}
                      className="border-t border-border/40 even:bg-surface-2/25"
                    >
                      <td className="px-3 py-2 text-left text-muted-foreground">
                        {formatNumber(bracket.from)} – {formatNumber(bracket.to)}
                      </td>
                      <td className="px-3 py-2 text-right text-foreground">
                        {(Number(bracket.rate) * 100).toFixed(0)}%
                      </td>
                      <td className="px-3 py-2 text-right text-foreground">
                        {formatNumber(bracket.taxable)}
                      </td>
                      <td className="px-3 py-2 text-right text-foreground">
                        {formatNumber(bracket.tax)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : null}

          <div className="rounded-md border border-border/60 bg-surface/60 px-3 py-2">
            <LineItem
              label="Gross income"
              value={formatMoney(estimate.gross_income, symbol, currency)}
            />
            <LineItem
              label="Deductible business expenses"
              value={formatMoney(estimate.deductible_expenses, symbol, currency)}
            />
            <LineItem
              emphasis
              label="Tax payable"
              tone={estimate.position === "TAX_DUE" ? "danger" : "accent"}
              value={formatMoney(estimate.tax_payable, symbol, currency)}
            />
          </div>

          {estimate.warnings?.length ? (
            <StatusBanner
              tone="warning"
              title="Estimator warnings"
              details={
                <ul className="list-disc space-y-1 pl-4">
                  {estimate.warnings.map((warning, index) => (
                    <li key={index}>{warning}</li>
                  ))}
                </ul>
              }
            />
          ) : null}

          <p className="flex items-start gap-2 text-[11px] leading-relaxed text-muted-foreground">
            <CircleAlert className="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden="true" />
            <span>
              {estimate.disclaimer ?? "Estimate only, not official tax advice."}
              {estimate.rules_version
                ? ` · rules ${estimate.rules_version}`
                : ""}
            </span>
          </p>
        </div>
      ) : null}
    </div>
  );
}
