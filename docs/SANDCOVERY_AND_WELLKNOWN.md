# Sandcovery and Wellknown: where the docs are and what to do

## Sandcovery (cloud sandbox) - OPTIONAL in this hackathon
- Docs: https://www.sandcovery.com/docs/quickstart , SDK page https://www.sandcovery.com/docs/sdks ,
  machine-readable index https://www.sandcovery.com/llms.txt
- Python SDK: `pip install sandcovery` (Python 3.11+). Used like this:
  `with Sandcovery() as sc: sb = sc.sandboxes.create(slug="sandcovery/2x4", ttl_seconds=600)`,
  then `sc.sandboxes.write_file(...)`, `sc.sandboxes.exec(sb.id, cmd)` (returns exit_code, stdout, stderr, duration_ms),
  `sc.sandboxes.destroy(sb.id)`.
- Already implemented in this repo: `agent/sandbox.py -> SandcoveryRunner` (+ automatic fallback to local).

Steps:
1. Dashboard -> **Create Key** (key starts with `ak_`, shown only once). Copy it immediately.
2. `export SANDCOVERY_API_KEY=ak_...` (or add it to Streamlit Secrets) and `export SANDBOX=sandcovery`.
3. `python scripts/check_sandcovery.py` -> must print `OK: 30 rows parsed in sandbox sbx_...`.
4. Run the app: the Activity log step `ingest` now shows `via: sandcovery` and the sandbox id.
Not verified by me: that the default image has `python3`. The command tries `python3`, then `python`.
If the smoke test fails, the app silently falls back to local and tells you why in the log.

## Wellknown (index of live AI agents / MCP servers)
- Docs: https://wellknown.network/docs/mcp , site https://wellknown.network
- It is a crawl-first index: it observes status, latency and reliability of agents/MCP servers.
  Its own MCP endpoint is `https://wellknown.network/mcp` (tools: search_agents, resolve_agent, index_stats).
- Your dashboard has: API keys, Your agents, Submissions, Watchlist, plus Claimed agents / Pending claims.
  So the likely flow is: deploy the MCP server publicly -> submit its URL under Submissions -> claim it -> it appears
  under Your agents with observed status.
- NOT verified: the exact submit/claim steps and whether a "Verified" badge exists. That phrase came from the
  original brief, not from Wellknown's documentation. Read the Docs tab and the Submissions page, and describe
  what you see in the pitch only as "listed and monitored on Wellknown".
- Good demo idea: after deploying, run `search_agents` against wellknown.network/mcp for "indonesian tax" and
  show that your server is discoverable.
