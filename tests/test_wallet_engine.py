"""Unit tests for Personal Cashflow & Tax Guardrail (wallet_engine + MCP tools). Run: pytest -q"""
import json
from decimal import Decimal
import pytest

from agent.cashflow_agent import AUTH_CHECKPOINT, CashflowExecutionAgent, classify_income_source
from agent.toolbox import LocalToolbox
from mcp_server import wallet_engine as we
from mcp_server.tools import TOOLS


@pytest.fixture(autouse=True)
def tmp_wallet_db(tmp_path, monkeypatch):
    monkeypatch.setattr(we, "DEFAULT_DB_PATH", tmp_path / "wallet_state.db")


def _assert_string_activity_log(res: dict) -> None:
    log = res["activity_log"]
    assert isinstance(log, list) and len(log) >= 1
    assert all(isinstance(entry, str) and entry.startswith("[") for entry in log)


# ---------------------------------------------------------------------------
# 3-branch income classification & rounding / Uji 3 cabang pemasukan & pembulatan
# ---------------------------------------------------------------------------
def test_branch1_non_taxable_income():
    res = we.propose_income_allocation(
        amount=3_000_000,
        income_category="non_taxable",
        description="Transfer orang tua",
        tx_date="2026-12-01",
    )
    assert res["status"] == "PENDING"
    assert res["tax_reserve_add"] == 0
    assert res["tax_credit_add"] == 0
    assert res["ytd_gross_add"] == 0
    assert res["net_disposable"] == 3_000_000
    assert res["allocation"] == {
        "tax_reserve": 0,
        "needs": 1_650_000,
        "safety_growth": 750_000,
        "wants": 600_000,
    }
    assert sum(res["allocation"].values()) == 3_000_000
    _assert_string_activity_log(res)


def test_branch2_taxable_withheld_pph21():
    with pytest.raises(ValueError):
        we.propose_income_allocation(amount=10_000_000, income_category="taxable_withheld", withheld_tax=0)

    res = we.propose_income_allocation(
        amount=10_000_000,
        income_category="taxable_withheld",
        withheld_tax=250_000,
        description="Gaji PT Nusantara",
        tx_date="2026-12-05",
    )
    assert res["tax_reserve_add"] == 0
    assert res["tax_credit_add"] == 250_000
    assert res["ytd_gross_add"] == 10_000_000
    assert res["net_disposable"] == 9_750_000
    assert res["allocation"] == {
        "tax_reserve": 0,
        "needs": 5_362_500,
        "safety_growth": 2_437_500,
        "wants": 1_950_000,
    }
    assert res["tax_credit_add"] + sum(res["allocation"].values()) == 10_000_000
    _assert_string_activity_log(res)


def test_branch3_taxable_gross_and_wants_absorbs_rounding():
    # amount=10_003 -> tax_reserve=floor(10003*0.025)=250 -> net_disposable=9_753
    # needs=floor(9753*0.55)=5364, safety_growth=floor(9753*0.25)=2438
    # wants = 9753 - 5364 - 2438 = 1951 (menyerap sisa pembulatan 1 Rupiah)
    res = we.propose_income_allocation(
        amount=10_003,
        income_category="taxable_gross",
        description="Proyek klien luar negeri",
        reserve_rate_pct=Decimal("2.5"),
    )
    assert res["tax_reserve_add"] == 250
    assert res["tax_credit_add"] == 0
    assert res["ytd_gross_add"] == 10_003
    assert res["net_disposable"] == 9_753
    assert res["allocation"] == {
        "tax_reserve": 250,
        "needs": 5_364,
        "safety_growth": 2_438,
        "wants": 1_951,
    }
    assert sum(res["allocation"].values()) == 10_003
    _assert_string_activity_log(res)


# ---------------------------------------------------------------------------
# Approval gate & guardrail tests / Uji gerbang persetujuan & guardrail
# ---------------------------------------------------------------------------
def test_approval_gate_pending_execute_reject_and_no_reuse():
    tb = LocalToolbox()

    # PENDING tidak mengubah saldo kantong
    p1 = tb.call(
        "propose_income_allocation",
        {"amount": 20_000_000, "income_category": "taxable_gross", "description": "Proyek Web"},
    )
    assert p1["status"] == "PENDING"
    st0 = tb.call("get_wallet_and_tax_status", {})
    assert st0["balances"] == {"tax_reserve": 0, "needs": 0, "safety_growth": 0, "wants": 0}
    assert st0["pending_proposals_count"] == 1
    _assert_string_activity_log(st0)

    # Approve -> EXECUTED, saldo & YTD terupdate, re-execute ditolak
    ex = tb.call("authorize_income_allocation", {"proposal_id": p1["proposal_id"], "approved": True})
    assert ex["status"] == "EXECUTED"
    assert ex["balances"] == {
        "tax_reserve": 500_000,
        "needs": 10_725_000,
        "safety_growth": 4_875_000,
        "wants": 3_900_000,
    }
    assert ex["ytd_taxable_gross"] == 20_000_000
    assert ex["tax_credit_collected"] == 0
    _assert_string_activity_log(ex)

    with pytest.raises(ValueError):
        tb.call("authorize_income_allocation", {"proposal_id": p1["proposal_id"], "approved": True})

    # Reject -> REJECTED, saldo tetap, re-authorize ditolak
    p2 = tb.call(
        "propose_income_allocation",
        {"amount": 5_000_000, "income_category": "non_taxable", "description": "Refund"},
    )
    rej = tb.call("authorize_income_allocation", {"proposal_id": p2["proposal_id"], "approved": False})
    assert rej["status"] == "REJECTED"
    assert rej["balances"] == ex["balances"]
    _assert_string_activity_log(rej)

    with pytest.raises(ValueError):
        tb.call("authorize_income_allocation", {"proposal_id": p2["proposal_id"], "approved": True})


