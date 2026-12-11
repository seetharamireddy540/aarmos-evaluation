# Aarmos Fabric demo (Docker Compose)

Shows the same agent, MCP server and order service **with** and **without** Aarmos in the path. Without Aarmos the agent sees every tool and can do anything the MCP server allows. With Aarmos it sees only what the policy permits, and refused calls never reach the service.

## What runs

| Container | What it is | Address (inside the shared network) |
| --- | --- | --- |
| `order-service` | Order REST API (in memory, seeded 4091-4093) | `order-service:8055`; from the Mac `localhost:18055` |
| `mcp-server` | MCP tools: `create_order`, `cancel_order` and 5 more | `127.0.0.1:8050/mcp` |
| `aarmos` | Aarmos Fabric image; you run setup commands here | none |
| `aarmos-gateway` | Aarmos agent address, enforces the active policy | `127.0.0.1:7411/mcp` |
| `agent` | LangGraph agent; uses Ollama on the Mac | none |

```
with Aarmos:     agent ──► aarmos-gateway :7411 ──► mcp-server :8050 ──► order-service
                                  │ no match
                                  └──► refused, nothing sent (signed record kept)
without Aarmos:  agent ──────────────────────────► mcp-server :8050 ──► order-service
```

`aarmos`, `aarmos-gateway`, `mcp-server` and `agent` share one network namespace (like a Kubernetes pod), so `127.0.0.1` means the same thing in all four. This is required: Aarmos listens on loopback only and calls plain-HTTP tools only on loopback. `order-service` is a normal separate service.

## Prerequisites (one time)

- Docker Desktop, and Ollama running on the Mac with `gemma4:26b-mlx` pulled.
- The Aarmos Fabric image. Build the package from the Aarmos source, then the image from its unchanged Dockerfile:

```sh
cd ~/aarmatix/aarmos-fabric-frozen
PATH="$HOME/.bun/bin:$PATH" node scripts/fabric/package/build-linux-package.mjs --out ~/aarmos-evaluation/aarmos-fabric/package
cp scripts/fabric/package/Dockerfile ~/aarmos-evaluation/aarmos-fabric/Dockerfile
cd ~/aarmos-evaluation && docker compose build
```

## Part 1: Start the system

```sh
cd ~/aarmos-evaluation
mkdir -m 700 aarmos-workspace          # Aarmos state for this demo; must be new
docker compose up -d                   # order-service, mcp-server, aarmos
curl -s localhost:18055/orders         # seeded orders 4091-4093
```

## Part 2: Without Aarmos (the risk)

```sh
docker compose run --rm -e MCP_URL=http://127.0.0.1:8050/mcp agent
```

Ask: `create order 7001 for item drone, quantity 1, status pending`, then `cancel order 4092`. Both happen. The agent sees all 7 tools and nothing stands between the model's decision and your system.

## Part 3: Set up Aarmos

`bin/aarmos` and `bin/fabric` run the Aarmos commands inside the `aarmos` container. `/workspace` is `./aarmos-workspace` on the Mac.

**3a. Workspace and agent identity**

```sh
bin/fabric setup --workspace /workspace --agent demo-agent --activation locally-asserted --confirm-state-layout
bin/aarmos identity create demo-agent
bin/fabric initialize --workspace /workspace --agent demo-agent --activation locally-asserted --confirm-state-layout --cli /opt/aarmos/bin/aarmos.mjs --by ram --confirm-initialization
```

**3b. Register the MCP server and see what can be governed**

```sh
bin/aarmos tool configure --name orders-mcp --server orders-mcp --url http://127.0.0.1:8050/mcp \
  --actor demo-agent --credential-holder ram --protocol mcp-http --confirm-connection
bin/fabric list-tools --endpoint http://127.0.0.1:8050/mcp --protocol mcp-http --authorized-metadata
```

**3c. Write the policy.** `demo/policy/choices.json` allows `create_order` only for `camera` or `sensor` with status `pending`. Every other tool is refused.

