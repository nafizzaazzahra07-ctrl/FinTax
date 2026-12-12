/** Formats a monetary amount using the symbol returned by the engine. */
export function formatMoney(
  value: number,
  symbol: string,
  currency: string,
): string {
  const isIdr = currency.toUpperCase() === "IDR";
  const locale = isIdr ? "id-ID" : "en-US";
  const digits = isIdr ? 0 : 2;
  const body = new Intl.NumberFormat(locale, {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  }).format(Math.abs(value));
  return `${value < 0 ? "-" : ""}${symbol}${body}`;
}

/** Plain grouped number, used for audit-log values. */
export function formatNumber(value: number): string {
  return new Intl.NumberFormat("en-US", { maximumFractionDigits: 2 }).format(
    value,
  );
}

export function formatStepValue(value: unknown): string {
  if (typeof value === "number") return formatNumber(value);
  return String(value);
}

export function shareOf(part: number, whole: number): number {
  if (!whole) return 0;
  return part / whole;
}

export function formatPercent(fraction: number): string {
  return `${(fraction * 100).toFixed(1)}%`;
}

/** Local YYYY-MM-DD for date inputs, defaulting to today. */
export function todayISO(): string {
  const now = new Date();
  const local = new Date(now.getTime() - now.getTimezoneOffset() * 60_000);
  return local.toISOString().slice(0, 10);
}

export function humanDate(iso: string | undefined): string {
  if (!iso) return "—";
  const parts = iso.split("-");
  if (parts.length !== 3) return iso;
  return `${parts[2]}/${parts[1]}/${parts[0]}`;
}

/** Turns a raw status token like OVERSPENDING_ALERT into "Overspending alert". */
export function humanizeToken(token: string | undefined): string {
  if (!token) return "—";
  const words = token.replace(/[_-]+/g, " ").trim().toLowerCase();
  return words.charAt(0).toUpperCase() + words.slice(1);
}

export function parseAmount(raw: string): number {
  const cleaned = raw.replace(/[^0-9.-]/g, "");
  const n = Number(cleaned);
  return Number.isFinite(n) ? n : 0;
}
