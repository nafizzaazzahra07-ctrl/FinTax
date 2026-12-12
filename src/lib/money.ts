import type { CountryCode, WalletStatus } from "./types";

/** Used before the ledger status loads, so money still renders correctly. */
export const FALLBACK_SYMBOL: Record<CountryCode, string> = {
  ID: "Rp",
  US: "$",
  SG: "S$",
};

export function resolveMoney(
  status: WalletStatus | null,
  country: CountryCode,
  fallbackCurrency: string,
): { symbol: string; currency: string } {
  return {
    symbol: status?.symbol ?? FALLBACK_SYMBOL[country],
    currency: status?.currency ?? fallbackCurrency,
  };
}
