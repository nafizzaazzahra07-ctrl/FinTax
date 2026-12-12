"""
wallet_engine.py - Deterministic SQLite personal cashflow & tax-guardrail engine.
Mesin pengelolaan arus kas pribadi & guardrail pajak berbasis SQLite (tanpa LLM).

RULES: int Rupiah & Decimal only (no float), deterministic, every call returns activity_log (list[str]).
ATURAN: wajib int Rupiah & Decimal (tanpa float), deterministik, tiap fungsi mengembalikan activity_log.
"""
from __future__ import annotations

import os
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation, ROUND_DOWN
from pathlib import Path
from typing import Any

from mcp_server.tax_rules import PTKP_BASE

# ---------------------------------------------------------------------------
# Constants & allocation ratios / Konstanta & rasio alokasi
# ---------------------------------------------------------------------------
DEFAULT_DB_PATH = Path(
    os.getenv("WALLET_DB_PATH", Path(__file__).resolve().parent.parent / "runs" / "wallet_state.db")
)

BUCKETS = ("tax_reserve", "needs", "safety_growth", "wants")
SPENDABLE_BUCKETS = ("needs", "safety_growth", "wants")
INCOME_CATEGORIES = ("non_taxable", "taxable_withheld", "taxable_gross")

NEEDS_RATE = Decimal("0.55")            # 55% kebutuhan pokok
SAFETY_GROWTH_RATE = Decimal("0.25")    # 25% dana darurat & tabungan/investasi
WANTS_RATE = Decimal("0.20")            # 20% sekunder/tersier (+ sisa pembulatan Rupiah)
DEFAULT_RESERVE_PCT = Decimal("2.5")    # 2.5% cadangan pajak default (estimasi NPPN 50% x 5%)
PTKP_TK0_LIMIT = PTKP_BASE              # Rp54.000.000 dari mcp_server.tax_rules


# ---------------------------------------------------------------------------
# Validation & numeric helpers / Helper validasi & kalkulasi presisi
# ---------------------------------------------------------------------------
def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _log_msg(action: str, detail: str) -> str:
    return f"[{_now()}] {action}: {detail}"


def _fmt_rp(amount: int) -> str:
    return f"Rp{amount:,}".replace(",", ".")


def _require_int(value: Any, name: str, *, min_value: int = 0) -> int:
    """Validate strict integer Rupiah input (reject bool and float)."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{name} must be an integer Rupiah amount, got {type(value).__name__}.")
    if value < min_value:
        raise ValueError(f"{name} must be >= {min_value}.")
    return value


def _parse_pct(value: Decimal | str | int) -> Decimal:
    """Parse percentage (0..100) into Decimal without float."""
    if isinstance(value, (bool, float)):
        raise ValueError(f"reserve_rate_pct must be Decimal, str, or int, got {type(value).__name__}.")
    try:
        pct = value if isinstance(value, Decimal) else Decimal(str(value))
    except (InvalidOperation, ValueError) as exc:
        raise ValueError(f"Invalid reserve_rate_pct: {value!r}") from exc
    if not pct.is_finite() or pct < Decimal("0") or pct >= Decimal("100"):
        raise ValueError("reserve_rate_pct must be >= 0 and < 100.")
    return pct


def _mul_floor(amount: int, rate: Decimal) -> int:
    """Multiply integer Rupiah by Decimal rate and floor (ROUND_DOWN) to whole Rupiah."""
    return int((Decimal(amount) * rate).to_integral_value(rounding=ROUND_DOWN))


def _resolve_db_path(db_path: str | Path | None = None) -> Path:
    return Path(db_path) if db_path is not None else Path(DEFAULT_DB_PATH)


# ---------------------------------------------------------------------------
# SQLite persistence / Penyimpanan state SQLite
# ---------------------------------------------------------------------------
@contextmanager
def _db_session(db_path: str | Path | None = None):
    """Open SQLite connection, ensure tables & seed rows exist, commit atomically, and close."""
    path = _resolve_db_path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    try:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS buckets (
                name TEXT PRIMARY KEY,
                balance INTEGER NOT NULL DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS wallet_metrics (
                key TEXT PRIMARY KEY,
                value INTEGER NOT NULL DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS proposals (
                proposal_id TEXT PRIMARY KEY,
                amount INTEGER NOT NULL,
                income_category TEXT NOT NULL,
                withheld_tax INTEGER NOT NULL,
                reserve_rate_pct TEXT NOT NULL,
                tax_reserve_add INTEGER NOT NULL,
                tax_credit_add INTEGER NOT NULL,
                ytd_gross_add INTEGER NOT NULL,
                net_disposable INTEGER NOT NULL,
                needs_add INTEGER NOT NULL,
                safety_growth_add INTEGER NOT NULL,
                wants_add INTEGER NOT NULL,
                description TEXT NOT NULL DEFAULT '',
                tx_date TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL,
                created_at TEXT NOT NULL,
                resolved_at TEXT
            );
            CREATE TABLE IF NOT EXISTS ledger_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                event_type TEXT NOT NULL,
                bucket TEXT,
                amount INTEGER NOT NULL,
                description TEXT NOT NULL DEFAULT '',
                tx_date TEXT NOT NULL DEFAULT '',
                proposal_id TEXT,
                created_at TEXT NOT NULL
            );
            """
        )
        for bucket in BUCKETS:
            conn.execute("INSERT OR IGNORE INTO buckets (name, balance) VALUES (?, 0)", (bucket,))
        for key in ("tax_credit_collected", "ytd_taxable_gross"):
            conn.execute("INSERT OR IGNORE INTO wallet_metrics (key, value) VALUES (?, 0)", (key,))
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def _read_balances(conn: sqlite3.Connection) -> dict[str, int]:
    rows = conn.execute("SELECT name, balance FROM buckets").fetchall()
    balances = {b: 0 for b in BUCKETS}
    for r in rows:
        balances[r["name"]] = int(r["balance"])
    return balances


