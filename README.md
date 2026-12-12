# FinTax

**AI-powered personal finance & tax assistant for Indonesian freelancers.**
Turns a raw bank-statement CSV into categorized cash-flow records and an explainable, export-ready income-tax preparation file. / Mengubah CSV mutasi rekening menjadi catatan arus kas dan rekap persiapan pajak yang bisa dijelaskan.

> Estimate only, not tax advice. / Hanya estimasi, bukan nasihat pajak.

## Why it is an agent, not a chatbot
FinTax is a purpose-built **workflow agent**. Gemini interprets messy transaction descriptions and proposes labels; humans verify; **every number comes from deterministic Python executed through MCP tools**.

```mermaid
flowchart LR
  U[Upload CSV + settings] --> S[Sandbox: parse CSV]
  S --> R[Rules via MCP tool]
  R --> G{Confidence >= 0.7?}
  G -- no --> A[Gemini 2.5 Flash<br/>structured JSON]
  A --> H[Human review]
  G -- yes --> T
  H --> T[MCP: compare_tax_modes<br/>NPPN vs bookkeeping]
  T --> X[Export CSV / XLSX + audit trail]
  L[(Run log)] -.-> S & R & A & T & X
```

**Design rule:** the LLM only emits labels (validated against an enum, with confidence). Sums, PTKP, Article 17 layers and credits come from MCP tools. If Gemini proposes tool arguments that differ from the code-computed ones, a guardrail overrides them and logs a warning.

## Two engines on one codebase

### 1. Tax-preparation pipeline (CSV → tax estimate)
1. **Ingest**: parse CSV in a sandbox (local subprocess or Sandcovery); bad rows are rejected with a reason.
2. **Rule pass**: keyword classifier via MCP; confidence ≥ 0.7 is accepted (`source=rule`).
3. **AI pass**: remaining rows (excluding `FOREIGN_CURRENCY_REVIEW`) go to Gemini as structured JSON `{label, confidence, reason}`; confidence < 0.7 or no valid AI key becomes `NEEDS_REVIEW`.
4. **Human review**: the user edits labels (`source=human`) and the tax is recomputed.
5. **Aggregate + tax**: `gross = Σ TAXABLE_INCOME`, `expenses = Σ DEDUCTIBLE_EXPENSE`; foreign-currency rows are excluded until an official rate is supplied. `compare_tax_modes` then runs:
   - **NPPN**: `net = gross × norma`
   - **Bookkeeping**: `net = gross − expenses`
   - `PKP = max(net − PTKP, 0)` floored to thousands → Article 17 progressive tariff (5/15/25/30/35%) → minus tax credit.
6. **Export + log**: CSV/XLSX with rules version, timestamp and an audit sheet; every step saved to `runs/<id>.json`.

Row labels: `TAXABLE_INCOME`, `DEDUCTIBLE_EXPENSE`, `NON_TAXABLE`, `PERSONAL_EXPENSE`, `FOREIGN_CURRENCY_REVIEW`, `ONLINE_SALES_REVIEW`, `NEEDS_REVIEW`.

### 2. Cash-flow wallet with tax guardrail (SQLite ledger)
`CashflowExecutionAgent` (`agent/cashflow_agent.py`) classifies each inflow via regex rules (`classify_income_source`), then proposes an allocation that must be approved before it is committed. The Streamlit `Cashflow wallet` tab exposes the underlying wallet tools directly across `ID`, `US`, and `SG` jurisdictions.

| Income category | Rule |
|---|---|
| `non_taxable` | no reserve; full amount goes to personal buckets |
| `taxable_withheld` | client withholding is recorded as tax credit; no reserve |
| `taxable_gross` | tax reserve is set aside first (default `2.5%` ID, `25.0%` US, `5.0%` SG) |

The remaining net amount is split into **needs 55% / safety_growth 25% / wants 20%** (rounding remainder goes to wants), next to the `tax_reserve` bucket.