def test_expense_guardrail_blocks_tax_reserve_and_overspending_alert():
    tb = LocalToolbox()
    p = tb.call(
        "propose_income_allocation",
        {"amount": 10_000_000, "income_category": "taxable_gross", "description": "Invoice A"},
    )
    tb.call("authorize_income_allocation", {"proposal_id": p["proposal_id"], "approved": True})

    # Pengeluaran dari tax_reserve wajib diblokir keras; saldo tax_reserve utuh
    blocked = tb.call(
        "record_personal_expense",
        {"amount": 100_000, "bucket": "tax_reserve", "description": "Ngopi"},
    )
    assert blocked["status"] == "BLOCKED"
    assert blocked["allowed"] is False
    assert blocked["balances"]["tax_reserve"] == 250_000
    _assert_string_activity_log(blocked)

    # Pengeluaran normal dari needs
    ok = tb.call(
        "record_personal_expense",
        {"amount": 1_000_000, "bucket": "needs", "description": "Sewa kos", "tx_date": "2026-12-06"},
    )
    assert ok["status"] == "RECORDED"
    assert ok["overspent"] is False
    assert ok["new_balance"] == 4_362_500
    _assert_string_activity_log(ok)

    # Overspending di wants -> OVERSPENDING_ALERT tercatat di warnings & activity_log
    over = tb.call(
        "record_personal_expense",
        {"amount": 2_500_000, "bucket": "wants", "description": "Liburan"},
    )
    assert over["status"] == "RECORDED"
    assert over["overspent"] is True
    assert any("OVERSPENDING_ALERT" in w for w in over["warnings"])
    assert any("OVERSPENDING_ALERT" in e for e in over["activity_log"])
    assert over["balances"]["tax_reserve"] == 250_000


# ---------------------------------------------------------------------------
# Status PTKP TK/0, MCP tools registry, dan CashflowExecutionAgent
# ---------------------------------------------------------------------------
def test_wallet_status_ptkp_distance_and_mcp_registry():
    assert {
        "propose_income_allocation",
        "authorize_income_allocation",
        "record_personal_expense",
        "get_wallet_and_tax_status",
    }.issubset(TOOLS.keys())

    tb = LocalToolbox()
    # Non-taxable Rp10jt tidak boleh menambah ytd_taxable_gross
    p0 = tb.call("propose_income_allocation", {"amount": 10_000_000, "income_category": "non_taxable"})
    tb.call("authorize_income_allocation", {"proposal_id": p0["proposal_id"], "approved": True})

    # Taxable gross Rp40jt -> ytd_taxable_gross = 40jt, jarak ke PTKP TK/0 = 14jt
    p1 = tb.call("propose_income_allocation", {"amount": 40_000_000, "income_category": "taxable_gross"})
    tb.call("authorize_income_allocation", {"proposal_id": p1["proposal_id"], "approved": True})

    st = tb.call("get_wallet_and_tax_status", {})
    assert st["ytd_taxable_gross"] == 40_000_000
    assert st["ptkp_tk0_limit"] == 54_000_000
    assert st["ptkp_distance"] == 14_000_000
    assert st["ptkp_remaining"] == 14_000_000
    assert st["ptkp_excess"] == 0
    assert st["ptkp_status"] == "BELOW_PTKP_TK0"
    assert st["safe_to_spend"] == st["balances"]["needs"] + st["balances"]["wants"]
    _assert_string_activity_log(st)
    json.dumps(st)


def test_cashflow_agent_classification_and_audit_trail():
    agent = CashflowExecutionAgent(toolbox=LocalToolbox())

    cat_nt, q_nt = classify_income_source("Kiriman uang dari orang tua")
    assert cat_nt == "non_taxable" and q_nt is None

    # Sumber ambigu -> tanya 1 klarifikasi tanpa memanggil propose_income_allocation
    amb = agent.handle_income(amount=3_000_000, description="Baru masuk transfer Rp3 juta")
    assert amb["status"] == "NEEDS_CLARIFICATION" and amb["result"] is None

    # Pemasukan freelance jelas -> berhenti di checkpoint + audit trail verbatim
    inc = agent.handle_income(amount=10_000_000, description="Honor proyek desain freelance")
    assert AUTH_CHECKPOINT in inc["report"]
    assert "### Execution & Audit Log" in inc["report"]
    assert json.dumps(inc["result"]["activity_log"], indent=2, ensure_ascii=False) in inc["report"]


