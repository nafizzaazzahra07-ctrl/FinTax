"""
streamlit_app.py - FinTax-agent UI. Agent console, not a chatbot.
UI FinTax-agent. Konsol agent, bukan chatbot.
Tabs: Run (live timeline) | Review (human-in-the-loop) | Result | Activity log
Run: streamlit run app/streamlit_app.py
"""
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import pandas as pd
import streamlit as st

# Local: load keys from .env (see .env.example). / Lokal: baca kunci dari .env.
try:
    from dotenv import load_dotenv
    load_dotenv(ROOT / ".env")
except ImportError:
    pass

# Streamlit Cloud: copy secrets into env so the agent code stays framework-agnostic.
try:
    for _k in ("GEMINI_API_KEY", "GEMINI_MODEL", "TOOLBOX", "MCP_URL", "SANDBOX",
               "SANDCOVERY_API_KEY", "SANDCOVERY_SLUG"):
        if _k in st.secrets:
            os.environ[_k] = str(st.secrets[_k])
except Exception:
    pass

from agent import export, runlog
from agent.llm import GeminiAgent
from agent.orchestrator import Settings, recompute, run_pipeline
from agent.sandbox import get_runner
from agent.toolbox import get_toolbox
from mcp_server import tax_rules as tr
from mcp_server.classify_rules import LABELS, REVIEW

st.set_page_config(page_title="FinTax-agent", page_icon="🧾", layout="wide")
st.markdown("""<style>
.block-container{padding-top:1.4rem}
.step{border:1px solid #30363d;border-radius:10px;padding:.55rem .8rem;margin:.3rem 0;background:#161B22}
.step b{color:#E6EDF3}.muted{color:#8b949e;font-size:.82rem}
.pill{display:inline-block;padding:1px 8px;border-radius:99px;font-size:.72rem;background:#1f6feb33;color:#79c0ff}
</style>""", unsafe_allow_html=True)

ICON = {"done": "✅", "running": "⏳", "error": "❌", "skipped": "⏭️"}
SAMPLES = {p.name: p for p in sorted((ROOT / "sample_data").glob("*.csv"))}


def rp(n) -> str:
    return "Rp" + f"{int(n):,}".replace(",", ".")


def timeline_html(steps) -> str:
    out = []
    for s in steps:
        via = f' <span class="pill">{s["via"]}</span>' if s.get("via") else ""
        out.append(f'<div class="step">{ICON.get(s["status"], "•")} <b>{s["name"]}</b>{via}'
                   f' <span class="muted">· {s.get("tool", "")} · {s["duration_ms"]} ms</span></div>')
    return "".join(out)


# ---------------------------------------------------------------- sidebar
llm = GeminiAgent()
with st.sidebar:
    st.title("🧾 FinTax-agent")
    st.caption("Estimate only, not tax advice. / Hanya estimasi.")
    st.subheader("Settings")
    ptkp = st.selectbox("PTKP status", [f"{k}/{d}" for k in ("TK", "K") for d in range(4)], index=0)
    profs = tr.list_professions()
    prof_label = {p["code"]: f'{p["label"]}{"" if p["has_norma"] else " (norma missing)"}' for p in profs}
    profession = st.selectbox("Profession", list(prof_label), format_func=prof_label.get)
    region = st.selectbox("Region group (NPPN)", ["provincial_capitals_10", "other_provincial_capitals", "other_regions"],
                          help="PER-17/PJ/2015 Pasal 4: 10 provincial capitals / other capitals / other regions")
    credit = st.number_input("Tax credit: withholding slips (Rp)", min_value=0, step=500_000, value=0)
    annualize = st.checkbox("Annualize if statement < 12 months", value=False)
    with st.expander("Advanced"):
        use_override = st.checkbox("Manual norma % (demo only)", value=False)
        norm_pct = st.number_input("Norma %", min_value=1.0, max_value=100.0, value=50.0, disabled=not use_override)
        use_ai = st.checkbox("Use Gemini for ambiguous rows", value=llm.available, disabled=not llm.available)
    st.caption(("🟢 Gemini key found" if llm.available else "🟡 No Gemini key: rules + human review mode")
               + f" · toolbox: `{os.getenv('TOOLBOX', 'mcp')}`")
    st.divider()
    st.subheader("Run history")
    hist = runlog.list_runs()
    if not hist:
        st.caption("No runs yet.")
    for h in hist[:8]:
        label = f'{h["run_id"][:13]} · {h["meta"].get("filename", "?")}'
        if st.button(label, key="h" + h["run_id"], width="stretch",
                     help=f'gross {rp(h["gross"] or 0)} · best: {h.get("mode")}'):
            st.session_state["result"] = runlog.load_result(h["run_id"])
            st.rerun()

