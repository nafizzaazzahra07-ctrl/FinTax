"""
orchestrator.py - The agent pipeline: ingest -> classify -> (AI) -> aggregate -> tax (MCP) -> export.
Pipeline agent: ingest -> klasifikasi -> (AI) -> agregasi -> pajak (MCP) -> ekspor.

Design rule / Aturan desain:
  * Language reasoning (labels)  -> rules + Gemini, always with confidence and a reason
  * Numbers (sums, tax)          -> deterministic Python, executed through MCP tools
  * Every step is logged         -> RunLog (activity timeline in the UI)
"""
from __future__ import annotations
from dataclasses import dataclass, asdict
from datetime import date

from agent import export
from agent.llm import GeminiAgent
from agent.runlog import RunLog
from agent.sandbox import SandboxRunner
from mcp_server.classify_rules import (
    TAXABLE, NON_TAXABLE, DEDUCTIBLE, PERSONAL, FOREIGN, SALES, UNKNOWN, REVIEW, RULE_ACCEPT, LABELS)
from mcp_server.tax_rules import TAX_RULES_VERSION

REVIEW_BELOW = RULE_ACCEPT  # confidence under this -> human review


@dataclass
class Settings:
    ptkp_status: str = "TK/0"
    profession: str = "designer"
    region_group: str = "provincial_capitals_10"
    tax_credit: int = 0
    norm_rate_override: float | None = None   # demo only / hanya demo
    annualize: bool = False
    use_ai: bool = True


# ---------------------------------------------------------------------------
def _count_by_label(rows):
    out: dict[str, int] = {}
    for r in rows:
        out[r["label"]] = out.get(r["label"], 0) + 1
    return out


def _months_between(start: str, end: str) -> int:
    a, b = date.fromisoformat(start), date.fromisoformat(end)
    return (b.year - a.year) * 12 + (b.month - a.month) + 1


def aggregate(rows: list[dict], settings: Settings) -> tuple[dict, list[str]]:
    """Deterministic sums. Only CR can be income, only DB can be expense.
    Penjumlahan deterministik. Hanya CR = pendapatan, hanya DB = biaya."""
    warnings: list[str] = []
    gross = sum(r["amount"] for r in rows if r["label"] == TAXABLE and r["type"] == "CR")
    expenses = sum(r["amount"] for r in rows if r["label"] == DEDUCTIBLE and r["type"] == "DB")
    bad = [r["row"] for r in rows if (r["label"] == TAXABLE and r["type"] != "CR")
           or (r["label"] == DEDUCTIBLE and r["type"] != "DB")]
    if bad:
        warnings.append(f"Rows {bad} have a label that conflicts with CR/DB direction and were ignored.")
    for label, text in ((FOREIGN, "foreign-currency"), (SALES, "online-sales"), (REVIEW, "unreviewed")):
        sel = [r for r in rows if r["label"] == label]
        if sel:
            warnings.append(f"{len(sel)} {text} row(s), total Rp{sum(r['amount'] for r in sel):,}, are EXCLUDED "
                            "until you review them." .replace(",", "."))
    dates = sorted(r["date"] for r in rows) or [date.today().isoformat()] * 2
    start, end = dates[0], dates[-1]
    months = _months_between(start, end)
    factor_note = None
    if months < 12:
        if settings.annualize and months > 0:
            gross, expenses = gross * 12 // months, expenses * 12 // months
            factor_note = f"Annualized x12/{months} (user choice). Estimate is a projection."
        else:
            factor_note = f"Statement covers only {months} month(s), not a full tax year; not annualized."
        warnings.append(factor_note)
    return {"gross": gross, "expenses": expenses, "period_start": start, "period_end": end,
            "months": months, "annualized": bool(factor_note and settings.annualize and months < 12)}, warnings


