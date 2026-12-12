"""
streamlit_app.py - FinTax — Autonomous Tax & Cashflow Guardrail Dashboard.
Polished dark-mode Streamlit UI calling deterministic Python functions from mcp_server/tools.py directly.
Run: streamlit run app/streamlit_app.py
"""
from __future__ import annotations

import json
import sys
from datetime import date
from pathlib import Path
from typing import Any

import pandas as pd
import streamlit as st

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

try:
    from dotenv import load_dotenv

    load_dotenv(ROOT / ".env")
except ImportError:
    pass

from mcp_server.tax_rules import JURISDICTION_CONFIG
from mcp_server.tools import (
    authorize_income_allocation,
    calculate_global_freelance_tax,
    get_wallet_and_tax_status,
    propose_income_allocation,
    record_personal_expense,
)

st.set_page_config(
    page_title="FinTax — Autonomous tax & cashflow guardrail",
    page_icon=":material/shield:",
    layout="wide",
    initial_sidebar_state="collapsed",
)

st.html(
    """
<style>
[data-testid="stToolbar"],
#MainMenu {
    display: none !important;
    visibility: hidden !important;
}
</style>
"""
)

JURISDICTION_OPTIONS = ["ID", "US", "SG"]
JURISDICTION_NAMES = {
    "ID": "Indonesia (IDR)",
    "US": "United States (USD)",
    "SG": "Singapore (SGD)",
}
THRESHOLD_TITLES = {
    "ID": "PTKP TK/0 limit",
    "US": "Standard deduction",
    "SG": "IRAS 0% tax-free bracket",
}
CATEGORY_OPTIONS = ["taxable_gross", "taxable_withheld", "non_taxable"]
CATEGORY_LABELS = {
    "taxable_gross": "Taxable gross",
    "taxable_withheld": "Taxable withheld",
    "non_taxable": "Non-taxable",
}
CATEGORY_HELP = {
    "taxable_gross": "Freelance, service, or sales income not yet taxed; reserves Tax Reserve off-the-top.",
    "taxable_withheld": "Salary or client honor already withheld for tax; records tax credit without extra reserve.",
    "non_taxable": "Family transfer, gift, refund, or own-account transfer; 0% tax reserve.",
}
BUCKET_OPTIONS = ["needs", "wants", "safety_growth", "tax_reserve"]
BUCKET_LABELS = {
    "needs": "Needs (55%)",
    "wants": "Wants (20%)",
    "safety_growth": "Safety & growth (25%)",
    "tax_reserve": "Tax reserve (locked)",
}


def fmt_money(amount: int, country_code: str) -> str:
    """Format an integer monetary amount for ID, US, or SG without float math."""
    code = country_code.upper()
    sign = "-" if amount < 0 else ""
    if code == "ID":
        return f"{sign}Rp{abs(amount):,}".replace(",", ".")
    symbol = JURISDICTION_CONFIG.get(code, JURISDICTION_CONFIG["ID"])["symbol"]
    return f"{sign}{symbol}{abs(amount):,}"


def append_audit_logs(entries: list[str] | None) -> None:
    """Append activity_log lines chronologically without duplicating identical entries."""
    if not entries:
        return
    logs: list[str] = st.session_state.setdefault("audit_log", [])
    for item in entries:
        if item not in logs:
            logs.append(item)


def format_audit_line(idx: int, entry: str) -> str:
    """Render an activity_log entry with a semantic status badge and monospace text."""
    if "BLOCKED" in entry or "OVERSPENDING_ALERT" in entry:
        badge = ":red-badge[Blocked]" if "BLOCKED" in entry else ":orange-badge[Alert]"
    elif "EXECUTED" in entry:
        badge = ":green-badge[Executed]"
    elif "REJECTED" in entry:
        badge = ":gray-badge[Rejected]"
    elif "PENDING" in entry:
        badge = ":orange-badge[Pending]"
    else:
        badge = ":blue-badge[Event]"
    safe_entry = entry.replace("`", "'")
    return f"`#{idx:03d}` {badge} `{safe_entry}`"


