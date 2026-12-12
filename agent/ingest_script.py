"""
ingest_script.py - Self-contained CSV parser. Runs INSIDE the sandbox (subprocess/Sandcovery).
Parser CSV mandiri. Dijalankan DI DALAM sandbox (subprocess/Sandcovery).

Usage: python -m agent.ingest_script < file.csv  ->  JSON on stdout
Only stdlib on purpose, so it can run in any sandbox image. / Hanya stdlib agar portabel.
"""
from __future__ import annotations
import csv, io, json, re, sys
from datetime import datetime

_ALIASES = {
    "date": ("date", "tanggal", "tgl", "transaction date"),
    "description": ("description", "keterangan", "deskripsi", "uraian", "remarks"),
    "amount": ("amount", "nominal", "jumlah", "mutasi"),
    "type": ("type", "tipe", "jenis", "cr/db", "dc"),
}
_DATE_FORMATS = ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%d %b %Y", "%Y/%m/%d")


def parse_amount(raw: str) -> int:
    """'Rp 15.000.000' / '15,000,000.00' / '1500000' -> int Rupiah. Negative allowed."""
    s = re.sub(r"[^\d,.\-]", "", str(raw).strip())
    if not s or s in "-.,":
        raise ValueError("empty amount")
    neg = s.startswith("-")
    s = s.lstrip("-")
    if "," in s and "." in s:                      # both present: last one is the decimal mark
        dec = "," if s.rfind(",") > s.rfind(".") else "."
        s = s.replace("." if dec == "," else ",", "").replace(dec, ".")
    elif "," in s or "." in s:
        sep = "," if "," in s else "."
        parts = s.split(sep)
        if len(parts[-1]) == 3 or len(parts) > 2:  # thousand separator (Indonesian style)
            s = "".join(parts)
        else:                                      # decimal part, e.g. 12.50
            s = ".".join(parts)
    value = int(float(s))
    return -value if neg else value


def parse_date(raw: str) -> str:
    raw = str(raw).strip()
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(raw, fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue
    raise ValueError(f"unknown date format '{raw}'")


def _map_columns(header: list[str]) -> dict[str, int]:
    low = [h.strip().lower() for h in header]
    mapping = {}
    for key, names in _ALIASES.items():
        for i, h in enumerate(low):
            if h in names:
                mapping[key] = i
                break
    missing = [k for k in ("date", "description", "amount") if k not in mapping]
    if missing:
        raise ValueError(f"missing columns: {missing}. Found: {header}")
    return mapping


def parse_csv_text(text: str) -> dict:
    text = text.lstrip("\ufeff")
    first = text.splitlines()[0] if text.strip() else ""
    delim = ";" if first.count(";") > first.count(",") else ","
    reader = csv.reader(io.StringIO(text), delimiter=delim)
    rows_in = [r for r in reader if any(c.strip() for c in r)]
    if not rows_in:
        raise ValueError("empty file")
    cols = _map_columns(rows_in[0])
    rows, rejected = [], []
    for n, r in enumerate(rows_in[1:], start=2):
        try:
            amount = parse_amount(r[cols["amount"]])
            tx_type = r[cols["type"]].strip().upper() if "type" in cols else ""
            if tx_type not in ("CR", "DB"):
                tx_type = "DB" if amount < 0 else "CR"
            rows.append({
                "row": n,
                "date": parse_date(r[cols["date"]]),
                "description": r[cols["description"]].strip(),
                "amount": abs(amount),
                "type": tx_type,
            })
        except (ValueError, IndexError) as e:
            rejected.append({"row": n, "raw": r, "reason": str(e)})
    return {"rows": rows, "rejected": rejected, "delimiter": delim}


if __name__ == "__main__":
    try:
        print(json.dumps(parse_csv_text(sys.stdin.read()), ensure_ascii=False))
    except Exception as e:  # report as JSON so the caller can log it
        print(json.dumps({"error": str(e)}))
        sys.exit(1)