def _apply_rules(rows, log: RunLog, toolbox):
    """Step: rule-based classification through the MCP tool. / Klasifikasi aturan lewat tool MCP."""
    with log.step("classify_rules", tool="classify_transactions (MCP)", input={"rows": len(rows)}) as s:
        res = toolbox.call("classify_transactions", {"transactions": [
            {"description": r["description"], "amount": r["amount"], "type": r["type"]} for r in rows]})["result"]
        for r, c in zip(rows, res):
            r.update(label=c["label"], confidence=c["confidence"], reason=c["reason"], source="rule")
        s["output"] = _count_by_label(rows)
        s["via"] = getattr(toolbox, "last_via", getattr(toolbox, "name", ""))


def _apply_ai(rows, log: RunLog, llm: GeminiAgent | None, settings: Settings):
    pending = [r for r in rows if r["label"] == UNKNOWN or
               (r["confidence"] < RULE_ACCEPT and r["label"] != FOREIGN)]
    if not pending:
        return
    if not (llm and llm.available and settings.use_ai):
        with log.step("classify_ai", tool="gemini", input={"rows": len(pending)}) as s:
            s["status"], s["output"] = "skipped", {"reason": "No Gemini key or AI disabled; rows go to human review."}
        for r in pending:
            r.update(label=REVIEW, reason=r["reason"] or "Needs human review.", source="rule")
        return
    with log.step("classify_ai", tool=f"gemini:{llm.model}", input={"rows": len(pending)}) as s:
        try:
            res = {x["id"]: x for x in llm.classify_rows(
                [{"id": r["row"], **{k: r[k] for k in ("date", "description", "amount", "type")}} for r in pending])}
        except Exception as e:  # noqa: BLE001  - degrade gracefully / turun dengan anggun
            s["status"], s["error"] = "error", f"{type(e).__name__}: {e}"
            res = {}
        for r in pending:
            x = res.get(r["row"])
            if x and x["confidence"] >= REVIEW_BELOW:
                r.update(label=x["label"], confidence=x["confidence"], reason=x["reason"], source="ai")
            else:
                r.update(label=REVIEW, source="ai" if x else "rule",
                         reason=(x["reason"] + " (low confidence)") if x else "AI gave no valid answer.",
                         suggested=x["label"] if x else None, confidence=x["confidence"] if x else 0.0)
        s["output"] = {"classified": sum(1 for r in pending if r["source"] == "ai" and r["label"] != REVIEW),
                       "sent_to_review": sum(1 for r in pending if r["label"] == REVIEW)}
        if s["status"] != "error":
            s["status"] = "done"


def finalize(rows, settings: Settings, toolbox, llm, log: RunLog, meta: dict) -> dict:
    """aggregate -> tax (MCP) -> export check -> save. Reused after human review.
    agregasi -> pajak (MCP) -> cek ekspor -> simpan. Dipakai ulang setelah review manusia."""
    with log.step("aggregate", tool="python", input={"rows": len(rows)}) as s:
        summary, warnings = aggregate(rows, settings)
        s["output"] = summary

    args = {"gross_income": summary["gross"], "deductible_expenses": summary["expenses"],
            "ptkp_status": settings.ptkp_status, "profession_code": settings.profession,
            "region_group": settings.region_group, "tax_credit": settings.tax_credit,
            "norm_rate_override": settings.norm_rate_override}

    if llm and llm.available and settings.use_ai:
        with log.step("llm_tool_proposal", tool=f"gemini:{llm.model}", input={k: args[k] for k in list(args)[:4]}) as s:
            try:
                proposed = llm.propose_tax_call({k: args[k] for k in
                                                 ("gross_income", "deductible_expenses", "ptkp_status", "profession_code")})
                keys = ("gross_income", "deductible_expenses", "ptkp_status", "profession_code")
                mismatch = {k: proposed.get(k) for k in keys if proposed and proposed.get(k) != args[k]} if proposed else {}
                s["output"] = {"proposed": proposed, "guardrail": "corrected: code values used" if mismatch or not proposed
                               else "verified: identical to code-computed values", "mismatch": mismatch}
                if mismatch:
                    warnings.append("Guardrail: the LLM proposed different tool arguments; code-computed values were used.")
            except Exception as e:  # noqa: BLE001
                s["status"], s["error"] = "error", f"{type(e).__name__}: {e}"

    with log.step("tax_calculation", tool="compare_tax_modes (MCP)", input=args) as s:
        tax = toolbox.call("compare_tax_modes", args)
        s["output"] = {"recommendation": tax.get("recommendation"), "nppn_error": tax.get("nppn_error"),
                       "nppn_payable": (tax.get("nppn") or {}).get("tax_payable"),
                       "bookkeeping_payable": tax["bookkeeping"]["tax_payable"]}
        s["via"] = getattr(toolbox, "last_via", getattr(toolbox, "name", ""))
    for m in ("nppn", "bookkeeping"):
        warnings += [w for w in (tax.get(m) or {}).get("warnings", []) if w not in warnings]

    result = {"run_id": log.run_id, "settings": asdict(settings), "meta": meta, "rows": rows,
              "summary": summary, "tax": tax, "warnings": warnings, "log": log.steps,
              "rules_version": TAX_RULES_VERSION}
    with log.step("export", tool="export", input={"formats": ["csv", "xlsx"]}) as s:
        s["output"] = {"transactions_csv_bytes": len(export.transactions_csv(result)),
                       "xlsx_bytes": len(export.to_xlsx(result))}
    result["log"] = log.steps
    log.save(result)
    return result