def init_state() -> None:
    """Initialize session state keys in one place."""
    st.session_state.setdefault("country_code", "ID")
    st.session_state.setdefault("audit_log", [])
    st.session_state.setdefault("pending_proposal", None)
    st.session_state.setdefault("last_auth_result", None)
    st.session_state.setdefault("last_expense_result", None)
    st.session_state.setdefault("last_tax_estimate", None)


init_state()

# ---------------------------------------------------------------------------
# 1. Top Header with Jurisdiction Selector & Engine Online Badge
# ---------------------------------------------------------------------------
with st.container(border=True):
    with st.container(horizontal=True, vertical_alignment="center"):
        with st.container(gap=None):
            st.title(
                "FinTax — Autonomous tax & cashflow guardrail",
                icon=":material/shield:",
                anchor=False,
            )
            st.caption(
                "Deterministic neuro-symbolic tax estimation, waterfall budgeting, and ledger guardrails via local MCP tools"
            )
        with st.container(
            horizontal=True,
            horizontal_alignment="right",
            vertical_alignment="center",
            width="content",
        ):
            st.badge("Engine online", icon=":material/check_circle:", color="green")
            selected_country = st.segmented_control(
                "Jurisdiction",
                options=JURISDICTION_OPTIONS,
                default=st.session_state["country_code"],
                required=True,
                key="jurisdiction_selector",
                label_visibility="collapsed",
            )

country_code: str = selected_country or "ID"
st.session_state["country_code"] = country_code

wallet_status = get_wallet_and_tax_status(country_code=country_code)
if not st.session_state["audit_log"]:
    append_audit_logs(wallet_status.get("activity_log"))

balances = wallet_status["balances"]
default_reserve_pct = str(JURISDICTION_CONFIG[country_code]["default_reserve_pct"])

# ---------------------------------------------------------------------------
# 2. 4 Main Metric Cards + Tax-Free Threshold Progress Bar & Tax Credits
# ---------------------------------------------------------------------------
with st.grid(4, gap="medium"):
    st.metric(
        "Tax reserve locked",
        fmt_money(balances["tax_reserve"], country_code),
        f"Locked · {default_reserve_pct}% reserve",
        delta_color="red",
        delta_arrow="off",
        icon=":material/lock:",
        border=True,
        height="stretch",
        help="Protected tax reserve bucket; personal expenses from this bucket are hard-blocked.",
    )
    st.metric(
        "Needs 55%",
        fmt_money(balances["needs"], country_code),
        "55% essential living",
        delta_color="blue",
        delta_arrow="off",
        icon=":material/home:",
        border=True,
        height="stretch",
    )
    st.metric(
        "Safety & growth 25%",
        fmt_money(balances["safety_growth"], country_code),
        "25% emergency & savings",
        delta_color="green",
        delta_arrow="off",
        icon=":material/savings:",
        border=True,
        height="stretch",
    )
    st.metric(
        "Wants 20%",
        fmt_money(balances["wants"], country_code),
        "20% discretionary",
        delta_color="orange",
        delta_arrow="off",
        icon=":material/shopping_bag:",
        border=True,
        height="stretch",
    )

ytd_gross = int(wallet_status["ytd_taxable_gross"])
threshold = int(wallet_status["tax_free_threshold"])
remaining = int(wallet_status["threshold_remaining"])
excess = int(wallet_status["threshold_excess"])
tax_credits = int(wallet_status["tax_credit_collected"])
safe_to_spend = int(wallet_status["safe_to_spend"])
threshold_status = wallet_status["threshold_status"]

