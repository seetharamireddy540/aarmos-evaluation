from contextlib import asynccontextmanager
import logging
import sys
import time
import uuid
from fastapi import FastAPI, HTTPException, Request
import httpx
import uvicorn

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s",
    stream=sys.stdout,
    force=True,
)
logger = logging.getLogger("service-a")

LOOPBACK_HOST = "127.0.0.1"
PROXY_URL = f"http://{LOOPBACK_HOST}:8000"


@asynccontextmanager
async def lifespan(app: FastAPI):
    async with httpx.AsyncClient(timeout=10.0) as client:
        app.state.http_client = client
        yield


app = FastAPI(title="Service A (Initiator)", lifespan=lifespan)


async def call_via_proxy(
    client: httpx.AsyncClient,
    method: str,
    target_service: str,
    path: str,
    request_id: str | None = None,
    **kwargs,
):
    req_id = request_id or str(uuid.uuid4())
    url = f"{PROXY_URL}/proxy/{target_service}/{path.lstrip('/')}"
    headers = dict(kwargs.pop("headers", {}) or {})
    headers["x-request-id"] = req_id

    logger.info(
        "req_id=%s SENDING_TO_PROXY method=%s proxy_url=%s target=%s kwargs=%s",
        req_id,
        method,
        url,
        target_service,
        kwargs,
    )

    start = time.perf_counter()
    try:
        resp = await client.request(method=method, url=url, headers=headers, **kwargs)
        elapsed_ms = (time.perf_counter() - start) * 1000
        resp_preview = resp.text[:1000] if resp.text else "<empty>"

        logger.info(
            "req_id=%s PROXY_REPLY status=%s duration=%.1fms body=%s",
            req_id,
            resp.status_code,
            elapsed_ms,
            resp_preview,
        )
        resp.raise_for_status()
        return resp.json()
    except httpx.HTTPStatusError as exc:
        logger.error(
            "req_id=%s PROXY_HTTP_ERROR status=%s detail=%s",
            req_id,
            exc.response.status_code,
            exc.response.text,
        )
        raise HTTPException(
            status_code=exc.response.status_code,
            detail=f"Proxy returned error for {target_service}: {exc.response.text}",
        ) from exc
    except httpx.RequestError as exc:
        logger.error("req_id=%s PROXY_NETWORK_ERROR err=%s", req_id, exc)
        raise HTTPException(
            status_code=502,
            detail=f"Failed to reach Service P: {exc}",
        ) from exc


@app.get("/call-b")
async def call_b(request: Request, item: str = "widget", quantity: int = 2):
    req_id = request.headers.get("x-request-id") or str(uuid.uuid4())
    logger.info("req_id=%s ENDPOINT /call-b item=%s quantity=%s", req_id, item, quantity)
    data = await call_via_proxy(
        request.app.state.http_client,
        "POST",
        "service-b",
        "process",
        request_id=req_id,
        json={"item": item, "quantity": quantity},
    )
    return {"initiated_by": "service-a", "request_id": req_id, "proxy_response": data}


@app.get("/workflow")
async def workflow(request: Request, item: str = "sensor", tag: str = "prod"):
    req_id = request.headers.get("x-request-id") or str(uuid.uuid4())
    logger.info("req_id=%s ENDPOINT /workflow item=%s tag=%s", req_id, item, tag)

    client = request.app.state.http_client
    b_result = await call_via_proxy(
        client,
        "POST",
        "service-b",
        "process",
        request_id=req_id,
        json={"item": item, "quantity": 1},
    )
    c_result = await call_via_proxy(
        client,
        "GET",
        "service-c",
        "enrich",
        request_id=req_id,
        params={"tag": tag},
    )
    return {
        "initiated_by": "service-a",
        "request_id": req_id,
        "step_1_service_b": b_result,
        "step_2_service_c": c_result,
    }


if __name__ == "__main__":
    logger.info("Starting Service A strictly on loopback http://%s:8001", LOOPBACK_HOST)
    uvicorn.run("main:app", host=LOOPBACK_HOST, port=8001, reload=True)