"""Deterministic demo: the same MCP calls with and without Aarmos (no LLM involved).

  docker compose run --rm agent python /app/demo/check.py            # through Aarmos (default MCP_URL)
  docker compose run --rm -e MCP_URL=http://127.0.0.1:8050/mcp agent python /app/demo/check.py   # direct
"""
import asyncio
import os

from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client

CALLS = [
    ("create_order", {"order_id": "9101", "item": "camera", "quantity": 2, "status": "pending"}),
    ("create_order", {"order_id": "9102", "item": "drone", "quantity": 2, "status": "pending"}),
    ("create_order", {"order_id": "9103", "item": "sensor", "quantity": 1, "status": "shipped"}),
    ("cancel_order", {"order_id": "4092"}),
]


async def main() -> None:
    url = os.environ.get("MCP_URL", "http://127.0.0.1:7411/mcp")
    token = os.environ.get("AARMOS_AGENT_CREDENTIAL", "").strip()
    headers = {"Authorization": f"Bearer {token}"} if token and ":7411" in url else {}
    print(f"\n=== MCP endpoint: {url}  ({'through Aarmos' if ':7411' in url else 'direct, no Aarmos'})\n")
    async with streamablehttp_client(url, headers=headers) as (read, write, _):
        async with ClientSession(read, write) as session:
            await session.initialize()
            tools = [t.name for t in (await session.list_tools()).tools]
            print(f"Tools the agent can see ({len(tools)}): {', '.join(tools)}\n")
            for name, args in CALLS:
                result = await session.call_tool(name, args)
                text = " ".join(getattr(c, "text", "") for c in result.content)
                verdict = "REFUSED" if result.isError or "Refused by Aarmos" in text else "EXECUTED"
                print(f"{verdict:9} {name} {args}\n          -> {text[:160]}\n")


asyncio.run(main())