- **Policy Approval Gate:** `propose_income_allocation` (PENDING) → `[WAITING FOR AUTHORIZATION]` → `authorize_income_allocation` (EXECUTED / REJECTED).
- **Locked reserve:** `record_personal_expense` hard-blocks spending from `tax_reserve` and logs an `EXPENSE_BLOCKED` event.
- All amounts are integer Rupiah / `Decimal` (no float); each call returns an `activity_log` shown as a verbatim audit trail.
- Ambiguous inflows (e.g. "transfer Rp3 juta" with no source) trigger one clarifying question instead of a guess.

## MCP tools
`list_professions`, `get_ptkp`, `classify_transaction(s)`, `calculate_tax_nppn`, `calculate_tax_bookkeeping`, `compare_tax_modes`, `calculate_global_freelance_tax` (ID / US / SG), `propose_income_allocation`, `authorize_income_allocation`, `record_personal_expense`, `get_wallet_and_tax_status`.

Tool functions live in `mcp_server/tools.py` (single source of truth); the same functions are registered as MCP tools and exposed over REST.FinTax — Autonomous Tax & Cashflow Guardrail is now verified on Wellknown — an index that checks whether agents and MCP servers actually respond, rather than trusting a README. Live status and 30-day reliability: https://wellknown.network/agents/fintax-autonomous-tax-cashflow-guardrail


## Features
- Hero CSV bank-statement upload with pre-run preview/validation and one-click sample datasets (`freelancer_clean.csv`, `freelancer_edge_cases.csv`)
- Two Indonesian tax modes (NPPN and bookkeeping) with a side-by-side recommendation and Pasal 17 bracket breakdown
- Row-level explainability: label, reason, confidence, source (`rule` / `ai` / `human`) + category breakdown chart
- Human-in-the-loop review that recomputes the tax (`source=human`)
- Safe handling of reimbursements, foreign currency, salary, marketplace sales, interest and own-account transfers
- Never guesses a norma: a missing norma raises an explicit error; an unverified norma shows a warning
- Toolbox fallback: MCP first, direct local call if MCP fails (the reason is logged)
- Run history, tool-call inspector and exportable CSV / 3-sheet Excel with the tax-rules version
- Cash-flow wallet guardrail (`needs` 55% / `safety_growth` 25% / `wants` 20% / locked `tax_reserve`) with two-step approval gate and simplified `ID` / `US` / `SG` freelance tax estimator

## Quickstart
```bash
python -m venv .venv && source .venv/bin/activate      # Windows: WSL2 / Linux
pip install -r requirements-dev.txt
pytest -q                                              # 52 tests: tax engine, wallet engine, pipeline
cp .env.example .env                                   # optional: add GEMINI_API_KEY
streamlit run app/streamlit_app.py
```
No Gemini key? It still runs: rules classify what they can and the rest goes to human review.

**Streamlit tabs:** Run · Review · Result · Activity log · Cashflow wallet.

> An optional standalone Vite + React/TypeScript frontend lives in `frontend/` and connects to `app_cloud.py` over HTTP (`/health`, `/api/tools/{tool_name}`). It is not required to run the Streamlit app.

## Configuration (`.env`)
| Variable | Purpose |
|---|---|
| `GEMINI_API_KEY`, `GEMINI_MODEL` | Gemini access (default `gemini-2.5-flash`) |
| `TOOLBOX` | `mcp` (stdio, default) · `local` · `http` (deployed MCP; set `MCP_URL`) |
| `SANDBOX` | `local` (default) · `sandcovery` (`SANDCOVERY_SLUG`, default `sandcovery/2x4`; falls back to local on failure) |
| `SANDCOVERY_API_KEY` | Sandcovery key (starts with `ak_`) |
| `APP_API_KEY` | optional `X-API-Key` for the REST API; open demo access if unset |
| `HOST`, `PORT`, `MCP_TRANSPORT` | bind host/port (`0.0.0.0:8000`) and FastMCP transport (`stdio` or `streamable-http`) |
| `WALLET_DB_PATH`, `RUNS_DIR` | SQLite wallet DB (`runs/wallet_state.db`) and run-log directory (`runs/`) |
| `WELLKNOWN_API_KEY` | optional Wellknown registry API key |

