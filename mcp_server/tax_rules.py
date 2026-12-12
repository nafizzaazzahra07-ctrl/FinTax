"""
tax_rules.py - Deterministic Indonesian individual income tax engine (estimate).
Mesin hitung pajak penghasilan orang pribadi Indonesia yang deterministik (estimasi).

RULES: no LLM here. Pure functions, integer Rupiah, fully unit-tested.
ATURAN: tanpa LLM di sini. Fungsi murni, Rupiah integer, diuji unit penuh.

Two modes / Dua mode:
  1. NPPN        : neto = bruto x norma (no expense deduction)
  2. Bookkeeping : neto = bruto - biaya yang boleh dikurangkan
Then / Lalu: PKP = neto - PTKP -> Pasal 17 UU PPh progressive tariff -> minus tax credit.

ESTIMATE ONLY, not tax advice / HANYA ESTIMASI, bukan nasihat pajak.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field, asdict
from decimal import Decimal, ROUND_DOWN
from pathlib import Path
from typing import Optional

# ---------------------------------------------------------------------------
# Rule constants / Konstanta aturan  (VERIFY against DJP before locking!)
# ---------------------------------------------------------------------------
TAX_RULES_VERSION = "2026.0-draft"

# PTKP: base TK/0 + increments. Source: Pasal 7 UU PPh (as amended by UU HPP) & PMK-101/2016.
# PTKP: dasar TK/0 + tambahan. Cek ulang angka tiap status ke sumber resmi DJP.
PTKP_BASE = 54_000_000          # TK/0 (single, no dependents / belum kawin, tanpa tanggungan)
PTKP_MARRIED_ADD = 4_500_000    # +K (married / kawin)
PTKP_PER_DEPENDENT = 4_500_000  # per dependent, max 3 / per tanggungan, maks 3

# Pasal 17 ayat (1) huruf a UU PPh (UU HPP): (layer upper limit, rate)
BRACKETS: list[tuple[Optional[int], Decimal]] = [
    (60_000_000, Decimal("0.05")),
    (250_000_000, Decimal("0.15")),
    (500_000_000, Decimal("0.25")),
    (5_000_000_000, Decimal("0.30")),
    (None, Decimal("0.35")),  # no upper limit / tanpa batas atas
]

# NPPN only allowed when annual gross < Rp4.8 billion (DJP guidance).
# NPPN hanya boleh jika peredaran bruto setahun < Rp4,8 miliar.
NPPN_GROSS_LIMIT = 4_800_000_000

# Multi-jurisdiction configuration (ID, US, SG) / Konfigurasi multi-yurisdiksi
JURISDICTION_CONFIG: dict[str, dict] = {
    "ID": {
        "currency": "IDR",
        "symbol": "Rp",
        "default_reserve_pct": Decimal("2.5"),
        "tax_free_threshold": PTKP_BASE,  # PTKP TK/0 (Rp54.000.000)
    },
    "US": {
        "currency": "USD",
        "symbol": "$",
        "default_reserve_pct": Decimal("25.0"),  # Estimasi aman IRS Self-Employment + Federal
        "tax_free_threshold": 14_600,
        "standard_deduction": 14_600,            # Single filer estimate
        "self_employment_rate": Decimal("0.153"),
        "self_employment_base_factor": Decimal("0.9235"),
    },
    "SG": {
        "currency": "SGD",
        "symbol": "S$",
        "default_reserve_pct": Decimal("5.0"),
        "tax_free_threshold": 20_000,            # IRAS resident first S$20,000 0% bracket
    },
}

# Simplified US Federal Single brackets (10% <= 11.6k, 12% <= 47.15k, 22% above)
US_FEDERAL_BRACKETS: list[tuple[Optional[int], Decimal]] = [
    (11_600, Decimal("0.10")),
    (47_150, Decimal("0.12")),
    (None, Decimal("0.22")),
]

# Simplified SG IRAS Resident brackets (0% <= 20k, 2% <= 30k, 3.5% <= 40k, 7% <= 80k, 11.5% above)
SG_IRAS_BRACKETS: list[tuple[Optional[int], Decimal]] = [
    (20_000, Decimal("0")),
    (30_000, Decimal("0.02")),
    (40_000, Decimal("0.035")),
    (80_000, Decimal("0.07")),
    (None, Decimal("0.115")),
]

_INTERNATIONAL_DISCLAIMER = "Estimate only, not official tax advice"

_NORMA_FILE = Path(__file__).with_name("norma_data.json")


class TaxRuleError(Exception):
    """Base error / Error dasar."""


class NormaNotAvailableError(TaxRuleError):
    """Norma percentage not filled/verified yet / persentase norma belum diisi."""


class NppnNotAllowedError(TaxRuleError):
    """Gross income exceeds NPPN limit / bruto melewati batas NPPN."""


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def floor_to_thousand(amount: int) -> int:
    """Round DOWN to whole thousands (PKP rounding convention; verify in regulation).
    Bulatkan ke BAWAH ke ribuan penuh (konvensi PKP; cek di regulasi)."""
    return (amount // 1000) * 1000 if amount > 0 else 0


def _mul_floor(amount: int, rate: Decimal) -> int:
    """amount x rate with Decimal, floored to whole Rupiah. Hindari float."""
    return int((Decimal(amount) * rate).to_integral_value(rounding=ROUND_DOWN))


def ptkp_for(status: str) -> int:
    """Return PTKP for status like TK/0, K/2 (dependents 0-3).
    Kembalikan PTKP untuk status seperti TK/0, K/2 (tanggungan 0-3).
    NOTE: K/I (spouse income combined) is out of scope for MVP."""
    m = re.fullmatch(r"(TK|K)/([0-3])", status.strip().upper())
    if not m:
        raise ValueError(f"Invalid PTKP status '{status}'. Use TK/0..TK/3 or K/0..K/3.")
    kind, deps = m.group(1), int(m.group(2))
    return PTKP_BASE + (PTKP_MARRIED_ADD if kind == "K" else 0) + PTKP_PER_DEPENDENT * deps


def _require_non_negative_int(value: int, name: str) -> int:
    """Validate strict non-negative integer monetary input (reject bool and float)."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{name} must be an integer amount, got {type(value).__name__}.")
    if value < 0:
        raise ValueError(f"{name} must be >= 0.")
    return value


