export type CountryCode = "ID" | "US" | "SG";

export type IncomeCategory = "non_taxable" | "taxable_withheld" | "taxable_gross";

export type ExpenseBucket = "needs" | "wants" | "safety_growth" | "tax_reserve";

export interface Balances {
  tax_reserve: number;
  needs: number;
  safety_growth: number;
  wants: number;
}

export interface WalletStatus {
  country_code: string;
  currency: string;
  symbol: string;
  balances: Balances;
  safe_to_spend: number;
  tax_credit_collected: number;
  ytd_taxable_gross: number;
  tax_free_threshold: number;
  threshold_distance: number;
  threshold_remaining: number;
  threshold_excess: number;
  threshold_status: string;
  ptkp_tk0_limit?: number;
  ptkp_remaining?: number;
  ptkp_status?: string;
  pending_proposals_count: number;
  disclaimer?: string;
  activity_log?: string[];
}

export interface AllocationProposal {
  proposal_id: string;
  country_code: string;
  currency: string;
  symbol: string;
  status: string;
  requires_approval: boolean;
  income_category: IncomeCategory;
  amount: number;
  withheld_tax: number;
  reserve_rate_pct: string;
  tax_reserve_add: number;
  tax_credit_add: number;
  ytd_gross_add: number;
  net_disposable: number;
  allocation: Balances;
  description?: string;
  tx_date?: string;
  current_balances?: Balances;
  activity_log?: string[];
}

export interface AuthorizationResult {
  proposal_id: string;
  country_code: string;
  currency: string;
  symbol: string;
  status: string;
  approved: boolean;
  applied_allocation: Balances | null;
  balances: Balances;
  tax_credit_collected: number;
  ytd_taxable_gross: number;
  activity_log?: string[];
}

export interface ExpenseResult {
  country_code: string;
  currency: string;
  symbol: string;
  status: string;
  allowed: boolean;
  bucket: ExpenseBucket;
  amount: number;
  description?: string;
  tx_date?: string;
  error?: string;
  previous_balance?: number;
  new_balance?: number;
  overspent?: boolean;
  shortfall?: number;
  warnings?: string[];
  balances: Balances;
  activity_log?: string[];
}

export interface TaxStep {
  step: string;
  formula?: string;
  value: number | string;
}

export interface TaxBracket {
  from: number;
  to: number;
  rate: string;
  taxable: number;
  tax: number;
}

export interface TaxEstimate {
  country_code: string;
  currency: string;
  symbol: string;
  gross_income: number;
  deductible_expenses: number;
  taxable_income: number;
  tax_before_credit: number;
  tax_credit: number;
  tax_payable: number;
  position: string;
  brackets?: TaxBracket[];
  steps?: TaxStep[];
  warnings?: string[];
  rules_version?: string;
  disclaimer?: string;
  activity_log?: string[];
}
