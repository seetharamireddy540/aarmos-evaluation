from contextlib import asynccontextmanager
import hashlib
import json
import logging
from pathlib import Path
import sys
import time
import uuid
from fastapi import FastAPI, HTTPException, Request, Response
import httpx
import uvicorn

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s",
    stream=sys.stdout,
    force=True,
)
logger = logging.getLogger("service-p")

LOOPBACK_HOST = "127.0.0.1"
RECEIPT_FILE = Path(__file__).parent / "receipts.jsonl"

# Add "mcp-server" to ROUTES in service-p/main.py:
ROUTES: dict[str, str] = {
    "service-a": f"http://{LOOPBACK_HOST}:8001",
    "service-b": f"http://{LOOPBACK_HOST}:8002",
    "service-c": f"http://{LOOPBACK_HOST}:8003",
    "mcp-server": f"http://{LOOPBACK_HOST}:8050",
}

HOP_BY_HOP_HEADERS = {
    "host",
    "connection",
    "keep-alive",
    "proxy-authenticate",
    "proxy-authorization",
    "te",
    "trailers",
    "transfer-encoding",
    "upgrade",
}


class ReceiptLedger:
    """Append-only hash-chained receipt log (modeled on Aarmos AVAR receipts)."""

    def __init__(self, path: Path):
        self.path = path
        self.prev_hash = "0" * 64
        if self.path.exists():
            lines = self.path.read_text(encoding="utf-8").strip().splitlines()
            if lines:
                self.prev_hash = json.loads(lines[-1])["receipt_hash"]

    def record(self, entry: dict) -> dict:
        payload = {**entry, "prev_hash": self.prev_hash}
        canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
        receipt_hash = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
        receipt = {**payload, "receipt_hash": receipt_hash}
        with self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(receipt) + "\n")
        self.prev_hash = receipt_hash
        return receipt


def evaluate_policy(
    target_service: str,
    clean_path: str,
    method: str,
    query_params: dict,
    body_bytes: bytes,
) -> tuple[str, str]:
    """Fail-closed pre-execution policy gate."""
    if clean_path == "health" and method == "GET":
        return "ALLOW", "health_check_allowed"

    # Govern MCP Streamable HTTP calls (initialize, list_tools, call_tool)
    if target_service == "mcp-server" and clean_path == "mcp":
        if method == "GET":
            return "ALLOW", "mcp_sse_or_get_allowed"
        if method == "POST" and body_bytes:
            try:
                rpc = json.loads(body_bytes.decode("utf-8"))
                if rpc.get("method") == "tools/call":
                    params = rpc.get("params", {})
                    tool_name = params.get("name")
                    args = params.get("arguments", {})
                    if tool_name == "create_restock_ticket":
                        qty = args.get("quantity", 0)
                        if not isinstance(qty, int) or qty <= 0 or qty > 5:
                            return "DENY", f"mcp_restock_quantity_policy_failed(qty={qty}, max=5)"
                return "ALLOW", f"mcp_rpc_allowed({rpc.get('method', 'unknown')})"
            except Exception:
                return "DENY", "invalid_mcp_jsonrpc_body"
        return "ALLOW", "mcp_post_allowed"

    if target_service == "service-b" and clean_path == "process" and method == "POST":
        try:
            data = json.loads(body_bytes.decode("utf-8"))
        except Exception:
            return "DENY", "invalid_json_payload"

        qty = data.get("quantity")
        if not isinstance(qty, int) or qty < 1:
            return "DENY", "missing_or_invalid_quantity"
        if qty > 5:
            return "DENY", f"quantity_exceeds_policy_limit(qty={qty}, max=5)"
        return "ALLOW", "within_quantity_limit"
    
    if target_service == "service-a" and clean_path == "workflow" and method.upper() in {"GET", "POST"}:
        return "ALLOW", "service_a_workflow_allowed"

    if target_service == "service-c" and clean_path == "enrich" and method == "GET":
        tag = query_params.get("tag", "default")
        allowed_tags = {"prod", "staging", "edge", "default"}
        if tag not in allowed_tags:
            return "DENY", f"tag_not_in_allowlist(tag={tag})"
        return "ALLOW", "tag_in_allowlist"

    return "DENY", f"no_policy_rule_for({target_service}/{clean_path})"