def get_jurisdiction_config(country_code: str = "ID") -> tuple[str, dict]:
    """Validate and return (normalized_code, config) from JURISDICTION_CONFIG."""
    if not isinstance(country_code, str) or not country_code.strip():
        raise ValueError("country_code must be a non-empty string.")
    code = country_code.strip().upper()
    if code not in JURISDICTION_CONFIG:
        supported = ", ".join(JURISDICTION_CONFIG.keys())
        raise ValueError(f"Unsupported country_code '{country_code}'. Supported: {supported}.")
    return code, JURISDICTION_CONFIG[code]


def _apply_progressive_brackets(
    taxable_amount: int,
    brackets: list[tuple[Optional[int], Decimal]],
) -> tuple[int, list[dict]]:
    """Apply progressive marginal brackets using Decimal floor rounding.
    Terapkan tarif progresif berlapis dengan pembulatan ke bawah berbasis Decimal."""
    if taxable_amount < 0:
        raise ValueError("taxable_amount must be >= 0")
    remaining, lower, total, breakdown = taxable_amount, 0, 0, []
    for upper, rate in brackets:
        if remaining <= 0:
            break
        span = remaining if upper is None else min(remaining, upper - lower)
        layer_tax = _mul_floor(span, rate)
        breakdown.append({"from": lower, "to": upper, "rate": str(rate), "taxable": span, "tax": layer_tax})
        total += layer_tax
        remaining -= span
        lower = upper if upper is not None else lower
    return total, breakdown


def progressive_tax(pkp: int) -> tuple[int, list[dict]]:
    """Apply Pasal 17 layers. Returns (tax, per-layer breakdown).
    Terapkan lapisan Pasal 17. Mengembalikan (pajak, rincian per lapisan)."""
    if pkp < 0:
        raise ValueError("PKP must be >= 0")
    return _apply_progressive_brackets(pkp, BRACKETS)


def _load_norma() -> dict:
    with open(_NORMA_FILE, encoding="utf-8") as f:
        return json.load(f)


def list_professions() -> list[dict]:
    """Professions + whether norma is verified / profesi + status verifikasi norma."""
    return [
        {"code": p["code"], "label": p["label"], "verified": p["verified"],
         "has_norma": any(v is not None for v in p["norma_pct"].values())}
        for p in _load_norma()["professions"]
    ]


