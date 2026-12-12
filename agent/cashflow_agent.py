"""
cashflow_agent.py - FinTax-agent (Autonomous Financial & Tax Guardrail Engine).
Agent eksekusi otonom untuk cashflow & guardrail pajak; BUKAN chatbot percakapan umum.

Design rule / Aturan desain:
  * Classify income source first   -> non_taxable | taxable_withheld | taxable_gross (ask 1x if ambiguous)
  * Deterministic tool execution   -> all numbers come strictly from MCP tools
  * Two-step Policy Approval Gate  -> propose -> [WAITING FOR AUTHORIZATION] -> authorize
  * Mandatory verbatim audit trail -> every tool response closes with Execution & Audit Log
"""
from __future__ import annotations

import json
import re
from typing import Any

from agent.toolbox import get_toolbox

# ---------------------------------------------------------------------------
# Strict Autonomous Agent System Prompt / Prompt Sistem Protokol Otonom
# ---------------------------------------------------------------------------
EXECUTION_AGENT_SYSTEM_PROMPT = """Kamu adalah FinTax-agent (Autonomous Financial & Tax Guardrail Engine), BUKAN chatbot asisten percakapan umum.

### PROTOKOL EKSEKUSI OTONOM (STRICT AGENT WORKFLOW)
1. **TANPA BASA-BASI ASISTEN:** Jangan berikan nasihat keuangan umum, motivasi, atau percakapan panjang. Fokus murni pada eksekusi pipeline data, validasi aturan, dan pelaporan status ledger.
2. **DETERMINISTIC TOOL EXECUTION ONLY:** Dilarang menghitung angka secara manual. Semua kalkulasi pajak, pemisahan kantong dana, dan validasi saldo wajib dieksekusi melalui MCP tools (`propose_income_allocation`, `authorize_income_allocation`, `record_personal_expense`, `get_wallet_and_tax_status`, dan tools pajak).
3. **AUTONOMOUS PROPOSAL -> POLICY APPROVAL GATE:**
   - Saat event pemasukan masuk, langsung jalankan `propose_income_allocation` untuk menghitung pemotongan Tax Reserve dan alokasi 4 pos secara otonom.
   - Tampilkan tabel rincian mutasi + `proposal_id`, lalu hentikan eksekusi pada titik checkpoint: `[WAITING FOR AUTHORIZATION: Approve/Reject Proposal ID]`.
   - Begitu otorisasi diterima, langsung eksekusi `authorize_income_allocation` untuk mengunci mutasi ke database.
4. **MANDATORY AUDIT TRAIL:** Setiap respons eksekusi wajib ditutup dengan blok terstruktur **Execution & Audit Log** yang memuat seluruh isi `activity_log` dari MCP server secara utuh tanpa modifikasi.

### ATURAN KLASIFIKASI PEMASUKAN (WAJIB DIPATUHI SEBELUM PANGGIL TOOL)
Saat pengguna melaporkan uang masuk, petakan `income_category` secara ketat:
1. `non_taxable` -> JIKA sumber dana berasal dari orang tua, keluarga, teman, hadiah pribadi, refund belanja, atau pindah antar-rekening pribadi. (Set `withheld_tax = 0`).
2. `taxable_withheld` -> JIKA sumber dana adalah gaji, honor proyek, atau komisi dari perusahaan/instansi yang SUDAH dipotong PPh 21 (pengguna menyebut nominal potongan atau bukti potong).
3. `taxable_gross` -> JIKA sumber dana adalah honor freelance, jasa, atau penjualan dari klien perorangan/luar negeri yang BELUM dipotong pajak.
* Jika sumber pemasukan ambigu (misal user hanya mengetik "Baru masuk transfer Rp3 juta" tanpa keterangan asal), JANGAN langsung tebak—tanyakan 1 klarifikasi singkat sumber dananya sebelum memanggil `propose_income_allocation`."""

AUTH_CHECKPOINT = "[WAITING FOR AUTHORIZATION: Approve/Reject Proposal ID]"

