"""End-to-end tests (offline: no Gemini key, local toolbox). Run: pytest -q"""
from pathlib import Path
import pytest
from agent.ingest_script import parse_amount, parse_date, parse_csv_text
from agent.orchestrator import Settings, run_pipeline, recompute
from agent.sandbox import LocalRunner
from agent.toolbox import LocalToolbox
from agent import export, runlog
from agent.llm import GeminiAgent

SAMPLES = Path(__file__).resolve().parent.parent / "sample_data"


@pytest.fixture(autouse=True)
def tmp_runs(tmp_path, monkeypatch):
    monkeypatch.setattr(runlog, "RUNS_DIR", tmp_path / "runs")


def _run(name, **kw):
    s = Settings(norm_rate_override=0.5, **kw)
    return run_pipeline((SAMPLES / name).read_bytes(), name, s, LocalRunner(), LocalToolbox(), llm=None)


@pytest.mark.parametrize("raw,exp", [("Rp 15.000.000", 15_000_000), ("15,000,000.00", 15_000_000),
                                     ("1500000", 1_500_000), ("-250.000", -250_000), ("12.50", 12)])
def test_parse_amount(raw, exp):
    assert parse_amount(raw) == exp


def test_parse_date_and_bad_rows():
    assert parse_date("31/12/2025") == "2025-12-31"
    out = parse_csv_text("date,description,amount,type\n2025-01-01,OK,100,CR\nnope,BAD,abc,CR\n")
    assert len(out["rows"]) == 1 and len(out["rejected"]) == 1


def test_clean_dataset_totals():
    r = _run("freelancer_clean.csv")
    assert r["summary"]["gross"] == 280_000_000
    assert r["summary"]["expenses"] == 15_500_000
    assert r["summary"]["months"] == 12
    # gross 280M x 0.5 = 140M neto -> PKP 86M -> 3M + 15% x 26M = 6.9M
    assert r["tax"]["nppn"]["tax_payable"] == 6_900_000
    # bookkeeping: neto 264.5M -> PKP 210.5M -> 3M + 15% x 150.5M = 25.575M
    assert r["tax"]["bookkeeping"]["tax_payable"] == 25_575_000
    assert r["tax"]["recommendation"]["mode"] == "NPPN"
    assert not any(x["label"] in ("NEEDS_REVIEW", "NEEDS_AI") for x in r["rows"])


def test_edge_cases_dataset():
    r = _run("freelancer_edge_cases.csv")
    by = {x["description"]: x for x in r["rows"]}
    assert r["summary"]["gross"] == 45_000_000                      # 4 invoices, Rp-formatted amounts parsed
    assert by["REIMBURSE TIKET PESAWAT JKT-SUB KLIEN"]["label"] == "NON_TAXABLE"
    assert by["USD 500 - Upwork Payout"]["label"] == "FOREIGN_CURRENCY_REVIEW"
    assert by["TRF BUDI SANTOSO"]["label"] == "NEEDS_REVIEW"        # offline: goes to human
    assert r["tax"]["nppn"]["tax_payable"] == 0                     # below PTKP -> zero tax
    assert any("EXCLUDED" in w for w in r["warnings"])


def test_mixed_account_flags_sales_and_salary():
    r = _run("sme_mixed_account.csv")
    labels = {x["description"]: x["label"] for x in r["rows"]}
    assert labels["GAJI BULANAN PT XYZ"] == "NON_TAXABLE"
    assert labels["SHOPEE PAYOUT ORDER 8841"] == "ONLINE_SALES_REVIEW"
    assert r["summary"]["gross"] == 6_500_000                       # only the design project


def test_human_review_recompute_and_log():
    r = _run("freelancer_edge_cases.csv")
    edited = [{"row": x["row"], "label": x["label"], "amount": x["amount"]} for x in r["rows"]]
    for e in edited:
        if e["label"] == "NEEDS_REVIEW" and e["amount"] == 1_500_000:
            e["label"] = "TAXABLE_INCOME"
    r2 = recompute(r, edited, Settings(norm_rate_override=0.5), LocalToolbox())
    assert r2["summary"]["gross"] == 46_500_000
    assert r2["run_id"] == r["run_id"] and any(s["name"] == "human_review" for s in r2["log"])
    assert runlog.load_run(r["run_id"])["steps"]
    assert runlog.list_runs()