def _read_metrics(conn: sqlite3.Connection) -> dict[str, int]:
    rows = conn.execute("SELECT key, value FROM wallet_metrics").fetchall()
    metrics = {"tax_credit_collected": 0, "ytd_taxable_gross": 0}
    for r in rows:
        metrics[r["key"]] = int(r["value"])
    return metrics


def _record_event(
    conn: sqlite3.Connection,
    event_type: str,
    amount: int,
    description: str = "",
    tx_date: str = "",
    bucket: str | None = None,
    proposal_id: str | None = None,
) -> None:
    conn.execute(
        """
        INSERT INTO ledger_events (event_type, bucket, amount, description, tx_date, proposal_id, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (event_type, bucket, amount, description, tx_date, proposal_id, _now()),
    )


# ---------------------------------------------------------------------------
# Public wallet & tax guardrail operations / Operasi dompet & guardrail
# ---------------------------------------------------------------------------
def propose_income_allocation(
    amount: int,
    income_category: str,
    withheld_tax: int = 0,
    description: str = "",
    tx_date: str = "",
    reserve_rate_pct: Decimal = DEFAULT_RESERVE_PCT,
    db_path: str | Path | None = None,
) -> dict[str, Any]:
    """Simulate 3-branch income waterfall and save as PENDING without modifying balances.
    Simulasikan alokasi pemasukan 3 cabang dan simpan berstatus PENDING tanpa mengubah saldo."""
    gross = _require_int(amount, "amount", min_value=1)
    withheld = _require_int(withheld_tax, "withheld_tax", min_value=0)
    if withheld > gross:
        raise ValueError("withheld_tax cannot exceed amount.")
    if not isinstance(income_category, str) or not income_category.strip():
        raise ValueError("income_category must be a non-empty string.")
    category = income_category.strip().lower()
    if category not in INCOME_CATEGORIES:
        raise ValueError(
            f"Invalid income_category '{income_category}'. Use one of: {', '.join(INCOME_CATEGORIES)}."
        )
    pct = _parse_pct(reserve_rate_pct)

    activity_log: list[str] = []

    # 3 cabang klasifikasi pemasukan sebelum pembagian 4 kantong
    if category == "non_taxable":
        tax_reserve_add = 0
        tax_credit_add = 0
        ytd_gross_add = 0
        net_disposable = gross
        activity_log.append(
            _log_msg(
                "propose_income_allocation",
                f"Transaksi diklasifikasikan sebagai non-objek pajak (non_taxable), "
                f"nol potongan pajak, net_disposable={_fmt_rp(net_disposable)}.",
            )
        )
    elif category == "taxable_withheld":
        if withheld <= 0:
            raise ValueError("income_category 'taxable_withheld' requires withheld_tax > 0.")
        tax_reserve_add = 0
        tax_credit_add = withheld
        ytd_gross_add = gross
        net_disposable = gross - withheld
        activity_log.append(
            _log_msg(
                "propose_income_allocation",
                f"Potongan PPh 21 klien {_fmt_rp(tax_credit_add)} dicatat sebagai kredit pajak "
                f"(tax_reserve_add=Rp0), sisa bersih {_fmt_rp(net_disposable)} dialokasikan ke pos pribadi.",
            )
        )
    else:  # taxable_gross
        if withheld != 0:
            raise ValueError("income_category 'taxable_gross' expects withheld_tax = 0.")
        tax_reserve_add = _mul_floor(gross, pct / Decimal("100"))
        tax_credit_add = 0
        ytd_gross_add = gross
        net_disposable = gross - tax_reserve_add
        activity_log.append(
            _log_msg(
                "propose_income_allocation",
                f"Dana cadangan pajak {_fmt_rp(tax_reserve_add)} ({pct}%) disisihkan off-the-top, "
                f"sisa bersih {_fmt_rp(net_disposable)} dialokasikan ke pos pribadi.",
            )
        )

    # Pembagian pos pribadi: sisa pembulatan Rupiah diserap oleh wants agar total tepat 100%
    needs = _mul_floor(net_disposable, NEEDS_RATE)
    safety_growth = _mul_floor(net_disposable, SAFETY_GROWTH_RATE)
    wants = net_disposable - needs - safety_growth

    proposal_id = f"prop_{uuid.uuid4().hex[:12]}"
    created_at = _now()
    with _db_session(db_path) as conn:
        conn.execute(
            """
            INSERT INTO proposals (
                proposal_id, amount, income_category, withheld_tax, reserve_rate_pct,
                tax_reserve_add, tax_credit_add, ytd_gross_add, net_disposable,
                needs_add, safety_growth_add, wants_add,
                description, tx_date, status, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'PENDING', ?)
            """,
            (
                proposal_id, gross, category, withheld, str(pct),
                tax_reserve_add, tax_credit_add, ytd_gross_add, net_disposable,
                needs, safety_growth, wants,
                description, tx_date, created_at,
            ),
        )
        _record_event(
            conn, "PROPOSE", gross, description=description, tx_date=tx_date, proposal_id=proposal_id
        )
        current_balances = _read_balances(conn)

    activity_log.append(
        _log_msg(
            "propose_income_allocation",
            f"Proposal {proposal_id} disimpan berstatus PENDING (needs={_fmt_rp(needs)}, "
            f"safety_growth={_fmt_rp(safety_growth)}, wants={_fmt_rp(wants)}); saldo belum berubah.",
        )
    )

    return {
        "proposal_id": proposal_id,
        "status": "PENDING",
        "requires_approval": True,
        "income_category": category,
        "amount": gross,
        "withheld_tax": withheld,
        "reserve_rate_pct": str(pct),
        "tax_reserve_add": tax_reserve_add,
        "tax_credit_add": tax_credit_add,
        "ytd_gross_add": ytd_gross_add,
        "net_disposable": net_disposable,
        "allocation": {
            "tax_reserve": tax_reserve_add,
            "needs": needs,
            "safety_growth": safety_growth,
            "wants": wants,
        },
        "description": description,
        "tx_date": tx_date,
        "current_balances": current_balances,
        "activity_log": activity_log,
    }


def authorize_income_allocation(
    proposal_id: str,
    approved: bool,
    db_path: str | Path | None = None,
) -> dict[str, Any]:
    """Commit or reject a PENDING allocation proposal in SQLite.
    Setujui (EXECUTED) atau tolak (REJECTED) proposal alokasi yang berstatus PENDING."""
    if not isinstance(proposal_id, str) or not proposal_id.strip():
        raise ValueError("proposal_id must be a non-empty string.")
    if not isinstance(approved, bool):
        raise ValueError("approved must be a boolean.")

    pid = proposal_id.strip()
    activity_log: list[str] = []

    with _db_session(db_path) as conn:
        row = conn.execute("SELECT * FROM proposals WHERE proposal_id = ?", (pid,)).fetchone()
        if row is None:
            raise ValueError(f"Proposal '{pid}' not found.")
        if row["status"] != "PENDING":
            raise ValueError(f"Proposal '{pid}' is already {row['status']} and cannot be re-authorized.")

        resolved_at = _now()
        if approved:
            increments = {
                "tax_reserve": int(row["tax_reserve_add"]),
                "needs": int(row["needs_add"]),
                "safety_growth": int(row["safety_growth_add"]),
                "wants": int(row["wants_add"]),
            }
            for bucket, delta in increments.items():
                conn.execute("UPDATE buckets SET balance = balance + ? WHERE name = ?", (delta, bucket))
            conn.execute(
                "UPDATE wallet_metrics SET value = value + ? WHERE key = 'tax_credit_collected'",
                (int(row["tax_credit_add"]),),
            )
            conn.execute(
                "UPDATE wallet_metrics SET value = value + ? WHERE key = 'ytd_taxable_gross'",
                (int(row["ytd_gross_add"]),),
            )
            conn.execute(
                "UPDATE proposals SET status = 'EXECUTED', resolved_at = ? WHERE proposal_id = ?",
                (resolved_at, pid),
            )
            _record_event(
                conn,
                "EXECUTE",
                int(row["amount"]),
                description=row["description"],
                tx_date=row["tx_date"],
                proposal_id=pid,
            )
            status = "EXECUTED"
            applied = increments
            activity_log.append(
                _log_msg(
                    "authorize_income_allocation",
                    f"Proposal {pid} disetujui (EXECUTED): saldo 4 kantong, "
                    f"tax_credit_collected (+{_fmt_rp(int(row['tax_credit_add']))}), dan "
                    f"ytd_taxable_gross (+{_fmt_rp(int(row['ytd_gross_add']))}) diperbarui.",
                )
            )
        else:
            conn.execute(
                "UPDATE proposals SET status = 'REJECTED', resolved_at = ? WHERE proposal_id = ?",
                (resolved_at, pid),
            )
            _record_event(
                conn,
                "REJECT",
                int(row["amount"]),
                description=row["description"],
                tx_date=row["tx_date"],
                proposal_id=pid,
            )
            status = "REJECTED"
            applied = None
            activity_log.append(
                _log_msg(
                    "authorize_income_allocation",
                    f"Proposal {pid} ditolak (REJECTED); saldo kantong tidak berubah.",
                )
            )

        balances = _read_balances(conn)
        metrics = _read_metrics(conn)

    return {
        "proposal_id": pid,
        "status": status,
        "approved": approved,
        "applied_allocation": applied,
        "balances": balances,
        "tax_credit_collected": metrics["tax_credit_collected"],
        "ytd_taxable_gross": metrics["ytd_taxable_gross"],
        "activity_log": activity_log,
    }


def record_personal_expense(
    amount: int,
    bucket: str,
    description: str = "",
    tx_date: str = "",
    db_path: str | Path | None = None,
) -> dict[str, Any]:
    """Record personal expense from needs/wants/safety_growth; hard-blocks tax_reserve.
    Catat pengeluaran dari needs/wants/safety_growth; blokir keras kantong tax_reserve."""
    expense_amt = _require_int(amount, "amount", min_value=1)
    if not isinstance(bucket, str) or not bucket.strip():
        raise ValueError("bucket must be a non-empty string.")
    target = bucket.strip().lower()

    # Guardrail keras: kantong cadangan pajak terkunci dari pengeluaran harian
    if target == "tax_reserve":
        guardrail_msg = (
            "Guardrail blocked: 'tax_reserve' is locked for tax obligations and cannot be spent."
        )
        with _db_session(db_path) as conn:
            _record_event(
                conn, "EXPENSE_BLOCKED", expense_amt, description=description, tx_date=tx_date, bucket=target
            )
            balances = _read_balances(conn)
        return {
            "status": "BLOCKED",
            "allowed": False,
            "bucket": target,
            "amount": expense_amt,
            "description": description,
            "tx_date": tx_date,
            "error": guardrail_msg,
            "warnings": [guardrail_msg],
            "balances": balances,
            "activity_log": [
                _log_msg("record_personal_expense", f"BLOCKED: percobaan penarikan {_fmt_rp(expense_amt)} dari tax_reserve ditolak.")
            ],
        }

    if target not in SPENDABLE_BUCKETS:
        raise ValueError(
            f"Invalid bucket '{bucket}'. Allowed spending buckets: {', '.join(SPENDABLE_BUCKETS)}."
        )

    with _db_session(db_path) as conn:
        prev_balance = int(
            conn.execute("SELECT balance FROM buckets WHERE name = ?", (target,)).fetchone()["balance"]
        )
        new_balance = prev_balance - expense_amt
        conn.execute("UPDATE buckets SET balance = ? WHERE name = ?", (new_balance, target))
        _record_event(conn, "EXPENSE", expense_amt, description=description, tx_date=tx_date, bucket=target)
        balances = _read_balances(conn)

    overspent = new_balance < 0
    shortfall = abs(new_balance) if overspent else 0
    warnings: list[str] = []
    activity_log = [
        _log_msg(
            "record_personal_expense",
            f"Pengeluaran {_fmt_rp(expense_amt)} dicatat pada kantong '{target}' "
            f"(saldo {_fmt_rp(prev_balance)} -> {_fmt_rp(new_balance)}).",
        )
    ]

    if overspent:
        alert = (
            f"OVERSPENDING_ALERT: pengeluaran {_fmt_rp(expense_amt)} melebihi saldo '{target}' "
            f"({_fmt_rp(prev_balance)}), defisit {_fmt_rp(shortfall)}."
        )
        warnings.append(alert)
        activity_log.append(_log_msg("record_personal_expense", alert))

    return {
        "status": "RECORDED",
        "allowed": True,
        "bucket": target,
        "amount": expense_amt,
        "description": description,
        "tx_date": tx_date,
        "previous_balance": prev_balance,
        "new_balance": new_balance,
        "overspent": overspent,
        "shortfall": shortfall,
        "warnings": warnings,
        "balances": balances,
        "activity_log": activity_log,
    }


def get_wallet_and_tax_status(db_path: str | Path | None = None) -> dict[str, Any]:
    """Return 4-bucket balances, safe_to_spend, tax metrics, and distance to PTKP TK/0.
    Kembalikan saldo 4 kantong, safe_to_spend, kredit pajak, ytd_taxable_gross, dan jarak ke PTKP TK/0."""
    with _db_session(db_path) as conn:
        balances = _read_balances(conn)
        metrics = _read_metrics(conn)
        pending_count = int(
            conn.execute("SELECT COUNT(*) AS cnt FROM proposals WHERE status = 'PENDING'").fetchone()["cnt"]
        )

    safe_to_spend = balances["needs"] + balances["wants"]
    tax_credit_collected = metrics["tax_credit_collected"]
    ytd_taxable_gross = metrics["ytd_taxable_gross"]

    # Jarak positif = masih di bawah batas PTKP TK/0; negatif = sudah melewati batas PTKP TK/0
    ptkp_distance = PTKP_TK0_LIMIT - ytd_taxable_gross
    ptkp_remaining = max(ptkp_distance, 0)
    ptkp_excess = max(-ptkp_distance, 0)
    if ytd_taxable_gross < PTKP_TK0_LIMIT:
        ptkp_status = "BELOW_PTKP_TK0"
    elif ytd_taxable_gross == PTKP_TK0_LIMIT:
        ptkp_status = "AT_PTKP_TK0"
    else:
        ptkp_status = "ABOVE_PTKP_TK0"

    activity_log = [
        _log_msg(
            "get_wallet_and_tax_status",
            f"Status ledger dibaca: safe_to_spend={_fmt_rp(safe_to_spend)}, "
            f"tax_reserve={_fmt_rp(balances['tax_reserve'])}, "
            f"tax_credit_collected={_fmt_rp(tax_credit_collected)}, "
            f"ytd_taxable_gross={_fmt_rp(ytd_taxable_gross)} ({ptkp_status}).",
        )
    ]

    return {
        "balances": balances,
        "safe_to_spend": safe_to_spend,
        "tax_credit_collected": tax_credit_collected,
        "ytd_taxable_gross": ytd_taxable_gross,
        "ptkp_tk0_limit": PTKP_TK0_LIMIT,
        "ptkp_distance": ptkp_distance,
        "ptkp_remaining": ptkp_remaining,
        "ptkp_excess": ptkp_excess,
        "ptkp_status": ptkp_status,
        "pending_proposals_count": pending_count,
        "disclaimer": "Estimate only, not tax advice. / Hanya estimasi, bukan nasihat pajak.",
        "activity_log": activity_log,
    }