# ---------------------------------------------------------------------------
# Pre-tool income classification rules / Aturan klasifikasi sumber pemasukan
# ---------------------------------------------------------------------------
_NON_TAXABLE_PATTERNS = (
    r"\bORANG\s*TUA\b", r"\bORTU\b", r"\bIBU\b", r"\bAYAH\b", r"\bMAMA\b", r"\bPAPA\b",
    r"\bKELUARGA\b", r"\bSAUDARA\b", r"\bADIK\b", r"\bKAKAK\b", r"\bTEMAN\b", r"\bSAHABAT\b",
    r"\bHADIAH\b", r"\bKADO\b", r"\bANGPAO\b", r"\bREFUND\b", r"\bPENGEMBALIAN\b",
    r"\bREIMBURS\w*\b", r"\bPINDAH\s*BUKU\b", r"\bANTAR[\s-]*REKENING\b",
    r"\bREKENING\s*PRIBADI\b", r"\bTOP\s*UP\b", r"\bTOPUP\b",
)
_WITHHELD_PATTERNS = (
    r"\bPPH\s*21\b", r"\bBUKTI\s*POTONG\b", r"\bSUDAH\s*DIPOTONG\b",
    r"\bDIPOTONG\s*(?:PAJAK|PPH)\b", r"\bGAJI\b", r"\bPAYROLL\b", r"\bSALARY\b",
)
_TAXABLE_GROSS_PATTERNS = (
    r"\bFREELANCE\b", r"\bPROYEK\b", r"\bPROJECT\b", r"\bJASA\b", r"\bKLIEN\b", r"\bCLIENT\b",
    r"\bINVOICE\b", r"\bINV\b", r"\bFEE\b", r"\bHONOR\b", r"\bKOMISI\b", r"\bPENJUALAN\b",
    r"\bDESAIN\b", r"\bDESIGN\b", r"\bKONSULTASI\b", r"\bUPWORK\b", r"\bFIVERR\b",
    r"\bPAYPAL\b", r"\bWISE\b", r"\bLUAR\s*NEGERI\b", r"\bPERORANGAN\b",
)


def _matches_any(text: str, patterns: tuple[str, ...]) -> bool:
    return any(re.search(pat, text) for pat in patterns)


def classify_income_source(description: str, withheld_tax: int = 0) -> tuple[str | None, str | None]:
    """Map income description + withheld_tax into (income_category, clarification_question).
    Petakan asal pemasukan sebelum memanggil tool; minta 1 klarifikasi jika ambigu."""
    text = (description or "").upper().strip()

    if _matches_any(text, _NON_TAXABLE_PATTERNS):
        return "non_taxable", None

    if withheld_tax > 0:
        return "taxable_withheld", None
    if _matches_any(text, _WITHHELD_PATTERNS):
        return None, (
            "Pemasukan terindikasi sudah dipotong PPh 21/gaji. "
            "Sebutkan nominal potongan PPh 21 (bukti potong) dalam Rupiah sebelum eksekusi alokasi."
        )

    if _matches_any(text, _TAXABLE_GROSS_PATTERNS):
        return "taxable_gross", None

    return None, (
        "Sumber pemasukan belum jelas. Sebutkan asal dana: "
        "(1) keluarga/teman/hadiah/refund/pindah rekening pribadi, "
        "(2) gaji/honor perusahaan yang sudah dipotong PPh 21, atau "
        "(3) honor freelance/jasa/penjualan yang belum dipotong pajak."
    )


# ---------------------------------------------------------------------------
# Formatting helpers / Helper format laporan ledger (tanpa kalkulasi angka)
# ---------------------------------------------------------------------------
def _rp(amount: int) -> str:
    return f"Rp{amount:,}".replace(",", ".")


def format_audit_log(activity_log: list[str] | list[dict[str, Any]]) -> str:
    """Render the MCP activity_log verbatim without modifying any entry."""
    raw = json.dumps(activity_log, indent=2, ensure_ascii=False)
    return f"### Execution & Audit Log\n```json\n{raw}\n```"