def get_norma(profession_code: str, region_group: str) -> tuple[Decimal, bool]:
    """Look up norma %. Returns (rate, verified). Raises if missing -> never guess.
    Cari norma %. Mengembalikan (rate, terverifikasi). Error jika kosong."""
    data = _load_norma()
    prof = next((p for p in data["professions"] if p["code"] == profession_code), None)
    if prof is None:
        raise NormaNotAvailableError(f"Unknown profession '{profession_code}'")
    pct = prof["norma_pct"].get(region_group)
    if pct is None:
        raise NormaNotAvailableError(
            f"Norma for '{profession_code}' / '{region_group}' is empty. "
            "Fill norma_data.json from PER-17/PJ/2015 Lampiran I."
        )
    return Decimal(str(pct)) / Decimal(100), bool(prof.get("verified"))


# ---------------------------------------------------------------------------
# Result object / Objek hasil
# ---------------------------------------------------------------------------
@dataclass
class TaxResult:
    mode: str
    gross: int
    neto: int
    ptkp_status: str
    ptkp: int
    pkp: int
    tax_before_credit: int
    tax_credit: int
    tax_payable: int          # negative = overpaid / negatif = lebih bayar
    position: str             # KURANG_BAYAR | NIHIL | LEBIH_BAYAR
    brackets: list = field(default_factory=list)
    steps: list = field(default_factory=list)      # audit trail for the UI timeline
    warnings: list = field(default_factory=list)
    rules_version: str = TAX_RULES_VERSION

    def to_dict(self) -> dict:
        return asdict(self)


def _finish(mode, gross, neto, status, credit, steps, warnings) -> TaxResult:
    """Shared tail: neto -> PKP -> tax -> credit. / Bagian akhir yang sama untuk kedua mode."""
    ptkp = ptkp_for(status)
    pkp = floor_to_thousand(max(neto - ptkp, 0))
    steps.append({"step": "PTKP", "formula": f"{status}", "value": ptkp})
    steps.append({"step": "PKP", "formula": "max(neto - PTKP, 0), floored to thousand", "value": pkp})
    tax, brackets = progressive_tax(pkp)
    steps.append({"step": "Pasal 17 tax", "formula": "progressive layers", "value": tax})
    payable = tax - credit
    steps.append({"step": "Tax payable", "formula": "tax - credit (bukti potong)", "value": payable})
    position = "KURANG_BAYAR" if payable > 0 else ("LEBIH_BAYAR" if payable < 0 else "NIHIL")
    return TaxResult(mode, gross, neto, status.upper(), ptkp, pkp, tax, credit, payable,
                     position, brackets, steps, warnings)


# ---------------------------------------------------------------------------
# Mode 1: NPPN
# ---------------------------------------------------------------------------
def calculate_nppn_tax(
    gross_income: int,
    ptkp_status: str,
    profession_code: Optional[str] = None,
    region_group: str = "provincial_capitals_10",
    norm_rate: Optional[float] = None,
    tax_credit: int = 0,
) -> TaxResult:
    """NPPN mode: neto = gross x norma. norm_rate (0-1) is a manual override for testing.
    Mode NPPN: neto = bruto x norma. norm_rate (0-1) = override manual untuk uji."""
    if gross_income < 0 or tax_credit < 0:
        raise ValueError("gross_income and tax_credit must be >= 0")
    if gross_income >= NPPN_GROSS_LIMIT:
        raise NppnNotAllowedError("Gross >= Rp4.8 billion: NPPN not allowed, use bookkeeping.")
    warnings, steps = [], []
    if norm_rate is not None:
        rate = Decimal(str(norm_rate))
        warnings.append("Manual norma override used - not from DJP annex.")
    else:
        if not profession_code:
            raise NormaNotAvailableError("profession_code required when norm_rate is not given")
        rate, verified = get_norma(profession_code, region_group)
        if not verified:
            warnings.append(f"Norma for '{profession_code}' is NOT yet verified against the official "
                            "PER-17/PJ/2015 annex. / Norma belum diverifikasi ke lampiran resmi.")
    neto = _mul_floor(gross_income, rate)
    steps.append({"step": "Gross", "formula": "sum of taxable income", "value": gross_income})
    steps.append({"step": "Neto (NPPN)", "formula": f"gross x {rate}", "value": neto})
    return _finish("NPPN", gross_income, neto, ptkp_status, tax_credit, steps, warnings)


