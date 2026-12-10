import logging
import sys
import httpx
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
ORDER_SERVICE_URL = "http://127.0.0.1:8055"

@mcp.tool()
async def create_order(order_id: str, item: str, quantity: int, status: str = "pending") -> dict:
    """Create a new order in the system."""
    logger.info("TOOL create_order order_id=%s item=%s qty=%s", order_id, item, quantity)
    async with httpx.AsyncClient() as client:
        try:
            payload = {"order_id": order_id, "item": item, "quantity": quantity, "status": status}
            resp = await client.post(f"{ORDER_SERVICE_URL}/orders", json=payload)
            resp.raise_for_status()
            return resp.json()
        except Exception as e:
            logger.error("Error calling order service: %s", e)
            return {"success": False, "error": str(e)}

@mcp.tool()
async def update_order(order_id: str, item: str, quantity: int, status: str = "pending") -> dict:
    """Update an existing order's details."""
    logger.info("TOOL update_order order_id=%s item=%s qty=%s", order_id, item, quantity)
    async with httpx.AsyncClient() as client:
        try:
            payload = {"order_id": order_id, "item": item, "quantity": quantity, "status": status}
            resp = await client.put(f"{ORDER_SERVICE_URL}/orders/{order_id}", json=payload)
            resp.raise_for_status()
            return resp.json()
        except Exception as e:
            logger.error("Error calling order service: %s", e)
            return {"success": False, "error": str(e)}

@mcp.tool()
async def get_order_status(order_id: str) -> dict:
    """Look up current fulfillment status and carrier details for an order ID."""
    clean_id = order_id.lstrip("#").strip()
    logger.info("TOOL get_order_status order_id=%s", clean_id)
    
    async with httpx.AsyncClient() as client:
        try:
            resp = await client.get(f"{ORDER_SERVICE_URL}/orders/{clean_id}")
            if resp.status_code == 404:
                return {"found": False, "order_id": clean_id, "error": "Order not found"}
            resp.raise_for_status()
            order_data = resp.json()
            return {"found": True, **order_data}
        except Exception as e:
            logger.error("Error calling order service: %s", e)
            return {"found": False, "error": str(e)}

@mcp.tool()
async def cancel_order(order_id: str) -> dict:
    """Cancel an existing order if it hasn't been delivered yet."""
    clean_id = order_id.lstrip("#").strip()
    logger.info("TOOL cancel_order order_id=%s", clean_id)
    
    async with httpx.AsyncClient() as client:
        try:
            resp = await client.post(f"{ORDER_SERVICE_URL}/orders/{clean_id}/cancel")
            resp.raise_for_status()
            return resp.json()
        except Exception as e:
            logger.error("Error calling order service: %s", e)
            return {"success": False, "error": str(e)}

@mcp.tool()
async def get_refund_status(order_id: str) -> dict:
    """Check the current status of a refund for a given order ID."""
    clean_id = order_id.lstrip("#").strip()
    logger.info("TOOL get_refund_status order_id=%s", clean_id)
    
    async with httpx.AsyncClient() as client:
        try:
            resp = await client.get(f"{ORDER_SERVICE_URL}/orders/{clean_id}/refund-status")
            resp.raise_for_status()
            return resp.json()
        except Exception as e:
            logger.error("Error calling order service: %s", e)
            return {"error": str(e)}

@mcp.tool()
async def create_restock_ticket(item: str, quantity: int, reason: str = "low_stock") -> dict:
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
async def list_open_orders() -> list[dict]:
    """List orders that have not yet been delivered."""
    logger.info("TOOL list_open_orders")
    async with httpx.AsyncClient() as client:
        try:
            resp = await client.get(f"{ORDER_SERVICE_URL}/orders")
            resp.raise_for_status()
            orders = resp.json()
            return [o for o in orders if o["status"] != "delivered"]
        except Exception as e:
            logger.error("Error calling order service: %s", e)
            return []

if __name__ == "__main__":
    app = mcp.streamable_http_app()
    logger.info("Starting MCP server on http://127.0.0.1:8050/mcp")
    uvicorn.run(app, host="127.0.0.1", port=8050)
