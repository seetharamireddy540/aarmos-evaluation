import asyncio
import logging
import os
import sys
from pathlib import Path
from typing import Annotated, TypedDict

from dotenv import load_dotenv

from langchain_core.messages import AnyMessage, HumanMessage, SystemMessage
from langchain_mcp_adapters.client import MultiServerMCPClient
from langchain_ollama import ChatOllama
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import START, StateGraph
from langgraph.graph.message import add_messages
from langgraph.prebuilt import ToolNode, tools_condition

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s",
    stream=sys.stdout,
    force=True,
)
logger = logging.getLogger("interactive-mcp-agent")

# Load agent/.env regardless of the working directory; real env vars take precedence.
load_dotenv(Path(__file__).parent / ".env")


SYSTEM_PROMPT = (
    "You operate an order system through tools. Pass tool arguments exactly as the user states them; "
    "use singular item names and always include every field the user gives (such as status). "
    "If a tool result says the request was refused by a policy (for example 'Refused by Aarmos Fabric'), "
    "tell the user it was blocked by policy and quote the reason in one sentence. Never call that a system error, "
    "and never retry a refused request with altered values."
)


class AgentState(TypedDict):
    messages: Annotated[list[AnyMessage], add_messages]


async def run_interactive_loop() -> None:
    #mcp_url = "http://127.0.0.1:8000/proxy/mcp-server/mcp"
    # MCP_URL: Aarmos agent address (governed) or the MCP server itself (ungoverned).
    mcp_url = os.environ.get("MCP_URL", "http://127.0.0.1:7411/mcp")
    # Agent-identity credential (fabric-agent.<agent>.<secret>), sent as a Bearer token.
    # Kept out of source: set AARMOS_AGENT_CREDENTIAL or put it in agent/.env (gitignored).
    # Optional only when MCP_URL points straight at the MCP server (no Aarmos).
    mcp_token = os.environ.get("AARMOS_AGENT_CREDENTIAL", "").strip()
    if not mcp_token and mcp_url.rstrip("/").endswith(":7411/mcp"):
        sys.exit("AARMOS_AGENT_CREDENTIAL is not set (export it or add it to agent/.env)")
    ollama_model = os.environ.get("OLLAMA_MODEL", "gemma4:26b-mlx")
    ollama_base_url = os.environ.get("OLLAMA_BASE_URL", "http://127.0.0.1:11434")
    thread_id = "session-1"

    logger.info(
        "Connecting to MCP server at %s as %s",
        mcp_url,
        ".".join(mcp_token.split(".")[:2]) or "no credential",  # log the agent identity, never the secret
    )
    mcp_client = MultiServerMCPClient(
        {
            "external_ops": {
                "transport": "streamable_http",
                "url": mcp_url,
                "headers": {"Authorization": f"Bearer {mcp_token}"} if mcp_token else {},
            }
        }
    )

    mcp_tools = await mcp_client.get_tools()
    logger.info("Loaded %d MCP tools: %s", len(mcp_tools), [t.name for t in mcp_tools])

    llm = ChatOllama(
        model=ollama_model,
        base_url=ollama_base_url,
        temperature=0,
    ).bind_tools(mcp_tools)

    async def agent_node(state: AgentState) -> dict:
        response = await llm.ainvoke([SystemMessage(SYSTEM_PROMPT), *state["messages"]])
        return {"messages": [response]}

    builder = StateGraph(AgentState)
    builder.add_node("agent", agent_node)
    # handle_tool_errors=True: tool failures (incl. policy-gate denials, which arrive
    # as MCP isError results) become ToolMessages the LLM can explain, instead of
    # aborting the turn and leaving an unanswered tool call in the thread history.
    builder.add_node("tools", ToolNode(mcp_tools, handle_tool_errors=True))

    builder.add_edge(START, "agent")
    builder.add_conditional_edges("agent", tools_condition)
    builder.add_edge("tools", "agent")

    checkpointer = InMemorySaver()
    graph = builder.compile(checkpointer=checkpointer)
    config = {"configurable": {"thread_id": thread_id}}

    print(f"\nAgent ready on thread '{thread_id}'. Type a prompt (or 'exit' / 'quit' to stop).\n")

    while True:
        try:
            user_input = await asyncio.to_thread(input, "You> ")
        except (EOFError, KeyboardInterrupt):
            print("\nExiting agent loop.")
            break

        prompt = user_input.strip()
        if not prompt:
            continue
        if prompt.lower() in {"exit", "quit", "q"}:
            print("Exiting agent loop.")
            break

        try:
            async for event in graph.astream(
                {"messages": [HumanMessage(content=prompt)]},
                config=config,
                stream_mode="updates",
            ):
                for node_name, update in event.items():
                    last_msg = update["messages"][-1]
                    if node_name == "agent" and getattr(last_msg, "tool_calls", None):
                        logger.info("TOOL_CALLS %s", last_msg.tool_calls)
                    elif node_name == "tools":
                        logger.info("TOOL_RESULT %s", last_msg.content)
                    elif node_name == "agent" and last_msg.content:
                        print(f"\nAgent> {last_msg.content}\n")
        except Exception as exc:
            logger.error("Turn failed: %s", exc)
            print(f"\nAgent error: {exc}\n")


if __name__ == "__main__":
    asyncio.run(run_interactive_loop())