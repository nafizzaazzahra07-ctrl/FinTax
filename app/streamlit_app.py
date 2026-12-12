"""
streamlit_app.py - FinTax — Autonomous Tax & Cashflow Agent.
Hero CSV bank-statement pipeline (Run, Review, Result, Activity log) plus Cashflow Wallet Guardrail.
Run: streamlit run app/streamlit_app.py
"""
from __future__ import annotations

import json
import os
import sys
from datetime import date
from pathlib import Path
from typing import Any

import pandas as pd
import streamlit as st

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# Local: load keys from .env without printing or committing secrets.
try:
    from dotenv import load_dotenv

    load_dotenv(ROOT / ".env")
except ImportError:
    pass

# Streamlit Community Cloud: bridge st.secrets into env for framework-agnostic agent modules.
try:
    for _secret_key in (
        "GEMINI_API_KEY",
        "GEMINI_MODEL",
        "TOOLBOX",
        "MCP_URL",
        "SANDBOX",
        "SANDCOVERY_API_KEY",
        "SANDCOVERY_SLUG",
        "APP_API_KEY",
        "WALLET_DB_PATH",
    ):
        if _secret_key in st.secrets and not os.getenv(_secret_key):
            os.environ[_secret_key] = str(st.secrets[_secret_key])
except Exception:
    pass

from agent import export, runlog
from agent.llm import GeminiAgent
from agent.orchestrator import Settings, recompute, run_pipeline
from agent.sandbox import get_runner
from agent.toolbox import get_toolbox
from mcp_server import tax_rules as tr
from mcp_server.classify_rules import FOREIGN, LABELS, REVIEW, SALES
from mcp_server.tax_rules import JURISDICTION_CONFIG, TAX_RULES_VERSION
from mcp_server.tools import (
    authorize_income_allocation,
    calculate_global_freelance_tax,
    get_wallet_and_tax_status,
    propose_income_allocation,
    record_personal_expense,
)