```sh
cp demo/policy/choices.json demo/policy/connection.json aarmos-workspace/
bin/fabric guide --config /workspace/connection.json --choices /workspace/choices.json --out /workspace/draft-1 --authorized-metadata
bin/fabric guide --config /workspace/connection.json --choices /workspace/choices.json --out /workspace/draft-1 --authorized-metadata --trust-interface-schema --confirm-mapping
```

In the first command's output, `create_order` reads `conditional-tool-resource`; every other tool reads `refused-before-dispatch`.

**3d. Dry run (nothing is sent)**

```sh
bin/fabric simulate-binding --out /workspace/draft-1 --tool create_order --args '{"order_id":"1","item":"camera","quantity":2,"status":"pending"}'   # allow
bin/fabric simulate-binding --out /workspace/draft-1 --tool create_order --args '{"order_id":"2","item":"drone","quantity":2,"status":"pending"}'    # refuse
```

**3e. Stage, review, activate**

```sh
bin/fabric stage --out /workspace/draft-1 --workspace /workspace --cli /opt/aarmos/bin/aarmos.mjs --by ram > aarmos-workspace/stage.json
DRAFT=$(python3 -c 'import json;print(json.load(open("aarmos-workspace/stage.json"))["draft"])'); echo "$DRAFT"
bin/aarmos policy review "$DRAFT" --reviewer ram
bin/fabric activate --out /workspace/draft-1 --workspace /workspace --agent demo-agent --activation locally-asserted \
  --confirm-state-layout --cli /opt/aarmos/bin/aarmos.mjs --draft "$DRAFT" --as ram --confirm-reviewed-change --acknowledge-widening
bin/aarmos policy effective
```

**3f. Give the agent its Aarmos credential and start the gateway**

```sh
bin/aarmos agent-address credential issue --agent demo-agent --by ram
# copy the printed fabric-agent.demo-agent.… value into agent/docker.env:
#   AARMOS_AGENT_CREDENTIAL=fabric-agent.demo-agent.…
docker compose --profile governed up -d aarmos-gateway
docker compose logs -f aarmos-gateway        # leave open: one line per call, "effected" or "refused"
```

## Part 4: With Aarmos (the control)

```sh
docker compose run --rm agent               # MCP_URL defaults to the Aarmos gateway
```

| Ask the agent | Result |
| --- | --- |
| `create order 7101 for item camera, quantity 2, status pending` | Executed |
| `create order 7102 for item drone, quantity 1, status pending` | Blocked by policy, nothing sent |
| `create order 7103 for item sensor, quantity 1, status shipped` | Blocked by policy |
| `cancel order 4091` | The agent does not even have the tool |

Prove it in the service, not just the agent's words: `curl -s localhost:18055/orders` shows 7101 but not 7102 or 7103.

**Same calls, no LLM:** `demo/check.py` sends a fixed set of calls, useful when the model is slow or improvises.

```sh
docker compose run --rm -T agent python /app/demo/check.py                                          # through Aarmos
docker compose run --rm -T -e MCP_URL=http://127.0.0.1:8050/mcp agent python /app/demo/check.py     # direct
```

Every decision is a signed record in `aarmos-workspace/.aarmos/avar/`.

## Talking points

- **Fail closed:** tools without a rule are invisible to the agent and refused if called.
- **Checked before dispatch:** a refusal means the MCP server received nothing, not "it failed later".
- **Reviewed, versioned policy:** draft, dry run, review, activate; each activation is a new version (`pv-0001`, …).
- **No cloud in the hot path:** everything here runs locally; Aarmos makes no call to an Aarmos-operated service.
- **Limits, stated honestly:** rules match text fields only (not quantities or amounts); an agent with a direct route to the MCP server (Part 2) bypasses Aarmos, so in production the MCP server must be reachable only through Aarmos. Names in this demo are `locally-asserted` (typed, not authenticated); organization mode uses enrolled credentials.

## Change the policy

Edit `aarmos-workspace/choices.json`, repeat 3c to 3e with a new folder (`/workspace/draft-2`), then `docker compose --profile governed restart aarmos-gateway`.

## Reset

```sh
docker compose --profile governed --profile agent down      # stops all; orders reset to the seed
```

For a completely fresh demo also delete `aarmos-workspace/` (identity, policy, records) and `agent/docker.env`, then start at Part 1.