settings = Settings(ptkp_status=ptkp, profession=profession, region_group=region, tax_credit=int(credit),
                    norm_rate_override=(norm_pct / 100 if use_override else None),
                    annualize=annualize, use_ai=use_ai)
result = st.session_state.get("result")

tab_run, tab_review, tab_result, tab_log = st.tabs(["▶ Run", "🔎 Review", "📊 Result", "🧾 Activity log"])

# ---------------------------------------------------------------- Run
with tab_run:
    st.subheader("1 · Give the agent a bank statement")
    src = st.radio("Source", ["Sample dataset", "Upload CSV"], horizontal=True)
    data, fname = None, None
    if src == "Sample dataset":
        fname = st.selectbox("Sample", list(SAMPLES))
        data = SAMPLES[fname].read_bytes()
    else:
        up = st.file_uploader("CSV with date, description, amount, type (CR/DB)", type=["csv"])
        if up:
            data, fname = up.getvalue(), up.name
    st.caption("Columns are auto-detected (English/Indonesian). Amounts like `Rp 15.000.000` are supported.")
    go = st.button("🚀 Run agent", type="primary", disabled=data is None)
    live = st.empty()
    if go:
        steps_seen: dict[int, dict] = {}

        def on_event(step):
            steps_seen[id(step)] = step
            live.markdown(timeline_html(list(steps_seen.values())), unsafe_allow_html=True)

        try:
            with st.spinner("Agent running…"):
                st.session_state["result"] = run_pipeline(data, fname, settings, get_runner(), get_toolbox(),
                                                          llm if use_ai else None, on_event)
            result = st.session_state["result"]
            st.success("Done. See Review / Result / Activity log.")
        except Exception as e:  # noqa: BLE001
            st.error(f"Run failed: {type(e).__name__}: {e}")
    elif result:
        live.markdown(timeline_html(result["log"]), unsafe_allow_html=True)

# ---------------------------------------------------------------- Review
with tab_review:
    if not result:
        st.info("Run the agent first.")
    else:
        st.subheader("2 · Review classification (human-in-the-loop)")
        only = st.toggle("Show only rows needing review", value=any(r["label"] == REVIEW for r in result["rows"]))
        df = pd.DataFrame(result["rows"])
        view = df[df["label"] == REVIEW] if only else df
        cols = ["row", "date", "description", "type", "amount", "label", "confidence", "source", "reason"]
        edited = st.data_editor(
            view[cols], hide_index=True, width="stretch", key=f'ed-{result["run_id"]}-{only}',
            disabled=[c for c in cols if c not in ("amount", "label")],
            column_config={
                "label": st.column_config.SelectboxColumn("label", options=LABELS, required=True),
                "amount": st.column_config.NumberColumn("amount (Rp)", min_value=0, step=1000, format="%d"),
                "confidence": st.column_config.ProgressColumn("confidence", min_value=0, max_value=1, format="%.2f"),
            })
        st.caption("Rows labelled NEEDS_REVIEW are excluded from the tax base until you decide. "
                   "For foreign-currency rows, set the amount to the IDR value using the official tax exchange rate (KMK).")
        if st.button("✅ Apply changes & recompute"):
            merged = {r["row"]: {"row": r["row"], "label": r["label"], "amount": r["amount"]} for r in result["rows"]}
            for _, e in edited.iterrows():
                merged[int(e["row"])] = {"row": int(e["row"]), "label": e["label"], "amount": int(e["amount"])}
            try:
                st.session_state["result"] = recompute(result, list(merged.values()), settings, get_toolbox(),
                                                       llm if use_ai else None)
                st.rerun()
            except Exception as e:  # noqa: BLE001
                st.error(f"{type(e).__name__}: {e}")

