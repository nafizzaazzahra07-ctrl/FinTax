"""Hand-calculated test cases / Kasus uji dihitung manual. Run: pytest -q"""
import pytest
from mcp_server import tax_rules as tr
from mcp_server.classify_rules import classify_transaction_rules, TAXABLE, NON_TAXABLE, FOREIGN, UNKNOWN


@pytest.mark.parametrize("pkp,expected", [
    (0, 0),
    (60_000_000, 3_000_000),
    (100_000_000, 9_000_000),            # 3M + 15% x 40M
    (300_000_000, 44_000_000),           # 3M + 28.5M + 25% x 50M
    (600_000_000, 124_000_000),          # 94M + 30% x 100M
    (6_000_000_000, 1_794_000_000),      # 94M + 1.35B + 35% x 1B
])
def test_progressive_tax(pkp, expected):
    assert tr.progressive_tax(pkp)[0] == expected


@pytest.mark.parametrize("status,expected", [
    ("TK/0", 54_000_000), ("K/0", 58_500_000), ("TK/3", 67_500_000),
    ("K/2", 67_500_000), ("k/3", 72_000_000),
])
def test_ptkp(status, expected):
    assert tr.ptkp_for(status) == expected


def test_ptkp_invalid():
    with pytest.raises(ValueError):
        tr.ptkp_for("X/9")


def test_pkp_rounding_down():
    assert tr.floor_to_thousand(146_123_456) == 146_123_000


def test_nppn_manual_norm():
    r = tr.calculate_nppn_tax(400_000_000, "TK/0", norm_rate=0.5)  # neto 200M, PKP 146M
    assert (r.neto, r.pkp, r.tax_payable) == (200_000_000, 146_000_000, 15_900_000)
    assert r.warnings  # override must be flagged


def test_income_below_ptkp_is_zero():
    r = tr.calculate_nppn_tax(45_000_000, "TK/0", norm_rate=0.5)
    assert r.pkp == 0 and r.tax_payable == 0 and r.position == "NIHIL"


def test_bookkeeping():
    r = tr.calculate_bookkeeping_tax(400_000_000, 100_000_000, "TK/0")  # PKP 246M
    assert r.tax_payable == 30_900_000


def test_tax_credit_and_overpaid():
    assert tr.calculate_nppn_tax(400_000_000, "TK/0", norm_rate=0.5, tax_credit=5_000_000).tax_payable == 10_900_000
    r = tr.calculate_nppn_tax(400_000_000, "TK/0", norm_rate=0.5, tax_credit=20_000_000)
    assert r.position == "LEBIH_BAYAR" and r.tax_payable == -4_100_000


def test_nppn_limit():
    with pytest.raises(tr.NppnNotAllowedError):
        tr.calculate_nppn_tax(4_800_000_000, "TK/0", norm_rate=0.5)


def test_norma_not_filled_never_guessed():
    with pytest.raises(tr.NormaNotAvailableError):
        tr.calculate_nppn_tax(100_000_000, "TK/0", profession_code="writer")


def test_norma_lookup_flags_unverified():
    r = tr.calculate_nppn_tax(100_000_000, "TK/0", profession_code="designer")  # 32% in 10 capitals
    assert r.neto == 32_000_000 and any("NOT yet verified" in w for w in r.warnings)
    assert tr.calculate_nppn_tax(100_000_000, "TK/0", "designer", "other_regions").neto == 29_000_000


def test_compare_modes_recommends_lower():
    out = tr.compare_modes(400_000_000, 100_000_000, "TK/0", norm_rate=0.5)
    assert out["recommendation"]["mode"] == "NPPN" and out["recommendation"]["saving"] == 15_000_000


def test_compare_modes_without_norma_still_returns_bookkeeping():
    out = tr.compare_modes(400_000_000, 100_000_000, "TK/0", profession_code="writer")
    assert out["nppn"] is None and out["nppn_error"] and out["bookkeeping"]["tax_payable"] == 30_900_000


def test_classifier():
    assert classify_transaction_rules("INVOICE PROJECT ABC", 5_000_000, "CR").label == TAXABLE
    assert classify_transaction_rules("REIMBURSE TIKET PESAWAT", 2_000_000, "CR").label == NON_TAXABLE
    assert classify_transaction_rules("USD 500 - Upwork Payout", 8_000_000, "CR").label == FOREIGN
    assert classify_transaction_rules("TRF BUDI", 100_000, "CR").label == UNKNOWN


def test_international_freelance_tax_id():
    res = tr.calculate_international_freelance_tax("id", 400_000_000)
    assert res["country_code"] == "ID"
    assert res["currency"] == "IDR"
    assert res["taxable_income"] == 146_000_000
    assert res["tax_payable"] == 15_900_000
    assert res["position"] == "TAX_DUE"
    assert res["disclaimer"] == "Estimate only, not official tax advice"
    assert res["steps"]


def test_international_freelance_tax_us():
    # net=70_000, se_taxable=64_645, se_tax=9_890, agi=65_055, fed_taxable=50_455 -> fed=6_153 -> total=16_043
    res = tr.calculate_international_freelance_tax("US", gross_income=80_000, deductible_expenses=10_000)
    assert res["country_code"] == "US"
    assert res["currency"] == "USD"
    assert res["self_employment_tax"] == 9_890
    assert res["federal_tax"] == 6_153
    assert res["taxable_income"] == 50_455
    assert res["tax_before_credit"] == 16_043
    assert res["tax_payable"] == 16_043
    assert res["position"] == "TAX_DUE"
    assert res["disclaimer"] == "Estimate only, not official tax advice"

    refund = tr.calculate_international_freelance_tax(
        "US", gross_income=80_000, deductible_expenses=10_000, tax_credit=20_000
    )
    assert refund["tax_payable"] == -3_957 and refund["position"] == "REFUND"

    zero = tr.calculate_international_freelance_tax("US", gross_income=10_000, deductible_expenses=15_000)
    assert zero["tax_payable"] == 0 and zero["position"] == "ZERO"


def test_international_freelance_tax_sg():
    zero = tr.calculate_international_freelance_tax("SG", gross_income=20_000)
    assert zero["country_code"] == "SG" and zero["currency"] == "SGD"
    assert zero["tax_payable"] == 0 and zero["position"] == "ZERO"

    # chargeable=45_000 -> 0 + 200 + 350 + 350 = 900
    mid = tr.calculate_international_freelance_tax("SG", gross_income=50_000, deductible_expenses=5_000)
    assert mid["taxable_income"] == 45_000
    assert mid["tax_payable"] == 900
    assert mid["position"] == "TAX_DUE"

    # chargeable=100_000 -> 0 + 200 + 350 + 2_800 + 2_300 = 5_650
    high = tr.calculate_international_freelance_tax("SG", gross_income=100_000)
    assert high["tax_payable"] == 5_650


def test_international_freelance_tax_validation():
    with pytest.raises(ValueError):
        tr.calculate_international_freelance_tax("UK", 50_000)
    with pytest.raises(ValueError):
        tr.calculate_international_freelance_tax("US", 50_000.5)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        tr.calculate_international_freelance_tax("SG", -1)