def run_pipeline(csv_bytes: bytes, filename: str, settings: Settings, runner: SandboxRunner,
                 toolbox, llm: GeminiAgent | None = None, on_event=None) -> dict:
    meta = {"filename": filename, "sandbox": runner.name, "toolbox": getattr(toolbox, "name", "")}
    log = RunLog(meta=meta, on_event=on_event)
    with log.step("ingest", tool=f"sandbox:{runner.name}", input={"filename": filename, "bytes": len(csv_bytes)}) as s:
        parsed = runner.parse_csv(csv_bytes)
        rows = [{**r, "label": "", "confidence": 0.0, "reason": "", "source": ""} for r in parsed["rows"]]
        s["output"] = {"rows": len(rows), "rejected": len(parsed["rejected"]), "rejected_detail": parsed["rejected"][:5]}
        for k in ("sandbox_id", "sandbox_ms"):
            if k in parsed:
                s["output"][k] = parsed[k]
        s["via"] = getattr(runner, "last_via", runner.name)
        if getattr(runner, "last_error", None):
            s["output"]["fallback_reason"] = runner.last_error
    _apply_rules(rows, log, toolbox)
    _apply_ai(rows, log, llm, settings)
    result = finalize(rows, settings, toolbox, llm, log, meta)
    if parsed["rejected"]:
        result["warnings"].insert(0, f"{len(parsed['rejected'])} row(s) could not be parsed and were rejected.")
    return result


def recompute(prev: dict, edited_rows: list[dict], settings: Settings, toolbox, llm=None, on_event=None) -> dict:
    """Apply human edits (label/amount) and recalculate. / Terapkan edit manusia lalu hitung ulang."""
    log = RunLog(run_id=prev["run_id"], meta=prev["meta"], on_event=on_event)
    log.steps = list(prev["log"])
    old = {r["row"]: r for r in prev["rows"]}
    changed = []
    with log.step("human_review", tool="human", input={"edited_rows": len(edited_rows)}) as s:
        rows = []
        for e in edited_rows:
            o = old[e["row"]]
            r = {**o}
            if e["label"] not in LABELS:
                raise ValueError(f"invalid label {e['label']}")
            if e["label"] != o["label"] or int(e["amount"]) != o["amount"]:
                r.update(label=e["label"], amount=int(e["amount"]), source="human", confidence=1.0,
                         reason=o["reason"] if e["label"] == o["label"] else f"Set by user (was {o['label']}).")
                changed.append(r["row"])
            rows.append(r)
        s["output"] = {"changed_rows": changed}
    return finalize(rows, settings, toolbox, llm, log, prev["meta"])
