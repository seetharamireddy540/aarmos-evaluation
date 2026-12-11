import logging
import os
import sys
import httpx
from mcp.server.fastmcp import Context, FastMCP
import uvicorn

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s",
    stream=sys.stdout,
    force=True,
)
logger = logging.getLogger("mcp-order-server")

mcp = FastMCP("ExternalOrderOps")

# All order-service traffic goes through the service-p policy gate, never direct to :8055.
# Override with ORDER_SERVICE_URL (e.g. in Docker Compose, where order-service is reached directly).
ORDER_SERVICE_URL = os.environ.get("ORDER_SERVICE_URL", "http://127.0.0.1:8000/proxy/order-service")


def _request_id(ctx: Context | None) -> str | None:
    """Reuse the x-request-id service-p stamped on the inbound MCP call, so the
    agent's tool call and the resulting order-service call share one id in the ledger."""
    try:
        return ctx.request_context.request.headers.get("x-request-id")
    except Exception:
        return None


class OrderServiceError(Exception):
    def __init__(self, status_code: int, detail):
        self.status_code = status_code
        self.detail = detail
        super().__init__(f"HTTP {status_code}: {detail}")


async def _order_call(method: str, path: str, ctx: Context | None = None, **kwargs):
    headers = {}
    if req_id := _request_id(ctx):
        headers["x-request-id"] = req_id
    async with httpx.AsyncClient(timeout=10.0) as client:
        resp = await client.request(method, f"{ORDER_SERVICE_URL}{path}", headers=headers, **kwargs)
    if resp.is_success:
        return resp.json()
    try:
        detail = resp.json().get("detail", resp.text)
    except Exception:
        detail = resp.text
    raise OrderServiceError(resp.status_code, detail)


def _error(e: Exception) -> dict:
    logger.error("Error calling order service: %s", e)
    if isinstance(e, OrderServiceError) and isinstance(e.detail, dict) and e.detail.get("decision") == "DENY":
        return {"success": False, "denied_by_policy": True, "reason": e.detail.get("reason")}
    return {"success": False, "error": str(e)}


@mcp.tool()
async def create_order(order_id: str, item: str, quantity: int, status: str = "pending", ctx: Context = None) -> dict:
    """Create a new order in the system."""
    logger.info("TOOL create_order order_id=%s item=%s qty=%s", order_id, item, quantity)
    payload = {"order_id": order_id, "item": item, "quantity": quantity, "status": status}
    try:
        return await _order_call("POST", "/orders", ctx, json=payload)
    except Exception as e:
        return _error(e)


@mcp.tool()
async def update_order(order_id: str, item: str, quantity: int, status: str = "pending", ctx: Context = None) -> dict:
    """Update an existing order's details."""
    clean_id = order_id.lstrip("#").strip()
    logger.info("TOOL update_order order_id=%s item=%s qty=%s", clean_id, item, quantity)
    payload = {"order_id": clean_id, "item": item, "quantity": quantity, "status": status}
    try:
        return await _order_call("PUT", f"/orders/{clean_id}", ctx, json=payload)
    except Exception as e:
        return _error(e)


@mcp.tool()
async def get_order_status(order_id: str, ctx: Context = None) -> dict:
    """Look up current fulfillment status and carrier details for an order ID."""
    clean_id = order_id.lstrip("#").strip()
    logger.info("TOOL get_order_status order_id=%s", clean_id)
    try:
        return {"found": True, **await _order_call("GET", f"/orders/{clean_id}", ctx)}
    except OrderServiceError as e:
        if e.status_code == 404:
            return {"found": False, "order_id": clean_id, "error": "Order not found"}
        return {"found": False, **_error(e)}
    except Exception as e:
        return {"found": False, **_error(e)}


@mcp.tool()
async def cancel_order(order_id: str, ctx: Context = None) -> dict:
    """Cancel an existing order if it hasn't been delivered yet."""
    clean_id = order_id.lstrip("#").strip()
    logger.info("TOOL cancel_order order_id=%s", clean_id)
    try:
        return await _order_call("POST", f"/orders/{clean_id}/cancel", ctx)
    except Exception as e:
        return _error(e)


@mcp.tool()
async def get_refund_status(order_id: str, ctx: Context = None) -> dict:
    """Check the current status of a refund for a given order ID."""
    clean_id = order_id.lstrip("#").strip()
    logger.info("TOOL get_refund_status order_id=%s", clean_id)
    try:
        return await _order_call("GET", f"/orders/{clean_id}/refund-status", ctx)
    except Exception as e:
        return _error(e)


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
async def list_open_orders(ctx: Context = None) -> list[dict]:
    """List open orders, i.e. orders that are neither delivered nor cancelled."""
    logger.info("TOOL list_open_orders")
    try:
        orders = await _order_call("GET", "/orders", ctx)
    except Exception as e:
        logger.error("Error calling order service: %s", e)
        # Raise (-> MCP isError result) instead of returning [], which the agent
        # would misreport as "there are no open orders".
        raise RuntimeError(f"Order service unavailable: {e}") from e
    return [o for o in orders if o["status"] not in {"delivered", "cancelled"}]


if __name__ == "__main__":
    app = mcp.streamable_http_app()
    host = os.environ.get("MCP_HOST", "127.0.0.1")
    port = int(os.environ.get("MCP_PORT", "8050"))
    logger.info("Starting MCP server on http://%s:%s/mcp (orders via %s)", host, port, ORDER_SERVICE_URL)
    uvicorn.run(app, host=host, port=port)