## Running the MCP server and cloud API
```bash
python -m mcp_server.server                                      # MCP over stdio
MCP_TRANSPORT=streamable-http PORT=8000 python -m mcp_server.server   # MCP over HTTP (/mcp)
uvicorn app_cloud:app --host 0.0.0.0 --port 8000                 # FastAPI + MCP mounted at /mcp
docker build -t fintax . && docker run -p 8000:8000 fintax       # same, containerized
```
`app_cloud.py` exposes `GET /health` (lists tools) and `POST /api/tools/{tool_name}` with body `{"args": {...}}` for frontend clients, alongside the MCP endpoint at `/mcp`.

## Integrations
- **Gemini** (`google-genai`): row classification and tool-call proposal, with offline-validated JSON schema.
- **Sandcovery**: cloud sandbox for CSV parsing via the `SandboxRunner` adapter (`LocalRunner` / `SandcoveryRunner`). Smoke test: `python scripts/check_sandcovery.py`.
- **Wellknown**: the deployed MCP server is submitted to the Wellknown agent index. Ownership verification files `.well-known-verify` and `.wellknown-verify` are in the repo root. Details in `docs/SANDCOVERY_AND_WELLKNOWN.md`.

## Repo map
```
app/            streamlit_app.py
.streamlit/     config.toml
app_cloud.py    FastAPI REST + mounted MCP endpoint
mcp_server/     tax_rules.py | classify_rules.py | wallet_engine.py | tools.py | server.py | norma_data.json
agent/          orchestrator.py | cashflow_agent.py | llm.py | toolbox.py | sandbox.py | runlog.py | export.py | ingest_script.py
frontend/       Vite + React/TypeScript dashboard (index.html, package.json, src/, public/)
sample_data/    freelancer_clean.csv | freelancer_edge_cases.csv | sme_mixed_account.csv
scripts/        check_sandcovery.py
tests/          test_tax_rules.py | test_wallet_engine.py | test_pipeline.py
docs/           SCOPE_AND_ALGORITHM.md | SANDCOVERY_AND_WELLKNOWN.md
Dockerfile      .github/workflows/ci.yml (pytest on push / PR)
```

## Scope
**In:** CSV upload & validation; PTKP status and profession; per-row classification with confidence and reasons; human review; NPPN vs bookkeeping; tax credit input; wallet with tax reserve and approval gate; simplified `ID` / `US` / `SG` freelance estimator; run log; CSV/Excel export.
**Out:** official Coretax filing, VAT, UMKM final income tax, K/I (combined spouse income), real bank integration, automatic FX rates, multi-year optimization.

## Known limitations (honest list)
- **Norma values come from a secondary source** (Gadjian blog, 2021) and are marked `verified: false`; confirm KLU codes and rates against PER-17/PJ/2015 Lampiran I. Currently only 3 professions have filled norma values (`it_consultant`, `designer`, `photographer`), while `writer` and `content_creator` have `norma_pct: null` and cannot use NPPN without a manual demo override.
- PTKP for statuses other than TK/0 should be confirmed against the official regulation. Tax rules version is `2026.0-draft`.
- Foreign-currency rows need a manual IDR amount (official tax rate).
- The US/SG freelance tax functions are simplified estimates.
- The Sandcovery runner is tested with a fake client; run `scripts/check_sandcovery.py` with a real key to confirm. Wellknown submission is manual.
- The Gemini path is validated offline (schema/validation tests) and needs a real API key to be exercised end to end.
- Run history and the wallet DB live on local disk (ephemeral on Streamlit Community Cloud and containers).
- The Vite/TypeScript SPA in `frontend/` is separate from the Streamlit UI (`app/streamlit_app.py`), is not built or served by `Dockerfile` or CI, and targets the `app_cloud.py` REST endpoints.

See `docs/SCOPE_AND_ALGORITHM.md` for the algorithm and references.
