# FinTax

**AI-powered personal finance & tax assistant for Indonesian freelancers.**
Turns a raw bank-statement CSV into categorized cash-flow records and an explainable, export-ready income-tax preparation file. / Mengubah CSV mutasi rekening menjadi catatan arus kas dan rekap persiapan pajak yang bisa dijelaskan.

Built for Agent Stack 48 (lablab.build) - Track: Specialized AI Agents

[Live demo](https://fintax-agent.streamlit.app/) | Demo video: `[TODO]` | Presentation: `[TODO]` | MCP endpoint: `[TODO: fill after deployment]`

> **Estimate only, not tax advice. / Hanya estimasi, bukan nasihat pajak.**

## The problem
Indonesian freelancers receive irregular income mixed with personal spending, reimbursements, e-wallet top-ups, and own-account transfers inside raw bank-statement CSVs. Preparing an annual tax estimate also requires deciding between **NPPN** (percentage-based presumed net income) and **bookkeeping** (gross income minus deductible business expenses) under Article 17 progressive tax brackets—and doing that manually from uncategorized mutasi rekening is slow and error-prone.

## The solution
FinTax pairs LLM transaction interpretation with deterministic Python tax rules exposed over MCP: a sandboxed parser validates the CSV, deterministic rules and Gemini classify each row with a confidence score and reason, humans review ambiguous items, and MCP tools compute NPPN vs. bookkeeping estimates alongside a cash-flow wallet guardrail and exportable audit files.

## Try it in 30 seconds
1. Open the live demo at https://fintax-agent.streamlit.app/ (or run `streamlit run app/streamlit_app.py` locally).
2. On the **Run** tab, click **Try with sample data** to load `sample_data/freelancer_clean.csv` (or upload your own CSV, or click **Try edge cases sample** for FX and mixed rows).
3. Inspect the parsed row preview and validation summary, pick your PTKP status and profession, and click **Categorize and calculate**.
4. Review summary cards, the category breakdown chart, and flagged rows; jump to **Review** to override any label or IDR amount, inspect **Result** for NPPN vs. bookkeeping brackets, or download CSV / 3-sheet Excel reports.

## Screenshots
- **Run tab:** `![TODO: screenshot of Run tab with CSV upload, preview, and summary cards](docs/images/run.png)`
- **Review tab:** `![TODO: screenshot of Review tab with editable transactions table](docs/images/review.png)`
- **Result tab:** `![TODO: screenshot of Result tab comparing NPPN vs bookkeeping](docs/images/result.png)`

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

## Key features
- **Hero CSV upload + 1-click samples:** Drag-and-drop CSV intake with pre-run validation (`date`, `description`, `amount`, optional `type`) and built-in sample datasets.
- **NPPN vs. bookkeeping comparison:** Side-by-side Indonesian tax estimate with Pasal 17 progressive layers, PTKP deduction, tax credits, and a lower-tax recommendation.
- **Row-level explainability:** Every row carries `label`, `reason`, `confidence`, and `source` (`rule`, `ai`, or `human`).
- **Human-in-the-loop review:** Low-confidence, foreign-currency, and marketplace-sales rows are excluded from taxable totals until edited and recomputed.
- **Safe norma handling:** Missing norma rates raise an explicit error instead of guessing; unverified rates emit a warning.
- **Cash-flow wallet guardrail (`Cashflow wallet` tab):** SQLite ledger with 2-step approval gate (`PENDING` -> `EXECUTED` / `REJECTED`), locked `tax_reserve`, `needs` 55% / `safety_growth` 25% / `wants` 20% split, and simplified `ID` / `US` / `SG` estimator.
- **Audit trail & exports:** Every pipeline run saves step inputs/outputs to `runs/<run_id>.json` and exports CSV + 3-sheet XLSX (`Summary`, `Transactions`, `Audit trail`).

## Architecture & integrations
| Component | Role | Status |
|---|---|---|
| Gemini (`google-genai`) | Classifies ambiguous rows as structured JSON and proposes `compare_tax_modes` args (`agent/llm.py`) | Implemented; validated offline with schema tests; falls back to rules-only + human review when `GEMINI_API_KEY` is unset |
| MCP server (`mcp_server/server.py`) | Registers the 12 deterministic tools via FastMCP over `stdio` or `streamable-http` (`/mcp`) | Implemented; agent `Toolbox` defaults to `mcp` (`stdio`) and falls back to direct local Python calls on failure |
| FastAPI REST layer (`app_cloud.py`) | Exposes `GET /health`, `POST /api/tools/{tool_name}`, and mounts FastMCP at `/mcp` (optional `X-API-Key`) | Implemented; containerized via `Dockerfile` (`uvicorn app_cloud:app`) |
| Sandcovery (`agent/sandbox.py`) | Optional cloud sandbox running `agent/ingest_script.py` when `SANDBOX=sandcovery` | Implemented with automatic fallback to `LocalRunner`; tested with fake client (`scripts/check_sandcovery.py` for live smoke test) |
| Wellknown | Agent/MCP index registration (`.well-known-verify` and `.wellknown-verify` in repo root) | MCP endpoint submitted/registered to the Wellknown index; status depends on the deployed endpoint |
| Streamlit UI (`app/streamlit_app.py`) | 5-tab interface (`Run`, `Review`, `Result`, `Activity log`, `Cashflow wallet`) | Implemented; runs directly against `agent/` and `mcp_server/` |

## MCP tools
All 12 tools in `mcp_server/tools.py` (`TOOLS`) are registered on the FastMCP server and exposed over REST:

`list_professions`, `get_ptkp`, `classify_transaction`, `classify_transactions`, `calculate_tax_nppn`, `calculate_tax_bookkeeping`, `compare_tax_modes`, `calculate_global_freelance_tax`, `propose_income_allocation`, `authorize_income_allocation`, `record_personal_expense`, `get_wallet_and_tax_status`.

## Quickstart & deployment

### Local (Streamlit UI)
```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
pytest -q
cp .env.example .env                    # optional: add GEMINI_API_KEY
streamlit run app/streamlit_app.py
```
No Gemini key? It still runs: deterministic rules classify what they can and ambiguous rows go to human review.

### Deployment (Streamlit Cloud, Docker, MCP over HTTP)
- **Streamlit Community Cloud:** Entrypoint `app/streamlit_app.py` with `requirements.txt` and `.streamlit/config.toml`; configure keys in Streamlit Secrets (`GEMINI_API_KEY`, etc.).
- **MCP server standalone:**
```bash
python -m mcp_server.server                                           # MCP over stdio
MCP_TRANSPORT=streamable-http PORT=8000 python -m mcp_server.server   # MCP over HTTP (/mcp)
```
- **FastAPI + MCP cloud server & Docker:**
```bash
uvicorn app_cloud:app --host 0.0.0.0 --port 8000
docker build -t fintax . && docker run -p 8000:8000 fintax
```

### Configuration (`.env`)
| Variable | Purpose |
|---|---|
| `GEMINI_API_KEY`, `GEMINI_MODEL` | Gemini access (default `gemini-2.5-flash`) |
| `TOOLBOX` | `mcp` (stdio, default) · `local` · `http` (set `MCP_URL`) |
| `SANDBOX` | `local` (default) · `sandcovery` (`SANDCOVERY_SLUG`, default `sandcovery/2x4`; falls back to local) |
| `SANDCOVERY_API_KEY` | Sandcovery key (starts with `ak_`) |
| `APP_API_KEY` | Optional `X-API-Key` for `app_cloud.py` REST endpoints; open if unset |
| `HOST`, `PORT`, `MCP_TRANSPORT` | Server bind address (`0.0.0.0:8000`) and FastMCP transport (`stdio` or `streamable-http`) |
| `WALLET_DB_PATH`, `RUNS_DIR` | SQLite wallet DB (`runs/wallet_state.db`) and run-log directory (`runs/`) |
| `WELLKNOWN_API_KEY` | Optional Wellknown registry API key |

## Repo map
```text
.
├── app/
│   └── streamlit_app.py              # 5-tab Streamlit UI
├── .streamlit/config.toml            # Dark theme & upload limits
├── app_cloud.py                      # FastAPI REST + mounted FastMCP (/mcp)
├── mcp_server/
│   ├── tax_rules.py                  # NPPN, bookkeeping, Pasal 17, ID/US/SG rules
│   ├── classify_rules.py             # Deterministic keyword classifier
│   ├── wallet_engine.py              # SQLite ledger + approval gate + guardrail
│   ├── tools.py                      # Single-source-of-truth TOOLS registry (12 tools)
│   ├── server.py                     # FastMCP server (stdio / streamable-http)
│   └── norma_data.json               # Secondary-source NPPN rates (verified: false)
├── agent/
│   ├── orchestrator.py               # Pipeline: ingest -> rules -> AI -> tax -> export
│   ├── cashflow_agent.py             # Pre-tool inflow classification & approval workflow
│   ├── ingest_script.py              # Stdlib-only CSV parser executed in sandbox
│   ├── sandbox.py                    # LocalRunner / SandcoveryRunner + fallback
│   ├── toolbox.py                    # MCPToolbox / LocalToolbox + fallback
│   ├── llm.py                        # Gemini wrapper & JSON schema validator
│   ├── export.py                     # CSV + 3-sheet XLSX builder
│   └── runlog.py                     # JSON run history & step timing logs
├── frontend/                         # Leftover Vite/React/TypeScript SPA (separate from Streamlit)
├── sample_data/                      # freelancer_clean.csv, freelancer_edge_cases.csv, sme_mixed_account.csv
├── scripts/check_sandcovery.py       # Live Sandcovery smoke test
├── tests/                            # test_tax_rules.py, test_wallet_engine.py, test_pipeline.py
├── docs/                             # SCOPE_AND_ALGORITHM.md, SANDCOVERY_AND_WELLKNOWN.md, images/
├── Dockerfile                        # Container image for app_cloud.py
├── .github/workflows/ci.yml          # Runs pytest -q on push & PR
└── requirements*.txt                 # App, server-only, and dev dependencies
```

## Tests
Run `pytest -q` (currently **52 passed** across `tests/test_tax_rules.py`, `tests/test_wallet_engine.py`, and `tests/test_pipeline.py`).

## Known limitations (honest list)
- **Norma values come from a secondary source** (Gadjian blog, 2021) and are marked `verified: false`; confirm against PER-17/PJ/2015 Lampiran I. Currently only 3 professions (`it_consultant`, `designer`, `photographer`) have norma percentages filled, while `writer` and `content_creator` have `norma_pct: null` (no norma yet).
- PTKP for statuses other than TK/0 should be confirmed against the official regulation. Tax rules version is `2026.0-draft`.
- Foreign-currency rows need a manual IDR amount (official tax exchange rate).
- The US/SG freelance tax functions are simplified estimates.
- The Sandcovery runner is tested with a fake client; run `python scripts/check_sandcovery.py` with a real key to confirm. Wellknown submission is manual.
- The Gemini path is validated offline (schema/validation tests) and needs a real API key to be exercised end to end.
- Run history and the wallet DB live on local disk (ephemeral on Streamlit Community Cloud and containers).

## Roadmap, Team & License
- **Roadmap:**
  - Verify KLU codes and NPPN rates directly against official PER-17/PJ/2015 Lampiran I.
  - Add invoice/receipt upload (PDF/image field extraction into the existing pipeline).
  - Add Coretax-aligned export mapping alongside the current CSV/XLSX workbooks.
  - Optional persistent external database/object storage for run logs and wallet state.
- **Team:** `[TODO]`
- **License:** [MIT](LICENSE)