st.set_page_config(
    page_title="FinTax — Autonomous tax & cashflow agent",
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

SAMPLE_CLEAN_PATH = ROOT / "sample_data" / "freelancer_clean.csv"
SAMPLE_EDGE_PATH = ROOT / "sample_data" / "freelancer_edge_cases.csv"
REVIEW_LABELS = (REVIEW, FOREIGN, SALES)

TAB_RUN = ":material/upload_file: Run"
TAB_REVIEW = ":material/fact_check: Review"
TAB_RESULT = ":material/analytics: Result"
TAB_LOG = ":material/receipt_long: Activity log"
TAB_WALLET = ":material/account_balance_wallet: Cashflow wallet"

PTKP_OPTIONS = [f"{kind}/{dep}" for kind in ("TK", "K") for dep in range(4)]
REGION_OPTIONS = ["provincial_capitals_10", "other_provincial_capitals", "other_regions"]
REGION_LABELS = {
    "provincial_capitals_10": "10 provincial capitals (PER-17/PJ/2015)",
    "other_provincial_capitals": "Other provincial capitals",
    "other_regions": "Other regions",
}

STEP_LABELS = {
    "ingest": ("Ingesting & validating CSV", 0.15),
    "classify_rules": ("Running deterministic rule classifier (MCP)", 0.35),
    "classify_ai": ("Classifying ambiguous rows with Gemini AI", 0.55),
    "aggregate": ("Aggregating taxable income & expenses", 0.70),
    "llm_tool_proposal": ("Verifying LLM tool arguments against guardrail", 0.80),
    "tax_calculation": ("Computing NPPN vs. bookkeeping tax (MCP)", 0.92),
    "export": ("Building CSV & Excel export files", 1.00),
}

STEP_BADGES = {
    "done": ":green-badge[Done]",
    "running": ":blue-badge[Running]",
    "skipped": ":gray-badge[Skipped]",
    "error": ":red-badge[Error]",
}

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


def fmt_rp(amount: int) -> str:
    """Format an integer Rupiah amount without floating-point math."""
    sign = "-" if amount < 0 else ""
    return f"{sign}Rp{abs(int(amount)):,}".replace(",", ".")


def fmt_money(amount: int, country_code: str) -> str:
    """Format an integer monetary amount for ID, US, or SG without float math."""
    code = country_code.upper()
    sign = "-" if amount < 0 else ""
    if code == "ID":
        return fmt_rp(amount)
    symbol = JURISDICTION_CONFIG.get(code, JURISDICTION_CONFIG["ID"])["symbol"]
    return f"{sign}{symbol}{abs(amount):,}"


def append_audit_logs(entries: list[str] | None) -> None:
    """Append wallet activity_log lines chronologically without duplicating identical entries."""
    if not entries:
        return
    logs: list[str] = st.session_state.setdefault("audit_log", [])
    for item in entries:
        if item not in logs:
            logs.append(item)


def format_audit_line(idx: int, entry: str) -> str:
    """Render a wallet activity_log entry with a semantic status badge."""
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


@st.cache_data(max_entries=16, show_spinner=False)
def parse_csv_cached(csv_bytes: bytes, sandbox_mode: str) -> dict[str, Any]:
    """Parse uploaded CSV bytes once per unique payload using the configured SandboxRunner."""
    _ = sandbox_mode
    return get_runner().parse_csv(csv_bytes)


def render_step_markdown(steps: list[dict[str, Any]]) -> str:
    """Format RunLog steps into readable Markdown lines for live pipeline progress."""
    lines = []
    for step in steps:
        badge = STEP_BADGES.get(step.get("status", ""), ":blue-badge[Step]")
        via = f" · via `{step['via']}`" if step.get("via") else ""
        tool = step.get("tool") or ""
        duration = step.get("duration_ms", 0)
        lines.append(f"{badge} **{step['name']}** (`{tool}`{via}) · {duration} ms")
    return "\n\n".join(lines)


def highlight_review_rows(row: pd.Series) -> list[str]:
    """Visually highlight rows requiring human review in the transaction table."""
    if row.get("label") in REVIEW_LABELS:
        return ["background-color: rgba(251, 146, 60, 0.16); color: #FDE68A"] * len(row)
    return [""] * len(row)


def go_to_review_tab() -> None:
    """Switch the active tab to Review on button click."""
    st.session_state["main_tabs"] = TAB_REVIEW


def build_category_breakdown(rows: list[dict[str, Any]]) -> pd.DataFrame:
    """Aggregate transaction amounts and row counts by assigned label."""
    counts: dict[str, int] = {}
    totals: dict[str, int] = {}
    for row in rows:
        lbl = row.get("label", "UNKNOWN")
        counts[lbl] = counts.get(lbl, 0) + 1
        totals[lbl] = totals.get(lbl, 0) + int(row.get("amount", 0))
    data = [
        {"Category": lbl, "Total (IDR)": totals[lbl], "Transactions": counts[lbl]}
        for lbl in totals
    ]
    return pd.DataFrame(data).sort_values("Total (IDR)", ascending=False).reset_index(drop=True)


def render_export_buttons(result: dict[str, Any], key_prefix: str) -> None:
    """Render download buttons for Transactions CSV, Summary CSV, and 3-sheet Excel."""
    run_id = result["run_id"]
    d1, d2, d3 = st.columns(3, gap="small")
    d1.download_button(
        "Download transactions CSV",
        export.transactions_csv(result),
        file_name=f"{run_id}_transactions.csv",
        mime="text/csv",
        icon=":material/download:",
        width="stretch",
        key=f"{key_prefix}_tx_csv",
    )
    d2.download_button(
        "Download summary CSV",
        export.summary_csv(result),
        file_name=f"{run_id}_summary.csv",
        mime="text/csv",
        icon=":material/download:",
        width="stretch",
        key=f"{key_prefix}_sum_csv",
    )
    d3.download_button(
        "Download Excel (3 sheets)",
        export.to_xlsx(result),
        file_name=f"{run_id}_spt_prep.xlsx",
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        icon=":material/table_view:",
        width="stretch",
        key=f"{key_prefix}_xlsx",
    )


def init_state() -> None:
    """Initialize session state keys in one place."""
    st.session_state.setdefault("csv_bytes", None)
    st.session_state.setdefault("csv_name", None)
    st.session_state.setdefault("csv_source", None)
    st.session_state.setdefault("last_upload_sig", None)
    st.session_state.setdefault("result", None)
    st.session_state.setdefault("ptkp_status", "TK/0")
    st.session_state.setdefault("profession", "designer")
    st.session_state.setdefault("region_group", "provincial_capitals_10")
    st.session_state.setdefault("tax_credit", 0)
    st.session_state.setdefault("annualize", False)
    st.session_state.setdefault("use_override", False)
    st.session_state.setdefault("norm_pct", 50.0)
    st.session_state.setdefault("use_ai_toggle", True)
    # Cashflow wallet state
    st.session_state.setdefault("country_code", "ID")
    st.session_state.setdefault("audit_log", [])
    st.session_state.setdefault("pending_proposal", None)
    st.session_state.setdefault("last_auth_result", None)
    st.session_state.setdefault("last_expense_result", None)
    st.session_state.setdefault("last_tax_estimate", None)


init_state()
llm = GeminiAgent()
if not llm.available:
    st.session_state["use_ai_toggle"] = False

professions = tr.list_professions()
prof_labels = {
    p["code"]: (
        f"{p['label']} ({'verified' if p.get('verified') else 'unverified norma'})"
        if p["has_norma"]
        else f"{p['label']} (no norma)"
    )
    for p in professions
}
prof_codes = list(prof_labels)
if st.session_state["profession"] not in prof_codes:
    st.session_state["profession"] = prof_codes[0]


def current_settings() -> Settings:
    """Build Settings dataclass from current UI session state."""
    use_override = bool(st.session_state.get("use_override", False))
    norm_pct = float(st.session_state.get("norm_pct", 50.0))
    use_ai = bool(st.session_state.get("use_ai_toggle", False)) and llm.available
    return Settings(
        ptkp_status=str(st.session_state.get("ptkp_status", "TK/0")),
        profession=str(st.session_state.get("profession", prof_codes[0])),
        region_group=str(st.session_state.get("region_group", "provincial_capitals_10")),
        tax_credit=int(st.session_state.get("tax_credit", 0)),
        norm_rate_override=(norm_pct / 100.0) if use_override else None,
        annualize=bool(st.session_state.get("annualize", False)),
        use_ai=use_ai,
    )


# ---------------------------------------------------------------------------
# Hero Header + How It Works Strip
# ---------------------------------------------------------------------------
with st.container(border=True):
    with st.container(horizontal=True, vertical_alignment="center"):
        with st.container(gap=None):
            st.title("FinTax", icon=":material/shield:", anchor=False)
            st.markdown(
                "Upload your bank statement. The AI agent categorizes every transaction and prepares an explainable tax estimate."
            )
            st.caption(
                "Estimate only, not tax advice. / Hanya estimasi, bukan nasihat pajak."
            )
        with st.container(
            horizontal=True,
            horizontal_alignment="right",
            vertical_alignment="center",
            width="content",
        ):
            if llm.available:
                st.badge("Gemini AI active", icon=":material/auto_awesome:", color="green")
            else:
                st.badge("Rules-only mode", icon=":material/rule:", color="orange")
            st.badge(f"Rules {TAX_RULES_VERSION}", icon=":material/verified:", color="blue")

    with st.grid(4, gap="small"):
        with st.container(border=True):
            st.markdown(":material/upload_file: **1. Upload CSV**")
            st.caption("Mutasi rekening (`date`, `description`, `amount`, `type`)")
        with st.container(border=True):
            st.markdown(":material/neurology: **2. AI categorizes**")
            st.caption("Deterministic rules via MCP first, Gemini for ambiguous lines")
        with st.container(border=True):
            st.markdown(":material/fact_check: **3. You review**")
            st.caption("Inspect low-confidence or FX rows and recompute")
        with st.container(border=True):
            st.markdown(":material/calculate: **4. Tax estimate**")
            st.caption("NPPN vs. bookkeeping comparison + CSV/Excel export")

if not llm.available:
    st.info(
        "Running in rules-only mode; ambiguous rows go to human review.",
        title="No Gemini API key configured",
        icon=":material/info:",
    )

# ---------------------------------------------------------------------------
# Primary Navigation Tabs
# ---------------------------------------------------------------------------
tab_run, tab_review, tab_result, tab_log, tab_wallet = st.tabs(
    [TAB_RUN, TAB_REVIEW, TAB_RESULT, TAB_LOG, TAB_WALLET],
    key="main_tabs",
    on_change="rerun",
)

# ===========================================================================
# TAB 1: RUN (Hero CSV Upload -> Preview & Validation -> Settings -> Results)
# ===========================================================================
with tab_run:
    with st.container(border=True):
        st.subheader("Upload bank statement CSV", icon=":material/upload_file:")
        upload_col, sample_col = st.columns([1.65, 1.0], gap="large", vertical_alignment="top")

        with upload_col:
            uploaded_file = st.file_uploader(
                "Bank statement CSV / Unggah CSV mutasi rekening",
                type=["csv"],
                key="csv_file_uploader",
                help="Accepted: .csv (comma or semicolon). Expected columns: date (tanggal), description (keterangan), amount (nominal), optional type (CR/DB).",
            )
            st.caption(
                "Expected columns: `date` (or `tanggal`), `description` (or `keterangan`), `amount` (or `nominal`), "
                "and optional `type` (`CR`/`DB`). Supports `Rp 15.000.000`, `,` or `;` delimiters."
            )

        with sample_col:
            st.markdown("**Or test in one click**")
            st.caption("No CSV handy? Load a built-in Indonesian freelancer dataset.")
            if st.button(
                "Try with sample data",
                icon=":material/dataset:",
                type="secondary",
                width="stretch",
                key="btn_load_clean_sample",
                help="Loads sample_data/freelancer_clean.csv (30 transactions)",
            ):
                st.session_state["csv_bytes"] = SAMPLE_CLEAN_PATH.read_bytes()
                st.session_state["csv_name"] = SAMPLE_CLEAN_PATH.name
                st.session_state["csv_source"] = "sample"
                st.rerun()

            if st.button(
                "Try edge cases sample",
                icon=":material/science:",
                type="secondary",
                width="stretch",
                key="btn_load_edge_sample",
                help="Loads sample_data/freelancer_edge_cases.csv (FX, reimbursements, mixed transfers)",
            ):
                st.session_state["csv_bytes"] = SAMPLE_EDGE_PATH.read_bytes()
                st.session_state["csv_name"] = SAMPLE_EDGE_PATH.name
                st.session_state["csv_source"] = "sample"
                st.rerun()

        # Reconcile uploaded file vs sample button state
        if uploaded_file is not None:
            upload_sig = (uploaded_file.name, uploaded_file.size)
            if upload_sig != st.session_state["last_upload_sig"]:
                st.session_state["csv_bytes"] = uploaded_file.getvalue()
                st.session_state["csv_name"] = uploaded_file.name
                st.session_state["csv_source"] = "upload"
                st.session_state["last_upload_sig"] = upload_sig
        elif st.session_state["csv_source"] == "upload":
            st.session_state["csv_bytes"] = None
            st.session_state["csv_name"] = None
            st.session_state["csv_source"] = None
            st.session_state["last_upload_sig"] = None

    active_bytes: bytes | None = st.session_state.get("csv_bytes")
    active_name: str | None = st.session_state.get("csv_name")

    parsed_preview: dict[str, Any] | None = None
    csv_ready = False

    if active_bytes is not None and active_name is not None:
        with st.container(border=True):
            with st.container(horizontal=True, vertical_alignment="center"):
                st.markdown(f"**Selected file:** `{active_name}` ({len(active_bytes):,} bytes)")
                if st.session_state.get("csv_source") == "sample":
                    if st.button(
                        "Clear sample",
                        icon=":material/close:",
                        key="btn_clear_sample",
                        type="secondary",
                    ):
                        st.session_state["csv_bytes"] = None
                        st.session_state["csv_name"] = None
                        st.session_state["csv_source"] = None
                        st.rerun()

            if len(active_bytes.strip()) == 0:
                st.error(
                    f"`{active_name}` is empty. Upload a bank-statement CSV with header columns "
                    "`date, description, amount` (and optional `type`).",
                    title="Empty CSV file",
                    icon=":material/error:",
                )
            else:
                try:
                    parsed_preview = parse_csv_cached(active_bytes, os.getenv("SANDBOX", "local"))
                    valid_rows = parsed_preview.get("rows", [])
                    rejected_rows = parsed_preview.get("rejected", [])

                    m1, m2, m3 = st.columns(3, gap="small")
                    m1.metric("Rows read", str(len(valid_rows)), border=True, height="stretch")
                    m2.metric("Rows rejected", str(len(rejected_rows)), border=True, height="stretch")
                    m3.metric(
                        "Delimiter",
                        repr(parsed_preview.get("delimiter", ",")),
                        border=True,
                        height="stretch",
                    )

                    if rejected_rows:
                        rej_lines = [
                            f"- Row {item.get('row')}: {item.get('reason')} (`{item.get('raw')}`)"
                            for item in rejected_rows[:10]
                        ]
                        st.warning(
                            f"{len(rejected_rows)} row(s) could not be parsed and were excluded:\n"
                            + "\n".join(rej_lines),
                            title="CSV validation warnings",
                            icon=":material/warning:",
                        )

                    if not valid_rows:
                        st.error(
                            "No valid transaction rows could be parsed from this file. "
                            "Check date formats (`YYYY-MM-DD` or `DD/MM/YYYY`) and numeric amounts.",
                            title="No valid rows found",
                            icon=":material/error:",
                        )
                    else:
                        csv_ready = True
                        preview_df = pd.DataFrame(valid_rows).head(8)
                        st.dataframe(
                            preview_df,
                            hide_index=True,
                            alt=f"Preview of first {len(preview_df)} parsed transaction rows from {active_name}",
                        )
                except Exception as exc:  # noqa: BLE001
                    st.error(
                        f"Could not validate `{active_name}`: {exc}",
                        title="CSV validation error",
                        icon=":material/error:",
                    )

        # Settings + Primary Action
        if csv_ready:
            with st.container(border=True):
                st.subheader("Tax profile & settings", icon=":material/tune:")
                s1, s2, s3, s4 = st.columns([1.0, 1.8, 1.4, 1.2], gap="medium")
                s1.selectbox("PTKP status", options=PTKP_OPTIONS, key="ptkp_status")
                s2.selectbox(
                    "Profession",
                    options=prof_codes,
                    format_func=lambda code: prof_labels[code],
                    key="profession",
                )
                s3.selectbox(
                    "NPPN region group",
                    options=REGION_OPTIONS,
                    format_func=lambda code: REGION_LABELS[code],
                    help="PER-17/PJ/2015 Pasal 4: 10 provincial capitals, other capitals, or other regions.",
                    key="region_group",
                )
                s4.number_input(
                    "Tax credit / PPh withheld (Rp)",
                    min_value=0,
                    step=500_000,
                    key="tax_credit",
                    help="Existing withholding slips (bukti potong) credited against final tax payable.",
                )

                st.checkbox(
                    "Annualize if statement covers fewer than 12 months (projection)",
                    key="annualize",
                )

                with st.expander("Advanced options", icon=":material/settings:"):
                    a1, a2 = st.columns(2, gap="medium")
                    with a1:
                        st.checkbox("Manual norma % override (demo only)", key="use_override")
                        st.number_input(
                            "Norma %",
                            min_value=1.0,
                            max_value=100.0,
                            step=1.0,
                            disabled=not st.session_state["use_override"],
                            key="norm_pct",
                        )
                    with a2:
                        st.checkbox(
                            "Use Gemini AI for ambiguous rows",
                            disabled=not llm.available,
                            key="use_ai_toggle",
                            help="Requires GEMINI_API_KEY. Disabled automatically in rules-only mode.",
                        )
                        st.caption(
                            f"Rules version: `{TAX_RULES_VERSION}` · "
                            f"Toolbox: `{os.getenv('TOOLBOX', 'mcp')}` · "
                            f"Sandbox: `{os.getenv('SANDBOX', 'local')}`"
                        )

                run_clicked = st.button(
                    "Categorize and calculate",
                    icon=":material/play_circle:",
                    type="primary",
                    width="stretch",
                    key="btn_categorize_calculate",
                )

            if run_clicked:
                settings = current_settings()
                steps_seen: dict[str, dict[str, Any]] = {}
                with st.status("Running FinTax agent pipeline...", expanded=True) as status_box:
                    progress_bar = st.progress(0.0, text="Starting pipeline...")
                    live_steps_box = st.empty()

                    def on_pipeline_event(step: dict[str, Any]) -> None:
                        steps_seen[step["name"]] = step
                        label, pct = STEP_LABELS.get(step["name"], (step["name"], 0.5))
                        if step.get("status") == "running":
                            progress_bar.progress(max(0.0, pct - 0.1), text=f"{label}...")
                        else:
                            progress_bar.progress(pct, text=label)
                        live_steps_box.markdown(render_step_markdown(list(steps_seen.values())))

                    try:
                        run_res = run_pipeline(
                            active_bytes,
                            active_name,
                            settings,
                            get_runner(),
                            get_toolbox(),
                            llm if settings.use_ai else None,
                            on_event=on_pipeline_event,
                        )
                        st.session_state["result"] = run_res
                        status_box.update(
                            label=f"Done · {len(run_res['rows'])} transactions categorized",
                            state="complete",
                            expanded=False,
                        )
                    except Exception as exc:  # noqa: BLE001
                        status_box.update(label="Pipeline failed", state="error", expanded=True)
                        st.error(
                            f"Could not complete run: {exc}",
                            title="Pipeline error",
                            icon=":material/error:",
                        )

    # Inline results summary inside Run tab
    result: dict[str, Any] | None = st.session_state.get("result")
    if result:
        summary = result["summary"]
        tax = result["tax"]
        rec = tax.get("recommendation")
        nppn = tax.get("nppn")
        bk = tax["bookkeeping"]

        with st.container(border=True):
            with st.container(horizontal=True, vertical_alignment="center"):
                st.subheader("Tax estimate & categorized transactions", icon=":material/insights:")
                st.caption(f"Run `{result['run_id']}` · File `{result['meta'].get('filename', '-')}`")

            with st.grid(5, gap="small"):
                st.metric(
                    "Gross taxable income",
                    fmt_rp(summary["gross"]),
                    f"{summary['months']} mo(s)",
                    delta_color="off",
                    delta_arrow="off",
                    border=True,
                    height="stretch",
                )
                st.metric(
                    "Deductible expenses",
                    fmt_rp(summary["expenses"]),
                    "Itemized DB",
                    delta_color="off",
                    delta_arrow="off",
                    border=True,
                    height="stretch",
                )
                st.metric(
                    "NPPN tax payable",
                    fmt_rp(nppn["tax_payable"]) if nppn else "N/A",
                    nppn["position"].replace("_", " ").title() if nppn else "Unavailable",
                    delta_color="off",
                    delta_arrow="off",
                    border=True,
                    height="stretch",
                )
                st.metric(
                    "Bookkeeping tax payable",
                    fmt_rp(bk["tax_payable"]),
                    bk["position"].replace("_", " ").title(),
                    delta_color="off",
                    delta_arrow="off",
                    border=True,
                    height="stretch",
                )
                st.metric(
                    "Recommended mode",
                    rec["mode"] if rec else "Bookkeeping",
                    f"Saves {fmt_rp(rec['saving'])}" if rec else "Only mode available",
                    delta_color="green" if rec else "off",
                    delta_arrow="off",
                    border=True,
                    height="stretch",
                )

            review_rows = [r for r in result["rows"] if r["label"] in REVIEW_LABELS]
            if review_rows:
                with st.container(horizontal=True, vertical_alignment="center"):
                    st.warning(
                        f"**{len(review_rows)} row(s)** need human review "
                        f"(`{REVIEW}`, `{FOREIGN}`, or `{SALES}`) and are excluded from the tax base until reviewed.",
                        title="Human review recommended",
                        icon=":material/warning:",
                    )
                    st.button(
                        "Open Review tab",
                        icon=":material/fact_check:",
                        type="primary",
                        key="btn_jump_review",
                        on_click=go_to_review_tab,
                    )

            for warning_msg in result.get("warnings", []):
                st.warning(warning_msg, icon=":material/warning:")

            # Category breakdown ECharts bar chart
            cat_df = build_category_breakdown(result["rows"])
            if not cat_df.empty:
                top_cat = cat_df.iloc[0]["Category"]
                st.echarts_chart(
                    {
                        "tooltip": {"trigger": "axis", "valueFormatter": "%,d"},
                        "dataset": {"source": cat_df},
                        "grid": {"left": "3%", "right": "4%", "bottom": "6%", "containLabel": True},
                        "xAxis": {"type": "value"},
                        "yAxis": {"type": "category", "inverse": True},
                        "series": [
                            {
                                "type": "bar",
                                "name": "Total (IDR)",
                                "encode": {"x": "Total (IDR)", "y": "Category"},
                            }
                        ],
                    },
                    height=max(200, 60 + 36 * len(cat_df)),
                    alt=f"Transaction total in IDR by category, largest in {top_cat}",
                )

            # Row-level table with label, reason, confidence, source
            tx_cols = ["row", "date", "description", "type", "amount", "label", "reason", "confidence", "source"]
            tx_df = pd.DataFrame(result["rows"])[tx_cols]
            styled_df = tx_df.style.apply(highlight_review_rows, axis=1)
            st.dataframe(
                styled_df,
                hide_index=True,
                column_config={
                    "row": st.column_config.NumberColumn("Row", format="%d"),
                    "amount": st.column_config.NumberColumn("Amount (Rp)", format="%d"),
                    "confidence": st.column_config.ProgressColumn(
                        "Confidence", min_value=0.0, max_value=1.0, format="%.2f"
                    ),
                },
                alt=f"Categorized transactions table with {len(tx_df)} rows and {len(review_rows)} flagged for review",
            )

            render_export_buttons(result, key_prefix="run_tab")

    with st.expander("Known limitations & tax disclaimer", icon=":material/info:"):
        st.markdown(
            """
- **Estimate only:** Calculations are estimates for preparation and do not replace an official SPT / Coretax filing or certified tax advice.
- **Unverified norma rates:** Industry NPPN percentages come from a secondary source (`verified: false`) and should be confirmed against PER-17/PJ/2015 Lampiran I. Professions without a norma cannot compute NPPN unless a demo override is enabled.
- **Foreign currency & marketplace sales:** Rows labeled `FOREIGN_CURRENCY_REVIEW` or `ONLINE_SALES_REVIEW` are excluded until converted/verified in the **Review** tab (using the official KMK tax exchange rate).
- **Rules-only fallback:** When `GEMINI_API_KEY` is unset, ambiguous transactions are routed to human review rather than guessed.
            """.strip()
        )

# ===========================================================================
# TAB 2: REVIEW (Human-in-the-loop editor + recompute)
# ===========================================================================
if tab_review.open:
    with tab_review:
        res_review: dict[str, Any] | None = st.session_state.get("result")
        if not res_review:
            st.info(
                "Upload a CSV or load sample data in the **Run** tab first.",
                title="No run loaded yet",
                icon=":material/info:",
            )
        else:
            st.subheader("Review & override classifications", icon=":material/fact_check:")
            st.caption(
                "Rows marked `NEEDS_REVIEW`, `FOREIGN_CURRENCY_REVIEW`, or `ONLINE_SALES_REVIEW` are excluded "
                "from taxable totals until you assign a label. For foreign-currency rows, enter the IDR equivalent "
                "using the official KMK tax exchange rate."
            )

            has_review_rows = any(r["label"] in REVIEW_LABELS for r in res_review["rows"])
            only_flagged = st.toggle(
                "Show only rows needing review",
                value=has_review_rows,
                key="review_only_flagged",
            )

            full_df = pd.DataFrame(res_review["rows"])
            view_df = full_df[full_df["label"].isin(REVIEW_LABELS)] if only_flagged else full_df
            cols = ["row", "date", "description", "type", "amount", "label", "confidence", "source", "reason"]

            if view_df.empty:
                st.success(
                    "No rows currently require review. Toggle off the filter above to inspect or edit any transaction.",
                    icon=":material/check_circle:",
                )
            else:
                edited_df = st.data_editor(
                    view_df[cols],
                    hide_index=True,
                    width="stretch",
                    key=f"review_editor_{res_review['run_id']}_{only_flagged}",
                    disabled=[c for c in cols if c not in ("amount", "label")],
                    column_config={
                        "label": st.column_config.SelectboxColumn("Label", options=LABELS, required=True),
                        "amount": st.column_config.NumberColumn("Amount (Rp)", min_value=0, step=1000, format="%d"),
                        "confidence": st.column_config.ProgressColumn(
                            "Confidence", min_value=0.0, max_value=1.0, format="%.2f"
                        ),
                    },
                    alt="Editable transaction review table to override labels or IDR amounts",
                )

                if st.button(
                    "Apply changes & recompute tax",
                    icon=":material/check_circle:",
                    type="primary",
                    key="btn_apply_review",
                ):
                    merged = {
                        r["row"]: {"row": r["row"], "label": r["label"], "amount": r["amount"]}
                        for r in res_review["rows"]
                    }
                    for _, edited_row in edited_df.iterrows():
                        merged[int(edited_row["row"])] = {
                            "row": int(edited_row["row"]),
                            "label": edited_row["label"],
                            "amount": int(edited_row["amount"]),
                        }
                    settings = current_settings()
                    try:
                        updated = recompute(
                            res_review,
                            list(merged.values()),
                            settings,
                            get_toolbox(),
                            llm if settings.use_ai else None,
                        )
                        st.session_state["result"] = updated
                        st.rerun()
                    except Exception as exc:  # noqa: BLE001
                        st.error(
                            f"Recomputation failed: {exc}",
                            title="Recompute error",
                            icon=":material/error:",
                        )

# ===========================================================================
# TAB 3: RESULT (Full NPPN vs Bookkeeping Comparison + Brackets + Exports)
# ===========================================================================
if tab_result.open:
    with tab_result:
        res_view: dict[str, Any] | None = st.session_state.get("result")
        if not res_view:
            st.info(
                "Run a bank statement in the **Run** tab to view the full NPPN vs. bookkeeping comparison.",
                title="No run loaded yet",
                icon=":material/info:",
            )
        else:
            s = res_view["summary"]
            t = res_view["tax"]
            rec = t.get("recommendation")
            best = t["nppn"] if (rec and rec["mode"] == "NPPN") else t["bookkeeping"]

            st.subheader("Detailed tax comparison (NPPN vs. bookkeeping)", icon=":material/analytics:")

            with st.grid(5, gap="small"):
                st.metric("Gross income", fmt_rp(s["gross"]), border=True, height="stretch")
                st.metric("Deductible expenses", fmt_rp(s["expenses"]), border=True, height="stretch")
                st.metric("Neto (recommended)", fmt_rp(best["neto"]), border=True, height="stretch")
                st.metric("PKP", fmt_rp(best["pkp"]), border=True, height="stretch")
                st.metric(
                    "Tax payable",
                    fmt_rp(best["tax_payable"]),
                    best["position"].replace("_", " ").title(),
                    delta_color="off",
                    delta_arrow="off",
                    border=True,
                    height="stretch",
                )

            if rec:
                st.success(
                    f"Lower tax with **{rec['mode']}**: saves {fmt_rp(rec['saving'])} before credits. {rec['caveat']}",
                    title="Mode recommendation",
                    icon=":material/recommend:",
                )
            if t.get("nppn_error"):
                st.warning(
                    f"NPPN unavailable: {t['nppn_error']}. Enable a manual norma override under Advanced options to simulate.",
                    title="NPPN notice",
                    icon=":material/warning:",
                )

            left_col, right_col = st.columns(2, gap="large")
            for col, mode_key, mode_title in ((left_col, "nppn", "NPPN"), (right_col, "bookkeeping", "Bookkeeping")):
                with col:
                    with st.container(border=True):
                        st.markdown(f"**{mode_title}**")
                        mode_data = t.get(mode_key)
                        if mode_data:
                            mode_df = pd.DataFrame(
                                [
                                    ("Neto", fmt_rp(mode_data["neto"])),
                                    (f"PTKP ({mode_data['ptkp_status']})", fmt_rp(mode_data["ptkp"])),
                                    ("PKP", fmt_rp(mode_data["pkp"])),
                                    ("Tax before credit", fmt_rp(mode_data["tax_before_credit"])),
                                    ("Tax credit", fmt_rp(mode_data["tax_credit"])),
                                    ("Tax payable", fmt_rp(mode_data["tax_payable"])),
                                ],
                                columns=["Item", "Amount"],
                            )
                            st.dataframe(
                                mode_df,
                                hide_index=True,
                                alt=f"{mode_title} tax calculation summary breakdown",
                            )
                            with st.expander("Pasal 17 progressive tax brackets", icon=":material/stacked_bar_chart:"):
                                st.dataframe(
                                    pd.DataFrame(mode_data["brackets"]),
                                    hide_index=True,
                                    alt=f"Pasal 17 progressive brackets for {mode_title}",
                                )
                        else:
                            st.caption("Not available for the selected profession.")

            for w in res_view.get("warnings", []):
                st.warning(w, icon=":material/warning:")

            render_export_buttons(res_view, key_prefix="result_tab")
            st.caption(f"Rules version `{res_view['rules_version']}` · {export.DISCLAIMER}")

# ===========================================================================
# TAB 4: ACTIVITY LOG (Run History + Tool-call Inspector)
# ===========================================================================
if tab_log.open:
    with tab_log:
        hist_col, insp_col = st.columns([1.0, 2.0], gap="large")

        with hist_col:
            with st.container(border=True):
                st.subheader("Run history", icon=":material/history:")
                st.caption("Reload any saved pipeline run from local disk (`runs/`).")
                history = runlog.list_runs()
                if not history:
                    st.caption("No saved runs yet.")
                for item in history[:12]:
                    fname_label = item["meta"].get("filename", "?")
                    btn_label = f"{item['run_id'][:13]} · {fname_label}"
                    if st.button(
                        btn_label,
                        key=f"hist_{item['run_id']}",
                        width="stretch",
                        help=f"Gross {fmt_rp(item['gross'] or 0)} · Best mode: {item.get('mode') or '-'}",
                    ):
                        st.session_state["result"] = runlog.load_result(item["run_id"])
                        st.rerun()

        with insp_col:
            res_log: dict[str, Any] | None = st.session_state.get("result")
            with st.container(border=True):
                st.subheader("Tool-call inspector", icon=":material/terminal:")
                if not res_log:
                    st.info(
                        "Run a statement or pick a saved run from history to inspect every deterministic tool call.",
                        icon=":material/info:",
                    )
                else:
                    st.caption(
                        f"Run `{res_log['run_id']}` · File `{res_log['meta'].get('filename', '-')}` · "
                        f"Sandbox `{res_log['meta'].get('sandbox', '-')}` · Toolbox `{res_log['meta'].get('toolbox', '-')}`"
                    )
                    for idx, stp in enumerate(res_log["log"]):
                        via_part = f" · via `{stp['via']}`" if stp.get("via") else ""
                        title_str = (
                            f"{stp['name']} · `{stp.get('tool', '')}`{via_part} · "
                            f"{stp['status']} · {stp['duration_ms']} ms"
                        )
                        with st.expander(title_str, expanded=stp["name"] == "tax_calculation"):
                            if stp.get("error"):
                                st.error(stp["error"], icon=":material/error:")
                            in_col, out_col = st.columns(2, gap="medium")
                            with in_col:
                                st.caption("Input")
                                st.code(
                                    json.dumps(stp.get("input"), indent=2, ensure_ascii=False, default=str),
                                    language="json",
                                )
                            with out_col:
                                st.caption("Output")
                                st.code(
                                    json.dumps(stp.get("output"), indent=2, ensure_ascii=False, default=str),
                                    language="json",
                                )

# ===========================================================================
# TAB 5: CASHFLOW WALLET (Preserved Existing Wallet Guardrail & Estimator)
# ===========================================================================
if tab_wallet.open:
    with tab_wallet:
        with st.container(border=True):
            with st.container(horizontal=True, vertical_alignment="center"):
                with st.container(gap=None):
                    st.subheader("Cashflow wallet & tax guardrail", icon=":material/account_balance_wallet:")
                    st.caption(
                        "Deterministic waterfall budgeting (Tax reserve / Needs 55% / Safety & growth 25% / Wants 20%) "
                        "with two-step approval gate and locked tax reserve."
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
                wm1, wm2, wm3 = st.columns(3, gap="small")
                wm1.metric("Safe to spend", fmt_money(safe_to_spend, country_code), border=True, height="stretch")
                wm2.metric("Tax credits", fmt_money(tax_credits, country_code), border=True, height="stretch")
                wm3.metric(
                    "Pending queue",
                    str(wallet_status["pending_proposals_count"]),
                    border=True,
                    height="stretch",
                )

        w_main_col, w_log_col = st.columns([1.65, 1.0], gap="large")

        with w_main_col:
            w_tab_income, w_tab_expense, w_tab_est = st.tabs(
                [
                    ":material/account_balance_wallet: Income allocation",
                    ":material/security: Expense guardrail",
                    ":material/public: Global tax estimator",
                ]
            )

            with w_tab_income:
                with st.container(border=True):
                    st.markdown("**Propose & authorize income allocation**")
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
                            effective_withheld = (
                                int(withheld_tax) if active_category == "taxable_withheld" else 0
                            )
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

            with w_tab_expense:
                with st.container(border=True):
                    st.markdown("**Expense guardrail**")
                    st.caption(
                        "Record spending from needs, wants, or safety_growth. Any withdrawal from tax_reserve is hard-blocked."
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

            with w_tab_est:
                with st.container(border=True):
                    st.markdown("**Global freelance tax estimator (ID / US / SG)**")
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
                        st.dataframe(
                            pd.DataFrame(est["steps"]),
                            hide_index=True,
                            alt=f"Step-by-step annual tax calculation breakdown for {ec}",
                        )

        with w_log_col:
            with st.container(border=True):
                with st.container(horizontal=True, vertical_alignment="center"):
                    with st.container(gap=None):
                        st.markdown("**Wallet audit log**")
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
                    st.caption("No wallet events recorded yet.")
                else:
                    with st.container(height=420, border=True):
                        for idx, entry in enumerate(log_entries, start=1):
                            st.markdown(format_audit_line(idx, entry))