ratio = min(ytd_gross / threshold, 1.0) if threshold > 0 else 1.0
pct_used = min((ytd_gross * 100) // threshold, 999) if threshold > 0 else 100

with st.container(border=True):
    bar_col, meta_col = st.columns([1.65, 1.35], gap="large", vertical_alignment="center")
    with bar_col:
        status_color = (
            "green"
            if threshold_status == "BELOW_THRESHOLD"
            else ("orange" if threshold_status == "AT_THRESHOLD" else "red")
        )
        with st.container(horizontal=True, vertical_alignment="center"):
            st.markdown(f"**{THRESHOLD_TITLES[country_code]}** · {JURISDICTION_NAMES[country_code]}")
            st.badge(threshold_status.replace("_", " ").title(), color=status_color)
        st.progress(
            ratio,
            text=f"{fmt_money(ytd_gross, country_code)} / {fmt_money(threshold, country_code)} ({pct_used}%)",
        )
        if excess > 0:
            st.caption(f"YTD taxable gross exceeds threshold by {fmt_money(excess, country_code)}.")
        else:
            st.caption(f"Tax-free headroom remaining: {fmt_money(remaining, country_code)}.")

    with meta_col:
        m1, m2, m3 = st.columns(3, gap="small")
        m1.metric("Safe to spend", fmt_money(safe_to_spend, country_code), border=True, height="stretch")
        m2.metric("Tax credits", fmt_money(tax_credits, country_code), border=True, height="stretch")
        m3.metric(
            "Pending queue",
            str(wallet_status["pending_proposals_count"]),
            border=True,
            height="stretch",
        )

# ---------------------------------------------------------------------------
# 3. 3 Main Tabs (Left) + 4. Immutable Execution & Audit Log (Right Panel)
# ---------------------------------------------------------------------------
main_col, log_col = st.columns([1.65, 1.0], gap="large")

with main_col:
    tab_income, tab_expense, tab_estimator = st.tabs(
        [
            ":material/account_balance_wallet: Income allocation",
            ":material/security: Expense guardrail",
            ":material/public: Global freelance tax estimator",
        ]
    )

    # -------------------------------------------------------- Tab 1: Income
    with tab_income:
        with st.container(border=True):
            st.subheader("Income allocation", icon=":material/account_balance_wallet:")
            st.caption(
                "Two-step approval gate: simulate the 4-bucket split as PENDING first, then explicitly approve or reject."
            )

            inc_category = st.segmented_control(
                "Income category",
                options=CATEGORY_OPTIONS,
                default="taxable_gross",
                required=True,
                format_func=lambda k: CATEGORY_LABELS[k],
                key="income_category_control",
            )
            active_category = inc_category or "taxable_gross"
            st.caption(CATEGORY_HELP[active_category])

            step_amt = 100_000 if country_code == "ID" else 100
            default_amt = 10_000_000 if country_code == "ID" else 5_000

            with st.form("income_proposal_form", border=False):
                c1, c2 = st.columns(2)
                inc_amount = c1.number_input(
                    f"Gross amount ({wallet_status['currency']})",
                    min_value=1,
                    value=default_amt,
                    step=step_amt,
                    key=f"inc_amount_{country_code}",
                )
                withheld_tax = c2.number_input(
                    f"Withheld tax ({wallet_status['currency']})",
                    min_value=0,
                    value=0,
                    step=10_000 if country_code == "ID" else 50,
                    disabled=active_category != "taxable_withheld",
                    help="Required (> 0) for taxable_withheld; locked to 0 for other categories.",
                    key=f"inc_withheld_{country_code}",
                )
                c3, c4 = st.columns([1.5, 1.0])
                inc_desc = c3.text_input(
                    "Description",
                    value="Freelance client invoice",
                    placeholder="e.g. Client UI/UX retainer, Monthly salary, Family transfer",
                    key="inc_desc",
                )
                reserve_override = c4.text_input(
                    "Reserve rate % override (optional)",
                    value="",
                    placeholder=f"Default {default_reserve_pct}%",
                    key="inc_reserve_override",
                )
                inc_date = st.date_input("Transaction date", value=date.today(), key="inc_date")
                submitted_proposal = st.form_submit_button(
                    "Propose allocation",
                    icon=":material/bolt:",
                    type="primary",
                    width="stretch",
                )

            if submitted_proposal:
                try:
                    effective_withheld = int(withheld_tax) if active_category == "taxable_withheld" else 0
                    pct_arg = reserve_override.strip() or None
                    proposal = propose_income_allocation(
                        amount=int(inc_amount),
                        income_category=active_category,
                        withheld_tax=effective_withheld,
                        description=inc_desc.strip(),
                        tx_date=inc_date.isoformat(),
                        reserve_rate_pct=pct_arg,
                        country_code=country_code,
                    )
                    st.session_state["pending_proposal"] = proposal
                    st.session_state["last_auth_result"] = None
                    append_audit_logs(proposal.get("activity_log"))
                    st.rerun()
                except ValueError as exc:
                    st.error(str(exc), title="Validation error", icon=":material/error:")

        pending = st.session_state.get("pending_proposal")
        if pending and pending.get("status") == "PENDING":
            p_code = pending["country_code"]
            alloc = pending["allocation"]
            with st.container(border=True):
                with st.container(horizontal=True, vertical_alignment="center"):
                    st.markdown(f"**Pending proposal** `{pending['proposal_id']}`")
                    st.badge(
                        "Waiting for authorization",
                        icon=":material/hourglass_top:",
                        color="orange",
                    )
                st.caption(
                    f"Category: `{pending['income_category']}` · "
                    f"Gross: {fmt_money(pending['amount'], p_code)} · "
                    f"Reserve rate: {pending['reserve_rate_pct']}%"
                )

                preview_df = pd.DataFrame(
                    [
                        ("Tax reserve (locked)", fmt_money(alloc["tax_reserve"], p_code)),
                        ("Tax credit recorded", fmt_money(pending["tax_credit_add"], p_code)),
                        ("Net disposable", fmt_money(pending["net_disposable"], p_code)),
                        ("Needs (55%)", fmt_money(alloc["needs"], p_code)),
                        ("Safety & growth (25%)", fmt_money(alloc["safety_growth"], p_code)),
                        ("Wants (20%)", fmt_money(alloc["wants"], p_code)),
                    ],
                    columns=["Allocation component", f"Amount ({pending['currency']})"],
                )
                st.dataframe(
                    preview_df,
                    hide_index=True,
                    width="stretch",
                    alt="Proposed four-bucket income allocation breakdown pending authorization",
                )

                with st.container(horizontal=True):
                    if st.button(
                        "Approve & commit",
                        icon=":material/check_circle:",
                        type="primary",
                        width="stretch",
                        key="btn_approve_proposal",
                    ):
                        try:
                            auth_res = authorize_income_allocation(
                                proposal_id=pending["proposal_id"],
                                approved=True,
                            )
                            append_audit_logs(auth_res.get("activity_log"))
                            st.session_state["pending_proposal"] = None
                            st.session_state["last_auth_result"] = auth_res
                            st.rerun()
                        except ValueError as exc:
                            st.error(str(exc), title="Authorization error", icon=":material/error:")

                    if st.button(
                        "Reject",
                        icon=":material/cancel:",
                        width="stretch",
                        key="btn_reject_proposal",
                    ):
                        try:
                            auth_res = authorize_income_allocation(
                                proposal_id=pending["proposal_id"],
                                approved=False,
                            )
                            append_audit_logs(auth_res.get("activity_log"))
                            st.session_state["pending_proposal"] = None
                            st.session_state["last_auth_result"] = auth_res
                            st.rerun()
                        except ValueError as exc:
                            st.error(str(exc), title="Authorization error", icon=":material/error:")

        last_auth = st.session_state.get("last_auth_result")
        if last_auth:
            if last_auth["status"] == "EXECUTED":
                st.success(
                    f"Proposal `{last_auth['proposal_id']}` committed to SQLite and bucket balances updated.",
                    title="Allocation executed",
                    icon=":material/check_circle:",
                )
            else:
                st.info(
                    f"Proposal `{last_auth['proposal_id']}` rejected; wallet balances remain unchanged.",
                    title="Allocation rejected",
                    icon=":material/info:",
                )

    # ------------------------------------------------------- Tab 2: Expense
    with tab_expense:
        with st.container(border=True):
            st.subheader("Expense guardrail", icon=":material/security:")
            st.caption(
                "Record spending from needs, wants, or safety_growth. Any withdrawal attempt from tax_reserve is hard-blocked."
            )

            with st.form("expense_guardrail_form", border=False):
                e1, e2 = st.columns(2)
                exp_amount = e1.number_input(
                    f"Expense amount ({wallet_status['currency']})",
                    min_value=1,
                    value=250_000 if country_code == "ID" else 100,
                    step=50_000 if country_code == "ID" else 25,
                    key=f"exp_amount_{country_code}",
                )
                exp_bucket = e2.selectbox(
                    "Source bucket",
                    options=BUCKET_OPTIONS,
                    format_func=lambda b: BUCKET_LABELS[b],
                    key="exp_bucket",
                )
                e3, e4 = st.columns([2, 1])
                exp_desc = e3.text_input(
                    "Expense description",
                    value="Operational / living expense",
                    key="exp_desc",
                )
                exp_date = e4.date_input("Expense date", value=date.today(), key="exp_date")
                submitted_expense = st.form_submit_button(
                    "Record expense",
                    icon=":material/receipt_long:",
                    type="primary",
                    width="stretch",
                )

            if submitted_expense:
                try:
                    exp_res = record_personal_expense(
                        amount=int(exp_amount),
                        bucket=exp_bucket,
                        description=exp_desc.strip(),
                        tx_date=exp_date.isoformat(),
                        country_code=country_code,
                    )
                    append_audit_logs(exp_res.get("activity_log"))
                    st.session_state["last_expense_result"] = exp_res
                    st.rerun()
                except ValueError as exc:
                    st.error(str(exc), title="Validation error", icon=":material/error:")

        last_exp = st.session_state.get("last_expense_result")
        if last_exp:
            e_code = last_exp["country_code"]
            if last_exp["status"] == "BLOCKED":
                st.error(
                    f"{last_exp['error']} Attempted amount: {fmt_money(last_exp['amount'], e_code)}.",
                    title="Hard guardrail blocked",
                    icon=":material/gpp_bad:",
                )
            else:
                st.success(
                    f"Recorded {fmt_money(last_exp['amount'], e_code)} on `{last_exp['bucket']}` "
                    f"(new balance: {fmt_money(last_exp['new_balance'], e_code)}).",
                    title="Expense recorded",
                    icon=":material/check_circle:",
                )
                for warning_msg in last_exp.get("warnings", []):
                    st.warning(warning_msg, title="Overspending alert", icon=":material/warning:")

    # ----------------------------------------------------- Tab 3: Estimator
    with tab_estimator:
        with st.container(border=True):
            st.subheader("Global freelance tax estimator", icon=":material/public:")
            st.caption(
                "Deterministic annual tax calculation (integer & Decimal only) via calculate_global_freelance_tax."
            )

            est_country_choice = st.segmented_control(
                "Tax jurisdiction",
                options=JURISDICTION_OPTIONS,
                default=country_code,
                required=True,
                format_func=lambda c: JURISDICTION_NAMES[c],
                key="estimator_country",
            )
            est_country = est_country_choice or country_code
            est_currency = JURISDICTION_CONFIG[est_country]["currency"]

            with st.form("global_tax_form", border=False):
                t1, t2, t3 = st.columns(3)
                est_gross = t1.number_input(
                    f"Annual gross income ({est_currency})",
                    min_value=0,
                    value=120_000_000 if est_country == "ID" else 60_000,
                    step=1_000_000 if est_country == "ID" else 1_000,
                    key=f"est_gross_{est_country}",
                )
                est_expenses = t2.number_input(
                    f"Deductible expenses ({est_currency})",
                    min_value=0,
                    value=0 if est_country == "ID" else 5_000,
                    step=500_000 if est_country == "ID" else 500,
                    help="ID uses NPPN 50% norma (it_consultant); US/SG deduct itemized expenses.",
                    key=f"est_expenses_{est_country}",
                )
                est_credit = t3.number_input(
                    f"Tax credit / withheld ({est_currency})",
                    min_value=0,
                    value=0,
                    step=500_000 if est_country == "ID" else 500,
                    key=f"est_credit_{est_country}",
                )
                submitted_est = st.form_submit_button(
                    "Calculate tax estimate",
                    icon=":material/calculate:",
                    type="primary",
                    width="stretch",
                )

            if submitted_est:
                try:
                    est_res = calculate_global_freelance_tax(
                        country_code=est_country,
                        gross_income=int(est_gross),
                        deductible_expenses=int(est_expenses),
                        tax_credit=int(est_credit),
                    )
                    append_audit_logs(est_res.get("activity_log"))
                    st.session_state["last_tax_estimate"] = est_res
                    st.rerun()
                except Exception as exc:  # noqa: BLE001
                    st.error(str(exc), title="Tax estimation error", icon=":material/error:")

        est = st.session_state.get("last_tax_estimate")
        if est:
            ec = est["country_code"]
            with st.grid(4, gap="small"):
                st.metric("Taxable income", fmt_money(est["taxable_income"], ec), border=True, height="stretch")
                st.metric("Tax before credit", fmt_money(est["tax_before_credit"], ec), border=True, height="stretch")
                st.metric("Tax credit", fmt_money(est["tax_credit"], ec), border=True, height="stretch")
                st.metric(
                    "Tax payable",
                    fmt_money(est["tax_payable"], ec),
                    est["position"].replace("_", " ").upper(),
                    delta_color="off",
                    delta_arrow="off",
                    border=True,
                    height="stretch",
                )

            for warning_msg in est.get("warnings", []):
                st.warning(warning_msg, title="Rules notice", icon=":material/warning:")

            if est.get("steps"):
                steps_df = pd.DataFrame(est["steps"])
                st.dataframe(
                    steps_df,
                    hide_index=True,
                    width="stretch",
                    alt=f"Step-by-step annual tax calculation breakdown for {ec}",
                )

            if est.get("brackets"):
                with st.expander("Progressive tax brackets", icon=":material/stacked_bar_chart:"):
                    st.dataframe(
                        pd.DataFrame(est["brackets"]),
                        hide_index=True,
                        width="stretch",
                        alt=f"Progressive tax brackets applied for {ec}",
                    )

            st.caption(f"Rules version: `{est.get('rules_version', '-')}` · {est.get('disclaimer', '')}")

# ---------------------------------------------------------------------------
# 4. Right/Bottom Panel: Immutable Execution & Audit Log
# ---------------------------------------------------------------------------
with log_col:
    with st.container(border=True):
        with st.container(horizontal=True, vertical_alignment="center"):
            with st.container(gap=None):
                st.markdown("**Immutable execution & audit log**")
                log_entries: list[str] = st.session_state.get("audit_log", [])
                st.caption(f"{len(log_entries)} chronological event(s)")
            if st.button(
                "Sync",
                icon=":material/sync:",
                key="btn_sync_status",
                type="secondary",
                help="Fetch current wallet status and append audit entry",
            ):
                fresh = get_wallet_and_tax_status(country_code=country_code)
                append_audit_logs(fresh.get("activity_log"))
                st.rerun()

        if not log_entries:
            st.caption("No audit events recorded yet.")
        else:
            with st.container(height=500, border=True):
                for idx, entry in enumerate(log_entries, start=1):
                    st.markdown(format_audit_line(idx, entry))

            with st.expander("Raw JSON activity_log", icon=":material/data_object:"):
                st.code(json.dumps(log_entries, indent=2, ensure_ascii=False), language="json")

st.caption(wallet_status.get("disclaimer", "Estimate only, not tax advice."))
