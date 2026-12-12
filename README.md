# FinTax-agent

A purpose-built **workflow agent** (not a chatbot) that turns a raw bank-statement CSV into an explainable, export-ready
income-tax preparation file for Indonesian freelancers. / Agent alur kerja yang mengubah CSV mutasi rekening menjadi
rekap persiapan SPT yang bisa dijelaskan.

> Estimate only, not tax advice. / Hanya estimasi, bukan nasihat pajak.

## Why it is an agent
CSV -> sandbox parse -> rule + Gemini classification (confidence + reason per row) -> human review ->
**deterministic tax tools over MCP** -> CSV/Excel export, with a full activity log of every step and tool call.

```mermaid
flowchart LR
  U[Upload CSV + settings] --> S[Sandbox: parse CSV]
  S --> R[Rules via MCP tool]
  R --> G{Confident?}
  G -- no --> A[Gemini 2.5 Flash<br/>structured JSON]
  A --> H[Human review]
  G -- yes --> T
  H --> T[MCP: compare_tax_modes<br/>NPPN vs bookkeeping]
  T --> X[Export CSV / XLSX + audit trail]
  L[(Run log)] -.-> S & R & A & T & X
```

**Design rule:** the LLM only emits labels (validated against an enum, with confidence). Every number (sums, PTKP,
Pasal 17 layers, credits) comes from deterministic Python executed through MCP tools. If Gemini proposes tool
arguments that differ from the code-computed ones, a guardrail overrides them and logs it.

## Features
- Two modes (NPPN and bookkeeping) with a side-by-side recommendation
- Row-level explainability: label, reason, confidence, source (`rule` / `ai` / `human`)
- Human-in-the-loop review that recomputes the tax
- Safe handling of: reimbursements, foreign currency, salary, marketplace sales, interest, own-account transfers
- Never guesses a norma: unavailable norma raises an explicit error; unverified norma shows a warning
- Run history + exportable Excel with an audit sheet and the tax-rules version

## Quickstart
```bash
python -m venv .venv && source .venv/bin/activate      # Windows WSL2 / Linux
pip install -r requirements-dev.txt
pytest -q                                              # tax engine + pipeline tests
cp .env.example .env                                   # optional: add GEMINI_API_KEY
streamlit run app/streamlit_app.py
```
No Gemini key? It still runs: rules classify what they can, the rest goes to human review.
Run the MCP server alone: `python -m mcp_server.server` (stdio) or `MCP_TRANSPORT=streamable-http PORT=8000 python -m mcp_server.server`.

## Repo map
```
mcp_server/   tax_rules.py (engine) | classify_rules.py | tools.py | server.py (FastMCP) | norma_data.json
agent/        orchestrator.py | llm.py (Gemini) | toolbox.py (MCP client) | sandbox.py | runlog.py | export.py | ingest_script.py
app/          streamlit_app.py
sample_data/  3 synthetic CSVs (clean, edge cases, mixed account)
tests/        hand-calculated tax cases + end-to-end pipeline tests
docs/         SCOPE_AND_ALGORITHM.md | SANDCOVERY_AND_WELLKNOWN.md
```

## Known limitations (honest list)
- **Norma values are from a secondary source** and marked `verified: false`; confirm against PER-17/PJ/2015 Lampiran I.
  Two professions have no norma yet.
- PTKP for statuses other than TK/0 should be confirmed against the official regulation. K/I is out of scope.
- Foreign-currency rows need a manual IDR amount (official tax rate); not auto-converted.
- The Sandcovery runner is written against the official SDK and tested with a fake client; it has not run against a real key yet (`scripts/check_sandcovery.py`). Wellknown submission is manual (see `docs/SANDCOVERY_AND_WELLKNOWN.md`).
- The Gemini code path is written against the `google-genai` SDK and validated offline (schema/validation tests),
  but needs a real API key to be exercised end to end.
- Run history lives on local disk (ephemeral on Streamlit Community Cloud).

See `DEPLOY.md` for deployment and `docs/SCOPE_AND_ALGORITHM.md` for scope, algorithm and references.