# ---------------------------------------------------------------------------
# Mode 2: Bookkeeping / Pembukuan
# ---------------------------------------------------------------------------
def calculate_bookkeeping_tax(
    gross_income: int,
    deductible_expenses: int,
    ptkp_status: str,
    tax_credit: int = 0,
) -> TaxResult:
    """Bookkeeping mode: neto = gross - deductible expenses (loss -> neto floored at 0 for PKP).
    Mode pembukuan: neto = bruto - biaya (rugi -> PKP tetap 0)."""
    if min(gross_income, deductible_expenses, tax_credit) < 0:
        raise ValueError("amounts must be >= 0")
    neto = gross_income - deductible_expenses
    warnings = ["Bookkeeping mode requires proper books & receipts (pembukuan)."]
    steps = [
        {"step": "Gross", "formula": "sum of taxable income", "value": gross_income},
        {"step": "Deductible expenses", "formula": "sum of verified business costs", "value": deductible_expenses},
        {"step": "Neto (bookkeeping)", "formula": "gross - expenses", "value": neto},
    ]
    return _finish("BOOKKEEPING", gross_income, neto, ptkp_status, tax_credit, steps, warnings)


# ---------------------------------------------------------------------------
# Comparison / Perbandingan
# ---------------------------------------------------------------------------
def compare_modes(
    gross_income: int,
    deductible_expenses: int,
    ptkp_status: str,
    profession_code: Optional[str] = None,
    region_group: str = "provincial_capitals_10",
    norm_rate: Optional[float] = None,
    tax_credit: int = 0,
) -> dict:
    """Run both modes, recommend the lower tax. / Jalankan dua mode, sarankan pajak lebih rendah."""
    book = calculate_bookkeeping_tax(gross_income, deductible_expenses, ptkp_status, tax_credit)
    out: dict = {"bookkeeping": book.to_dict(), "nppn": None, "nppn_error": None, "recommendation": None}
    try:
        nppn = calculate_nppn_tax(gross_income, ptkp_status, profession_code, region_group, norm_rate, tax_credit)
        out["nppn"] = nppn.to_dict()
        better = "NPPN" if nppn.tax_before_credit <= book.tax_before_credit else "BOOKKEEPING"
        diff = abs(nppn.tax_before_credit - book.tax_before_credit)
        out["recommendation"] = {
            "mode": better,
            "saving": diff,
            "caveat": "NPPN must be notified to DJP within the first 3 months of the tax year; "
                      "bookkeeping needs complete records. / NPPN wajib diberitahukan ke DJP "
                      "maks. 3 bulan sejak awal tahun pajak; pembukuan butuh catatan lengkap.",
        }
    except TaxRuleError as e:
        out["nppn_error"] = str(e)
    out["disclaimer"] = "Estimate only, not tax advice. / Hanya estimasi, bukan nasihat pajak."
    return out


# ---------------------------------------------------------------------------
# Multi-jurisdiction freelance tax estimator (ID, US, SG)
# ---------------------------------------------------------------------------
def _tax_position(tax_payable: int) -> str:
    """Map integer tax_payable to standardized international position."""
    if tax_payable > 0:
        return "TAX_DUE"
    if tax_payable < 0:
        return "REFUND"
    return "ZERO"


