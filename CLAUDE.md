# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

A local demo of a zero-trust, policy-gated microservice mesh. Every inter-service call (including an LLM agent's MCP tool calls) goes through one proxy, `service-p`, which evaluates a fail-closed policy *before* dispatching and writes a hash-chained audit receipt for every decision. Each component is a single `main.py` / `server.py` file; there is no shared package, no requirements file, no test suite, and no linter config.

## Running

Dependencies live in a local, gitignored `.venv` (Python 3.15; fastapi, uvicorn, httpx, mcp, langgraph, langchain-mcp-adapters, langchain-ollama). Activate with `source .venv/bin/activate`.

Each component is started on its own, from inside its directory (the FastAPI services use `uvicorn.run("main:app", ..., reload=True)`, so the CWD must contain `main.py`):

```bash
cd service-p && python main.py          # proxy / policy gate   :8000  (start first)
cd service-a && python main.py          # initiator             :8001
cd service-b && python main.py          # worker                :8002
cd service-c && python main.py          # enrichment            :8003
cd order-service && python main.py      # order REST API        :8055  (in-memory, seeded with orders 4091-4093)
cd mcp_server && python server.py       # FastMCP tool server   :8050  (path /mcp)
cd agent && python main.py              # interactive REPL agent (needs Ollama on :11434)
```

All services bind to `127.0.0.1` only. Configuration (ports, URLs, Ollama model `gemma4:26b-mlx`) is hard-coded at the top of each file. The one exception is the agent's Bearer credential: it comes from the `AARMOS_AGENT_CREDENTIAL` environment variable, which `agent/main.py` loads from `agent/.env` (gitignored; never commit it). The agent's MCP URL currently points at `127.0.0.1:7411/mcp` (an Aarmos fabric endpoint), not at `service-p`.

Manual smoke tests through the proxy:

```bash
curl -X POST localhost:8000/proxy/service-b/process -H 'content-type: application/json' -d '{"item":"x","quantity":3}'   # ALLOW
curl -X POST localhost:8000/proxy/service-b/process -H 'content-type: application/json' -d '{"item":"x","quantity":9}'   # DENY (max 5)
curl 'localhost:8001/workflow?item=sensor&tag=prod'     # A -> P -> B, then A -> P -> C
```

## Architecture

Two call chains, both funneled through `service-p` at `/proxy/{target_service}/{path}`:

1. **Agent chain:** `agent` (LangGraph ReAct loop: `agent` node ↔ `ToolNode`, `InMemorySaver` checkpointer) → `service-p /proxy/mcp-server/mcp` → `mcp_server` (FastMCP streamable HTTP) → `service-p /proxy/order-service/...` → `order-service` REST. The agent's request crosses the gate twice: once as an MCP `tools/call`, once as the REST call the tool makes. The MCP server reuses the inbound `x-request-id`, so both receipts share one ID.
2. **Service chain:** `service-a` → `service-p` → `service-b` / `service-c`.

### service-p internals (`service-p/main.py`)

- `ROUTES` maps a target name to its upstream base URL. Unknown targets → 404 + DENY receipt.
- `evaluate_policy()` is the fail-closed gate: anything not matching an explicit ALLOW branch falls through to `DENY no_policy_rule_for(...)` → 403. **Adding a route to `ROUTES` is not enough — you must also add an ALLOW rule here**, or every call to it is denied. `order-service` rules live in `evaluate_order_service_policy()` (an endpoint allowlist, order-ID format, quantity 1–5, a status allowlist; `DELETE` is deliberately not allowed).
- MCP traffic is inspected at the JSON-RPC level: for `tools/call`, the tool name and `arguments` are parsed so per-tool rules can be enforced (currently `create_restock_ticket` quantity must be 1–5). New per-tool policies go in that branch.
- A denied MCP `tools/call` is answered as HTTP 200 with a JSON-RPC `isError` tool result (not a 403), so the agent's LLM sees the reason instead of the MCP transport throwing.
- Responses are streamed (`client.send(stream=True)` + `StreamingResponse`), not buffered — required for MCP's long-lived `GET /mcp` SSE stream, which also gets no read timeout. The MCP SDK logs a harmless `ClosedResourceError` traceback when a session is closed via `DELETE`.
- On ALLOW it forwards with hop-by-hop headers stripped and adds `x-forwarded-by: service-p` and `x-request-id`; responses carry `x-request-id` and `x-receipt-hash`.
- `ReceiptLedger` appends to `service-p/receipts.jsonl` (gitignored). Each receipt is SHA-256 over the canonical JSON (`sort_keys`, compact separators) of the entry plus `prev_hash`; genesis `prev_hash` is 64 zeros, and the chain resumes from the last line on restart. Changing the receipt fields or canonicalization breaks verification of existing ledgers.

### Trust boundary on workers

`service-b`, `service-c` and `order-service` reject any request lacking `x-forwarded-by: service-p` with 403 (`verify_proxy`). This is a header check only, not authentication. `x-request-id` is propagated end-to-end and appears in every log line (`req_id=...`) for cross-service tracing.

## Docs

`README.md` and `ARCHITECTURE.md` describe the design.