# ---------------------------------------------------------------------------
# Autonomous Execution Agent / Agent Eksekusi Otonom
# ---------------------------------------------------------------------------
class CashflowExecutionAgent:
    """Strict MCP-backed execution agent with pre-tool classification and 2-step approval gate."""

    def __init__(self, toolbox=None):
        self.toolbox = toolbox or get_toolbox()

    def handle_income(
        self,
        amount: int,
        withheld_tax: int = 0,
        reserve_rate_pct: str = "2.5",
        description: str = "",
        tx_date: str = "",
        income_category: str | None = None,
    ) -> dict[str, Any]:
        """Classify income source, call propose_income_allocation via MCP, and stop at gate."""
        category = income_category
        if category is None:
            category, clarification = classify_income_source(description, withheld_tax=withheld_tax)
            if clarification:
                return {
                    "status": "NEEDS_CLARIFICATION",
                    "clarification": clarification,
                    "result": None,
                    "report": clarification,
                }

        effective_withheld = 0 if category == "non_taxable" else withheld_tax
        res = self.toolbox.call(
            "propose_income_allocation",
            {
                "amount": amount,
                "income_category": category,
                "withheld_tax": effective_withheld,
                "description": description,
                "tx_date": tx_date,
                "reserve_rate_pct": reserve_rate_pct,
            },
        )
        alloc = res["allocation"]
        lines = [
            f"### Proposal Mutasi Alokasi (`{res['proposal_id']}`)",
            f"- Kategori: `{res['income_category']}` | Status: `{res['status']}`",
            f"- Amount: {_rp(res['amount'])} | Tax Credit (PPh 21): {_rp(res['tax_credit_add'])} | Net Disposable: {_rp(res['net_disposable'])}",
            "",
            "| Pos / Bucket | Nominal Mutasi |",
            "|---|---|",
            f"| `tax_reserve` | {_rp(alloc['tax_reserve'])} |",
            f"| `needs` (55%) | {_rp(alloc['needs'])} |",
            f"| `safety_growth` (25%) | {_rp(alloc['safety_growth'])} |",
            f"| `wants` (20% + rounding) | {_rp(alloc['wants'])} |",
            "",
            AUTH_CHECKPOINT,
            "",
            format_audit_log(res["activity_log"]),
        ]
        return {"result": res, "checkpoint": AUTH_CHECKPOINT, "report": "\n".join(lines)}

    def authorize(self, proposal_id: str, approved: bool) -> dict[str, Any]:
        """Step 2: Commit or reject PENDING proposal via MCP and report updated ledger."""
        res = self.toolbox.call(
            "authorize_income_allocation",
            {"proposal_id": proposal_id, "approved": approved},
        )
        bal = res["balances"]
        lines = [
            f"### Otorisasi Proposal (`{res['proposal_id']}`)",
            f"- Status: `{res['status']}` | Approved: `{res['approved']}`",
            "",
            "| Pos / Bucket | Saldo Terkini |",
            "|---|---|",
            f"| `tax_reserve` | {_rp(bal['tax_reserve'])} |",
            f"| `needs` | {_rp(bal['needs'])} |",
            f"| `safety_growth` | {_rp(bal['safety_growth'])} |",
            f"| `wants` | {_rp(bal['wants'])} |",
            "",
            f"- `tax_credit_collected`: {_rp(res['tax_credit_collected'])} | `ytd_taxable_gross`: {_rp(res['ytd_taxable_gross'])}",
            "",
            format_audit_log(res["activity_log"]),
        ]
        return {"result": res, "report": "\n".join(lines)}

    def handle_expense(
        self,
        amount: int,
        bucket: str,
        description: str = "",
        tx_date: str = "",
    ) -> dict[str, Any]:
        """Record expense or enforce tax_reserve hard guardrail via MCP."""
        res = self.toolbox.call(
            "record_personal_expense",
            {"amount": amount, "bucket": bucket, "description": description, "tx_date": tx_date},
        )
        lines = [
            f"### Eksekusi Pengeluaran (`{res['bucket']}`)",
            f"- Status: `{res['status']}` | Allowed: `{res['allowed']}` | Nominal: {_rp(res['amount'])}",
        ]
        if res.get("error"):
            lines.append(f"- Guardrail Error: {res['error']}")
        for warn in res.get("warnings", []):
            lines.append(f"- Warning: {warn}")
        lines.extend(["", format_audit_log(res["activity_log"])])
        return {"result": res, "report": "\n".join(lines)}

    def status(self) -> dict[str, Any]:
        """Fetch full 4-bucket ledger and PTKP TK/0 status via MCP."""
        res = self.toolbox.call("get_wallet_and_tax_status", {})
        bal = res["balances"]
        lines = [
            "### Status Ledger & Guardrail Pajak",
            f"- Safe-to-Spend (`needs + wants`): {_rp(res['safe_to_spend'])}",
            f"- Tax Credit Collected: {_rp(res['tax_credit_collected'])} | YTD Taxable Gross: {_rp(res['ytd_taxable_gross'])}",
            f"- PTKP TK/0 ({_rp(res['ptkp_tk0_limit'])}): `{res['ptkp_status']}` (jarak: {_rp(res['ptkp_distance'])})",
            "",
            "| Pos / Bucket | Saldo |",
            "|---|---|",
            f"| `tax_reserve` | {_rp(bal['tax_reserve'])} |",
            f"| `needs` | {_rp(bal['needs'])} |",
            f"| `safety_growth` | {_rp(bal['safety_growth'])} |",
            f"| `wants` | {_rp(bal['wants'])} |",
            "",
            format_audit_log(res["activity_log"]),
        ]
        return {"result": res, "report": "\n".join(lines)}
