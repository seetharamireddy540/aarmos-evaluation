import logging
import sys
from mcp.server.fastmcp import FastMCP
import uvicorn

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s",
    stream=sys.stdout,
    force=True,
)
logger = logging.getLogger("mcp-order-server")

mcp = FastMCP("ExternalOrderOps")

ORDERS: dict[str, dict] = {
    "4091": {"order_id": "4091", "status": "shipped", "carrier": "UPS", "item": "camera", "quantity": 2},
    "4092": {"order_id": "4092", "status": "processing", "carrier": None, "item": "sensor", "quantity": 5},
    "4093": {"order_id": "4093", "status": "delivered", "carrier": "FedEx", "item": "gateway", "quantity": 1},
}


@mcp.tool()
def get_order_status(order_id: str) -> dict:
    """Look up current fulfillment status and carrier details for an order ID."""
    clean_id = order_id.lstrip("#").strip()
    logger.info("TOOL get_order_status order_id=%s", clean_id)
    order = ORDERS.get(clean_id)
    if not order:
        return {"found": False, "order_id": clean_id, "error": "Order not found"}
    return {"found": True, **order}


@mcp.tool()
def create_restock_ticket(item: str, quantity: int, reason: str = "low_stock") -> dict:
    """Create a restock ticket for an item when inventory needs replenishment."""
    logger.info("TOOL create_restock_ticket item=%s qty=%s reason=%s", item, quantity, reason)
    if quantity <= 0:
        return {"created": False, "error": "Quantity must be positive"}
    return {
        "created": True,
        "ticket_id": f"RST-{item.upper()}-{quantity}",
        "item": item,
        "quantity": quantity,
        "reason": reason,
        "status": "queued",
    }


@mcp.tool()
def list_open_orders() -> list[dict]:
    """List orders that have not yet been delivered."""
    logger.info("TOOL list_open_orders")
    return [o for o in ORDERS.values() if o["status"] != "delivered"]


if __name__ == "__main__":
    app = mcp.streamable_http_app()
    logger.info("Starting MCP server on http://127.0.0.1:8050/mcp")
    uvicorn.run(app, host="127.0.0.1", port=8050)