def calculate_international_freelance_tax(
    country_code: str,
    gross_income: int,
    deductible_expenses: int = 0,
    tax_credit: int = 0,
) -> dict:
    """Deterministic annual freelance tax estimate for ID, US, or SG (int + Decimal only).
    Estimasi pajak tahunan freelancer yang deterministik untuk ID, US, atau SG."""
    code, cfg = get_jurisdiction_config(country_code)
    gross = _require_non_negative_int(gross_income, "gross_income")
    expenses = _require_non_negative_int(deductible_expenses, "deductible_expenses")
    credit = _require_non_negative_int(tax_credit, "tax_credit")

    if code == "ID":
        # Delegasikan ke NPPN default (it_consultant 50% norma, PTKP TK/0)
        id_res = calculate_nppn_tax(
            gross_income=gross,
            ptkp_status="TK/0",
            profession_code="it_consultant",
            tax_credit=credit,
        )
        steps = list(id_res.steps)
        if expenses > 0:
            steps.append({
                "step": "Deductible expenses note",
                "formula": "NPPN 50% norma ignores itemized expenses",
                "value": expenses,
            })
        return {
            "country_code": code,
            "currency": cfg["currency"],
            "symbol": cfg["symbol"],
            "gross_income": gross,
            "deductible_expenses": expenses,
            "taxable_income": id_res.pkp,
            "tax_before_credit": id_res.tax_before_credit,
            "tax_credit": credit,
            "tax_payable": id_res.tax_payable,
            "position": _tax_position(id_res.tax_payable),
            "brackets": id_res.brackets,
            "steps": steps,
            "warnings": id_res.warnings,
            "rules_version": TAX_RULES_VERSION,
            "disclaimer": _INTERNATIONAL_DISCLAIMER,
        }

    if code == "US":
        # IRS Schedule C net profit -> SE tax (92.35% * 15.3%) -> 1/2 SE deduction -> std deduction -> Federal
        net_profit = max(gross - expenses, 0)
        se_taxable = _mul_floor(net_profit, cfg["self_employment_base_factor"])
        se_tax = _mul_floor(se_taxable, cfg["self_employment_rate"])
        agi_after_half_se = max(net_profit - (se_tax // 2), 0)
        std_deduction = cfg["standard_deduction"]
        federal_taxable = max(agi_after_half_se - std_deduction, 0)
        federal_tax, brackets = _apply_progressive_brackets(federal_taxable, US_FEDERAL_BRACKETS)
        total_tax = se_tax + federal_tax
        payable = total_tax - credit
        steps = [
            {"step": "Gross income", "formula": "annual freelance gross (USD)", "value": gross},
            {"step": "Net profit", "formula": "max(gross - deductible_expenses, 0)", "value": net_profit},
            {"step": "SE taxable base", "formula": "floor(net_profit * 0.9235)", "value": se_taxable},
            {"step": "Self-employment tax", "formula": "floor(se_taxable * 0.153)", "value": se_tax},
            {"step": "AGI after 1/2 SE deduction", "formula": "max(net_profit - (se_tax // 2), 0)", "value": agi_after_half_se},
            {"step": "Federal taxable income", "formula": f"max(agi - {std_deduction}, 0)", "value": federal_taxable},
            {"step": "Federal income tax", "formula": "progressive Single brackets (10%/12%/22%)", "value": federal_tax},
            {"step": "Tax before credit", "formula": "self_employment_tax + federal_tax", "value": total_tax},
            {"step": "Tax payable", "formula": "tax_before_credit - tax_credit", "value": payable},
        ]
        return {
            "country_code": code,
            "currency": cfg["currency"],
            "symbol": cfg["symbol"],
            "gross_income": gross,
            "deductible_expenses": expenses,
            "net_profit": net_profit,
            "se_taxable": se_taxable,
            "self_employment_tax": se_tax,
            "agi_after_half_se": agi_after_half_se,
            "taxable_income": federal_taxable,
            "federal_tax": federal_tax,
            "tax_before_credit": total_tax,
            "tax_credit": credit,
            "tax_payable": payable,
            "position": _tax_position(payable),
            "brackets": brackets,
            "steps": steps,
            "rules_version": TAX_RULES_VERSION,
            "disclaimer": _INTERNATIONAL_DISCLAIMER,
        }

    # code == "SG": IRAS Resident chargeable income -> 0%/2%/3.5%/7%/11.5% brackets
    chargeable_income = max(gross - expenses, 0)
    tax_before_credit, brackets = _apply_progressive_brackets(chargeable_income, SG_IRAS_BRACKETS)
    payable = tax_before_credit - credit
    steps = [
        {"step": "Gross income", "formula": "annual freelance gross (SGD)", "value": gross},
        {"step": "Chargeable income", "formula": "max(gross - deductible_expenses, 0)", "value": chargeable_income},
        {"step": "IRAS resident tax", "formula": "progressive brackets (0%/2%/3.5%/7%/11.5%)", "value": tax_before_credit},
        {"step": "Tax payable", "formula": "tax_before_credit - tax_credit", "value": payable},
    ]
    return {
        "country_code": code,
        "currency": cfg["currency"],
        "symbol": cfg["symbol"],
        "gross_income": gross,
        "deductible_expenses": expenses,
        "taxable_income": chargeable_income,
        "tax_before_credit": tax_before_credit,
        "tax_credit": credit,
        "tax_payable": payable,
        "position": _tax_position(payable),
        "brackets": brackets,
        "steps": steps,
        "rules_version": TAX_RULES_VERSION,
        "disclaimer": _INTERNATIONAL_DISCLAIMER,
    }