def test_validation_rejects_float_and_invalid_inputs():
    with pytest.raises(ValueError):
        we.propose_income_allocation(10_000_000.5, "taxable_gross")  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        we.propose_income_allocation(10_000_000, "taxable_gross", reserve_rate_pct=2.5)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        we.propose_income_allocation(100_000, "invalid_category")
    with pytest.raises(ValueError):
        we.propose_income_allocation(100_000, "taxable_gross", country_code="JP")
    with pytest.raises(ValueError):
        we.record_personal_expense(0, "needs")
    with pytest.raises(ValueError):
        we.record_personal_expense(50_000, "unknown_bucket")


def test_multi_jurisdiction_us_default_reserve_and_threshold():
    assert "calculate_global_freelance_tax" in TOOLS
    tb = LocalToolbox()

    # US default reserve 25.0%
    p_us = tb.call(
        "propose_income_allocation",
        {"amount": 10_000, "income_category": "taxable_gross", "description": "US Client", "country_code": "US"},
    )
    assert p_us["country_code"] == "US"
    assert p_us["currency"] == "USD"
    assert p_us["symbol"] == "$"
    assert p_us["reserve_rate_pct"] == "25.0"
    assert p_us["tax_reserve_add"] == 2_500
    assert p_us["net_disposable"] == 7_500
    assert p_us["allocation"] == {
        "tax_reserve": 2_500,
        "needs": 4_125,
        "safety_growth": 1_875,
        "wants": 1_500,
    }
    assert all("[US]" in entry for entry in p_us["activity_log"])

    ex_us = tb.call("authorize_income_allocation", {"proposal_id": p_us["proposal_id"], "approved": True})
    assert ex_us["status"] == "EXECUTED"
    assert ex_us["country_code"] == "US"
    assert all("[US]" in entry for entry in ex_us["activity_log"])

    st_us = tb.call("get_wallet_and_tax_status", {"country_code": "US"})
    assert st_us["country_code"] == "US"
    assert st_us["currency"] == "USD"
    assert st_us["symbol"] == "$"
    assert st_us["tax_free_threshold"] == 14_600
    assert st_us["ytd_taxable_gross"] == 10_000
    assert st_us["threshold_remaining"] == 4_600
    assert st_us["threshold_status"] == "BELOW_THRESHOLD"
    assert all("[US]" in entry for entry in st_us["activity_log"])

    tax_us = tb.call(
        "calculate_global_freelance_tax",
        {"country_code": "US", "gross_income": 80_000, "deductible_expenses": 10_000},
    )
    assert tax_us["tax_payable"] == 16_043
    assert all("[US]" in entry for entry in tax_us["activity_log"])


def test_multi_jurisdiction_sg_default_reserve_threshold_and_guardrail():
    tb = LocalToolbox()

    # SG default reserve 5.0%
    p_sg = tb.call(
        "propose_income_allocation",
        {"amount": 25_000, "income_category": "taxable_gross", "description": "SG Retainer", "country_code": "SG"},
    )
    assert p_sg["country_code"] == "SG"
    assert p_sg["currency"] == "SGD"
    assert p_sg["symbol"] == "S$"
    assert p_sg["reserve_rate_pct"] == "5.0"
    assert p_sg["tax_reserve_add"] == 1_250
    assert p_sg["net_disposable"] == 23_750
    assert sum(p_sg["allocation"].values()) == 23_750 + 1_250
    assert all("[SG]" in entry for entry in p_sg["activity_log"])

    tb.call("authorize_income_allocation", {"proposal_id": p_sg["proposal_id"], "approved": True})
    st_sg = tb.call("get_wallet_and_tax_status", {"country_code": "SG"})
    assert st_sg["country_code"] == "SG"
    assert st_sg["currency"] == "SGD"
    assert st_sg["symbol"] == "S$"
    assert st_sg["tax_free_threshold"] == 20_000
    assert st_sg["threshold_excess"] == 5_000
    assert st_sg["threshold_status"] == "ABOVE_THRESHOLD"
    assert all("[SG]" in entry for entry in st_sg["activity_log"])

    blocked_sg = tb.call(
        "record_personal_expense",
        {"amount": 500, "bucket": "tax_reserve", "description": "Coffee", "country_code": "SG"},
    )
    assert blocked_sg["status"] == "BLOCKED"
    assert all("[SG]" in entry for entry in blocked_sg["activity_log"])

    tax_sg = tb.call(
        "calculate_global_freelance_tax",
        {"country_code": "SG", "gross_income": 50_000, "deductible_expenses": 5_000},
    )
    assert tax_sg["tax_payable"] == 900
    assert all("[SG]" in entry for entry in tax_sg["activity_log"])
