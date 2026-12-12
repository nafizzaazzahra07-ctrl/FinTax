"""
classify_rules.py - First-pass keyword classifier (cheap, explainable, deterministic).
Klasifikasi tahap-1 berbasis kata kunci (murah, bisa dijelaskan, deterministik).

Anything not matched with high confidence goes to the LLM, then to human review.
Yang tidak cocok dengan keyakinan tinggi diteruskan ke LLM, lalu ke review manusia.
"""
from __future__ import annotations
from dataclasses import dataclass, asdict

TAXABLE = "TAXABLE_INCOME"
NON_TAXABLE = "NON_TAXABLE"
DEDUCTIBLE = "DEDUCTIBLE_EXPENSE"
PERSONAL = "PERSONAL_EXPENSE"
FOREIGN = "FOREIGN_CURRENCY_REVIEW"
SALES = "ONLINE_SALES_REVIEW"
UNKNOWN = "NEEDS_AI"          # rules could not decide -> AI pass / aturan tak bisa memutuskan -> AI
REVIEW = "NEEDS_REVIEW"       # AI/rules not confident -> human / tidak yakin -> manusia
LABELS = [TAXABLE, NON_TAXABLE, DEDUCTIBLE, PERSONAL, FOREIGN, SALES, REVIEW]
RULE_ACCEPT = 0.70            # min confidence to accept without AI / ambang terima tanpa AI

# (keywords, label, confidence, reason)  - order matters / urutan berpengaruh
_CREDIT_RULES = [
    (("SHOPEE", "TOKOPEDIA", "TIKTOK SHOP", "LAZADA", "PEMBELIAN", "ORDER"), SALES, 0.75,
     "Looks like online-shop sales: outside freelance NPPN scope, review separately."),
    (("GAJI", "SALARY", "PAYROLL"), NON_TAXABLE, 0.80,
     "Employment salary is taxed via employer slip, not freelance income."),
    (("BUNGA", "INTEREST", "JASA GIRO"), NON_TAXABLE, 0.75,
     "Bank interest: separate (final) treatment, not freelance income. Verify."),
    (("REIMBURS", "GANTI BIAYA", "REFUND", "PENGEMBALIAN"), NON_TAXABLE, 0.80,
     "Looks like cost reimbursement/refund, not income. Verify with invoice."),
    (("PINDAH BUKU", "TRF ANTAR", "TOPUP", "TOP UP", "TARIK TUNAI"), NON_TAXABLE, 0.90,
     "Own-account transfer / top-up."),
    (("INVOICE", "INV ", "PROJECT", "PROYEK", "FEE", "JASA", "PAYOUT", "HONOR"), TAXABLE, 0.85,
     "Keyword suggests payment for services."),
]
_DEBIT_RULES = [
    (("HOSTING", "DOMAIN", "SOFTWARE", "SUBSCRIPTION", "FIGMA", "ADOBE", "CLOUD", "KUOTA"), DEDUCTIBLE, 0.75,
     "Work tool/software cost (only counts in bookkeeping mode)."),
    (("PINDAH BUKU", "TRF ANTAR", "TOPUP", "TOP UP"), NON_TAXABLE, 0.85, "Own-account movement."),
    (("KOPI", "CAFE", "RESTO", "GRAB", "GOJEK", "SHOPEE", "TOKOPEDIA", "NETFLIX"), PERSONAL, 0.70,
     "Typical personal spending."),
]
_FOREIGN_MARKERS = ("USD", "SGD", "EUR", "AUD", "UPWORK", "PAYPAL", "WISE", "PAYONEER")


@dataclass
class Classification:
    label: str
    confidence: float
    reason: str
    source: str  # "rule" | "ai" | "human"

    def to_dict(self) -> dict:
        return asdict(self)


def classify_transaction_rules(description: str, amount: int, tx_type: str) -> Classification:
    """tx_type: 'CR' (money in) or 'DB' (money out). / 'CR' masuk, 'DB' keluar."""
    text = description.upper()
    tx_type = tx_type.strip().upper()
    if tx_type not in ("CR", "DB"):
        raise ValueError("tx_type must be 'CR' or 'DB'")
    if any(m in text for m in _FOREIGN_MARKERS):
        return Classification(FOREIGN, 0.60,
                              "Foreign currency: convert with official tax rate (KMK) and review.", "rule")
    for keywords, label, conf, reason in (_CREDIT_RULES if tx_type == "CR" else _DEBIT_RULES):
        if any(k in text for k in keywords):
            return Classification(label, conf, reason, "rule")
    return Classification(UNKNOWN, 0.0, "No confident rule match; send to AI.", "rule")
