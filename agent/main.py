import asyncio
import logging
import os
import sys
from typing import Annotated, TypedDict

from langchain_core.messages import AnyMessage, HumanMessage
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


class AgentState(TypedDict):
    messages: Annotated[list[AnyMessage], add_messages]


async def run_interactive_loop() -> None:
    mcp_url = os.getenv(
        "MCP_SERVER_URL",
        "http://127.0.0.1:8000/proxy/mcp-server/mcp",
    )
    mcp_token = os.getenv("MCP_API_TOKEN", "dev-token")
    ollama_model = os.getenv("OLLAMA_MODEL", "gemma4:26b-mlx")
    ollama_base_url = os.getenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434")
    thread_id = os.getenv("THREAD_ID", "session-1")

    logger.info("Connecting to MCP server at %s", mcp_url)
    mcp_client = MultiServerMCPClient(
        {
            "external_ops": {
                "transport": "streamable_http",
                "url": mcp_url,
                "headers": {"Authorization": f"Bearer {mcp_token}"},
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
        response = await llm.ainvoke(state["messages"])
        return {"messages": [response]}

    builder = StateGraph(AgentState)
    builder.add_node("agent", agent_node)
    builder.add_node("tools", ToolNode(mcp_tools))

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