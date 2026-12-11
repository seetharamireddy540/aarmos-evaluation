from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel
from typing import Dict, List
import os
import uvicorn

# Set REQUIRE_PROXY=false only where service-p is not deployed (the Docker Compose demo).
REQUIRE_PROXY = os.environ.get("REQUIRE_PROXY", "true").lower() != "false"


def verify_proxy(x_forwarded_by: str | None = Header(default=None)) -> None:
    """Only accept requests that passed through the service-p policy gate."""
    if REQUIRE_PROXY and x_forwarded_by != "service-p":
        raise HTTPException(
            status_code=403,
            detail="Direct access forbidden; route requests through Service P",
        )


app = FastAPI(title="Order Service", dependencies=[Depends(verify_proxy)])

# In-memory database
class Order(BaseModel):
    order_id: str
    item: str
    quantity: int
    status: str = "pending" # pending, shipped, delivered, cancelled, processing

ORDERS: Dict[str, Order] = {
    "4091": Order(order_id="4091", item="camera", quantity=2, status="shipped"),
    "4092": Order(order_id="4092", item="sensor", quantity=5, status="processing"),
    "4093": Order(order_id="4093", item="gateway", quantity=1, status="delivered"),
}

@app.get("/orders", response_model=List[Order])
async def get_orders():
    return list(ORDERS.values())

@app.get("/orders/{order_id}", response_model=Order)
async def get_order(order_id: str):
    if order_id not in ORDERS:
        raise HTTPException(status_code=404, detail="Order not found")
    return ORDERS[order_id]

@app.post("/orders", response_model=Order)
async def create_order(order: Order):
    if order.order_id in ORDERS:
        raise HTTPException(status_code=400, detail="Order ID already exists")
    ORDERS[order.order_id] = order
    return order

@app.put("/orders/{order_id}", response_model=Order)
async def update_order(order_id: str, updated_order: Order):
    if order_id not in ORDERS:
        raise HTTPException(status_code=404, detail="Order not found")
    updated_order.order_id = order_id
    ORDERS[order_id] = updated_order
    return updated_order

@app.post("/orders/{order_id}/cancel")
async def cancel_order(order_id: str):
    if order_id not in ORDERS:
        raise HTTPException(status_code=404, detail="Order not found")
    order = ORDERS[order_id]
    if order.status == "delivered":
        raise HTTPException(status_code=400, detail="Cannot cancel a delivered order")
    order.status = "cancelled"
    return {"message": f"Order {order_id} has been cancelled", "status": order.status}

@app.get("/orders/{order_id}/refund-status")
async def get_refund_status(order_id: str):
    if order_id not in ORDERS:
        raise HTTPException(status_code=404, detail="Order not found")
    
    order = ORDERS[order_id]
    # Mock logic: if cancelled, it's either refund_pending or refund_completed
    if order.status == "cancelled":
        # Just return a mock status
        return {"order_id": order_id, "refund_status": "refund_pending"}
    else:
        return {"order_id": order_id, "refund_status": "no_refund_needed"}

@app.delete("/orders/{order_id}")
async def delete_order(order_id: str):
    if order_id not in ORDERS:
        raise HTTPException(status_code=404, detail="Order not found")
    del ORDERS[order_id]
    return {"message": f"Order {order_id} deleted"}

if __name__ == "__main__":
    uvicorn.run(app, host=os.environ.get("ORDER_SERVICE_HOST", "127.0.0.1"), port=8055)