@asynccontextmanager
async def lifespan(app: FastAPI):
    limits = httpx.Limits(max_connections=100, max_keepalive_connections=20, keepalive_expiry=30.0)
    timeout = httpx.Timeout(connect=2.0, read=10.0, write=10.0, pool=2.0)
    app.state.ledger = ReceiptLedger(RECEIPT_FILE)
    async with httpx.AsyncClient(limits=limits, timeout=timeout) as client:
        app.state.http_client = client
        logger.info("Service P Policy Gate + Receipt Ledger ready on %s", RECEIPT_FILE)
        yield


app = FastAPI(title="Service P (Inline Policy Gate)", lifespan=lifespan)


@app.get("/health")
async def health():
    return {"status": "ok"}

@app.api_route(
    "/proxy/{target_service}/{path:path}",
    methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
)
async def govern_and_forward(target_service: str, path: str, request: Request):
    request_id = request.headers.get("x-request-id") or str(uuid.uuid4())
    clean_path = path.lstrip("/")
    query_dict = dict(request.query_params)
    body = await request.body()

    if target_service not in ROUTES:
        receipt = request.app.state.ledger.record(
            {
                "request_id": request_id,
                "target": target_service,
                "path": clean_path,
                "decision": "DENY",
                "reason": "unknown_target_service",
                "dispatched": False,
            }
        )
        raise HTTPException(status_code=404, detail={"error": "Unknown target", "receipt": receipt})

    # Step 1: Evaluate policy BEFORE dispatching anything upstream
    decision, reason = evaluate_policy(
        target_service=target_service,
        clean_path=clean_path,
        method=request.method,
        query_params=query_dict,
        body_bytes=body,
    )

    if decision != "ALLOW":
        receipt = request.app.state.ledger.record(
            {
                "request_id": request_id,
                "target": target_service,
                "path": clean_path,
                "method": request.method,
                "decision": "DENY",
                "reason": reason,
                "dispatched": False,
            }
        )
        logger.warning(
            "req_id=%s GATE_DENY target=%s/%s reason=%s receipt_hash=%s",
            request_id,
            target_service,
            clean_path,
            reason,
            receipt["receipt_hash"][:12],
        )
        raise HTTPException(
            status_code=403,
            detail={
                "decision": "DENY",
                "reason": reason,
                "dispatched_to_upstream": False,
                "receipt_hash": receipt["receipt_hash"],
            },
        )

    # Step 2: Policy ALLOWED -> forward request to upstream service
    target_url = f"{ROUTES[target_service]}/{clean_path}"
    forwarded_headers = {
        k: v for k, v in request.headers.items() if k.lower() not in HOP_BY_HOP_HEADERS
    }
    forwarded_headers["x-forwarded-by"] = "service-p"
    forwarded_headers["x-request-id"] = request_id

    client: httpx.AsyncClient = request.app.state.http_client
    start = time.perf_counter()

    try:
        upstream_resp = await client.request(
            method=request.method,
            url=target_url,
            params=request.query_params,
            headers=forwarded_headers,
            content=body,
        )
    except httpx.RequestError as exc:
        receipt = request.app.state.ledger.record(
            {
                "request_id": request_id,
                "target": target_service,
                "path": clean_path,
                "decision": "ALLOW",
                "reason": reason,
                "dispatched": True,
                "upstream_status": "NETWORK_ERROR",
            }
        )
        raise HTTPException(status_code=502, detail=f"Upstream error: {exc}") from exc

    elapsed_ms = (time.perf_counter() - start) * 1000
    receipt = request.app.state.ledger.record(
        {
            "request_id": request_id,
            "target": target_service,
            "path": clean_path,
            "method": request.method,
            "decision": "ALLOW",
            "reason": reason,
            "dispatched": True,
            "upstream_status": upstream_resp.status_code,
        }
    )

    logger.info(
        "req_id=%s GATE_ALLOW -> FORWARDED %s/%s status=%s duration=%.1fms receipt_hash=%s",
        request_id,
        target_service,
        clean_path,
        upstream_resp.status_code,
        elapsed_ms,
        receipt["receipt_hash"][:12],
    )

    resp_headers = {
        k: v
        for k, v in upstream_resp.headers.items()
        if k.lower() not in HOP_BY_HOP_HEADERS and k.lower() != "content-length"
    }
    resp_headers["x-request-id"] = request_id
    resp_headers["x-receipt-hash"] = receipt["receipt_hash"]

    return Response(
        content=upstream_resp.content,
        status_code=upstream_resp.status_code,
        headers=resp_headers,
        media_type=upstream_resp.headers.get("content-type"),
    )


if __name__ == "__main__":
    logger.info("Starting Service P strictly on loopback http://%s:8000", LOOPBACK_HOST)
    uvicorn.run("main:app", host=LOOPBACK_HOST, port=8000, reload=True)