def test_exports_open():
    r = _run("freelancer_clean.csv")
    assert export.transactions_csv(r).startswith(b"\xef\xbb\xbfrow")
    assert b"Disclaimer" in export.summary_csv(r)
    from openpyxl import load_workbook
    import io
    wb = load_workbook(io.BytesIO(export.to_xlsx(r)))
    assert wb.sheetnames == ["Summary", "Transactions", "Audit trail"]


def test_llm_output_validation_rejects_garbage():
    v = GeminiAgent.validate_classification
    assert v('[{"id":1,"label":"TAXABLE_INCOME","confidence":0.9,"reason":"x"}]', {1})[0]["label"] == "TAXABLE_INCOME"
    assert v('[{"id":1,"label":"HACKED","confidence":0.9}]', {1}) == []
    assert v('[{"id":9,"label":"NON_TAXABLE","confidence":0.9}]', {1}) == []
    assert v('[{"id":1,"label":"NON_TAXABLE","confidence":7}]', {1}) == []
    assert v("not json", {1}) == []


# ---- Sandcovery adapter (fake client; real SDK shape: create/write_file/exec/destroy) ----
from types import SimpleNamespace
from agent.sandbox import SandcoveryRunner, FallbackRunner


class FakeSandcovery:
    """Mimics sandcovery.Sandcovery: context manager + sandboxes.{create,write_file,exec,destroy}."""
    def __init__(self, fail_exec=False):
        self.calls, self.files, self.fail_exec = [], {}, fail_exec
        self.sandboxes = self

    def __enter__(self): return self
    def __exit__(self, *a): return False
    def create(self, **kw): self.calls.append("create"); return SimpleNamespace(id="sbx_test")
    def write_file(self, sid, path, content): self.calls.append("write"); self.files[path] = content
    def destroy(self, sid): self.calls.append("destroy")

    def exec(self, sid, command):
        self.calls.append("exec")
        if self.fail_exec:
            return SimpleNamespace(exit_code=1, stdout="", stderr="boom", duration_ms=1)
        import json
        csv_text = self.files["/tmp/work/input.csv"].decode()
        return SimpleNamespace(exit_code=0, stdout=json.dumps(parse_csv_text(csv_text)), stderr="", duration_ms=5)


def test_sandcovery_runner_happy_path():
    fake = FakeSandcovery()
    out = SandcoveryRunner(client_factory=lambda: fake).parse_csv(b"date,description,amount,type\n2025-01-01,INVOICE 1,100,CR\n")
    assert len(out["rows"]) == 1 and fake.calls == ["create", "write", "write", "exec", "destroy"]


def test_sandcovery_destroys_sandbox_on_failure_and_falls_back():
    fake = FakeSandcovery(fail_exec=True)
    runner = FallbackRunner(SandcoveryRunner(client_factory=lambda: fake), LocalRunner())
    out = runner.parse_csv(b"date,description,amount,type\n2025-01-01,INVOICE 1,100,CR\n")
    assert fake.calls[-1] == "destroy"                      # cleaned up even though exec failed
    assert len(out["rows"]) == 1 and runner.last_via == "local-subprocess" and "boom" in runner.last_error


def test_pipeline_reports_sandbox_fallback_in_activity_log():
    r = FallbackRunner(SandcoveryRunner(client_factory=lambda: FakeSandcovery(fail_exec=True)), LocalRunner())
    res = run_pipeline((SAMPLES / "freelancer_clean.csv").read_bytes(), "c.csv", Settings(norm_rate_override=0.5), r, LocalToolbox())
    ingest = res["log"][0]
    assert ingest["via"] == "local-subprocess" and "boom" in ingest["output"]["fallback_reason"]
    assert res["summary"]["gross"] == 280_000_000