# ---------------------------------------------------------------- Result
with tab_result:
    if not result:
        st.info("Run the agent first.")
    else:
        s, t = result["summary"], result["tax"]
        st.subheader("3 · Tax estimate")
        rec = t.get("recommendation")
        best = t["nppn"] if (rec and rec["mode"] == "NPPN") else t["bookkeeping"]
        c = st.columns(5)
        c[0].metric("Gross income", rp(s["gross"]))
        c[1].metric("Deductible expenses", rp(s["expenses"]))
        c[2].metric("Neto", rp(best["neto"]))
        c[3].metric("PKP", rp(best["pkp"]))
        c[4].metric("Tax payable", rp(best["tax_payable"]), best["position"].replace("_", " ").title(), delta_color="off")
        if rec:
            st.success(f'Lower tax with **{rec["mode"]}**: saves {rp(rec["saving"])} before credits. {rec["caveat"]}')
        if t.get("nppn_error"):
            st.warning(f'NPPN unavailable: {t["nppn_error"]}  → fill `norma_data.json` or use Advanced → manual norma.')
        left, right = st.columns(2)
        for col, key, title in ((left, "nppn", "NPPN"), (right, "bookkeeping", "Bookkeeping")):
            with col:
                m = t.get(key)
                st.markdown(f"**{title}**")
                if m:
                    st.dataframe(pd.DataFrame([("Neto", m["neto"]), ("PTKP " + m["ptkp_status"], m["ptkp"]), ("PKP", m["pkp"]),
                                               ("Tax before credit", m["tax_before_credit"]), ("Tax credit", m["tax_credit"]),
                                               ("Tax payable", m["tax_payable"])], columns=["item", "Rp"]),
                                 hide_index=True, width="stretch")
                    with st.expander("Pasal 17 layers"):
                        st.dataframe(pd.DataFrame(m["brackets"]), hide_index=True, width="stretch")
                else:
                    st.caption("n/a")
        for w in result["warnings"]:
            st.warning(w)
        d = st.columns(3)
        d[0].download_button("⬇ Transactions CSV", export.transactions_csv(result), f'{result["run_id"]}_transactions.csv', "text/csv")
        d[1].download_button("⬇ Summary CSV", export.summary_csv(result), f'{result["run_id"]}_summary.csv', "text/csv")
        d[2].download_button("⬇ Excel (3 sheets)", export.to_xlsx(result), f'{result["run_id"]}_spt_prep.xlsx',
                             "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        st.caption(f'Rules version {result["rules_version"]} · {export.DISCLAIMER}')

# ---------------------------------------------------------------- Activity log
with tab_log:
    if not result:
        st.info("Run the agent first.")
    else:
        st.subheader(f'Run {result["run_id"]} · {result["meta"].get("filename")}')
        for stp in result["log"]:
            with st.expander(f'{ICON.get(stp["status"], "•")} {stp["name"]} · {stp.get("tool", "")} · {stp["duration_ms"]} ms'
                             + (f' · via {stp["via"]}' if stp.get("via") else ""),
                             expanded=stp["name"] == "tax_calculation"):
                if stp.get("error"):
                    st.error(stp["error"])
                a, b = st.columns(2)
                a.caption("input"); a.code(json.dumps(stp.get("input"), indent=2, ensure_ascii=False, default=str), "json")
                b.caption("output"); b.code(json.dumps(stp.get("output"), indent=2, ensure_ascii=False, default=str), "json")
