"""
export.py - Build downloadable files from a run result (CSV + Excel).
Buat file unduhan dari hasil run (CSV + Excel). Includes rules version + timestamp (audit trail).
"""
from __future__ import annotations
import csv, io
from datetime import datetime, timezone

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment

DISCLAIMER = "Estimate only, not tax advice. / Hanya estimasi, bukan nasihat pajak."
_TX_COLS = ["row", "date", "description", "type", "amount", "label", "confidence", "source", "reason"]


def transactions_csv(result: dict) -> bytes:
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=_TX_COLS, extrasaction="ignore")
    w.writeheader()
    w.writerows(result["rows"])
    return buf.getvalue().encode("utf-8-sig")


def _summary_pairs(result: dict) -> list[tuple[str, object]]:
    s, t = result["summary"], result["tax"]
    pairs = [("Run ID", result["run_id"]), ("Generated (UTC)", datetime.now(timezone.utc).isoformat(timespec="seconds")),
             ("Tax rules version", t["bookkeeping"]["rules_version"]), ("PTKP status", t["bookkeeping"]["ptkp_status"]),
             ("Gross taxable income (IDR)", s["gross"]), ("Deductible expenses (IDR)", s["expenses"]),
             ("Period", f'{s["period_start"]} to {s["period_end"]} ({s["months"]} months)')]
    for key, title in (("nppn", "NPPN"), ("bookkeeping", "Bookkeeping")):
        m = t.get(key)
        if m:
            pairs += [(f"[{title}] Neto", m["neto"]), (f"[{title}] PTKP", m["ptkp"]), (f"[{title}] PKP", m["pkp"]),
                      (f"[{title}] Tax before credit", m["tax_before_credit"]), (f"[{title}] Tax credit", m["tax_credit"]),
                      (f"[{title}] Tax payable (negative = overpaid)", m["tax_payable"])]
        elif key == "nppn":
            pairs.append(("[NPPN] unavailable", t.get("nppn_error")))
    rec = t.get("recommendation")
    if rec:
        pairs.append(("Lower-tax mode", f'{rec["mode"]} (saves {rec["saving"]})'))
    pairs += [("Warning", w) for w in result["warnings"]] + [("Disclaimer", DISCLAIMER)]
    return pairs


def summary_csv(result: dict) -> bytes:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["item", "value"])
    w.writerows(_summary_pairs(result))
    return buf.getvalue().encode("utf-8-sig")


def to_xlsx(result: dict) -> bytes:
    wb = Workbook()
    head = Font(bold=True, color="FFFFFF")
    fill = PatternFill("solid", fgColor="1F4E79")

    ws = wb.active
    ws.title = "Summary"
    ws.append(["Item", "Value"])
    for row in _summary_pairs(result):
        ws.append(list(row))
    ws.column_dimensions["A"].width = 44
    ws.column_dimensions["B"].width = 70

    tx = wb.create_sheet("Transactions")
    tx.append(_TX_COLS)
    for r in result["rows"]:
        tx.append([r.get(c) for c in _TX_COLS])
    for col, width in zip("ABCDEFGHI", (6, 12, 44, 6, 14, 24, 11, 8, 60)):
        tx.column_dimensions[col].width = width

    au = wb.create_sheet("Audit trail")
    au.append(["step", "tool", "status", "duration_ms", "started_at", "error"])
    for s in result["log"]:
        au.append([s["name"], s.get("tool", ""), s["status"], s["duration_ms"], s["started_at"], s.get("error") or ""])
    au.column_dimensions["A"].width = 24
    au.column_dimensions["F"].width = 60

    for sheet in (ws, tx, au):
        for c in sheet[1]:
            c.font, c.fill, c.alignment = head, fill, Alignment(vertical="center")
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
