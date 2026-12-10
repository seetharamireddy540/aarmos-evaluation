import logging
import sys
import uuid
from fastapi import FastAPI, Header, HTTPException, Request
import uvicorn

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s",
    stream=sys.stdout,
    force=True,
)
logger = logging.getLogger("service-c")

app = FastAPI(title="Service C (Enrichment Target)")


def verify_proxy(req_id: str, x_forwarded_by: str | None) -> None:
    if x_forwarded_by != "service-p":
        logger.warning(
            "req_id=%s BLOCKED_DIRECT_CALL x_forwarded_by=%s",
            req_id,
            x_forwarded_by,
        )
        raise HTTPException(
            status_code=403,
            detail="Direct access forbidden; route requests through Service P",
        )


@app.get("/health")
def health(
    request: Request,
    x_forwarded_by: str | None = Header(default=None),
    x_request_id: str | None = Header(default=None),
):
    req_id = x_request_id or str(uuid.uuid4())
    verify_proxy(req_id, x_forwarded_by)
    logger.info(
        "req_id=%s INCOMING GET %s via=%s",
        req_id,
        request.url.path,
        x_forwarded_by,
    )
    response = {
        "service": "service-c",
        "status": "ok",
        "request_id": req_id,
        "via": x_forwarded_by,
    }
    logger.info("req_id=%s OUTGOING response=%s", req_id, response)
    return response


@app.get("/enrich")
def enrich_data(
    request: Request,
    tag: str = "default",
    x_forwarded_by: str | None = Header(default=None),
    x_request_id: str | None = Header(default=None),
):
    req_id = x_request_id or str(uuid.uuid4())
    verify_proxy(req_id, x_forwarded_by)
    logger.info(
        "req_id=%s INCOMING GET %s via=%s query=%s",
        req_id,
        request.url.path,
        x_forwarded_by,
        dict(request.query_params),
    )
    response = {
        "handled_by": "service-c",
        "request_id": req_id,
        "enriched_tag": f"tag:{tag}:verified",
        "via": x_forwarded_by,
    }
    logger.info("req_id=%s OUTGOING response=%s", req_id, response)
    return response

if __name__ == "__main__":
    logger.info("Starting Service C strictly on loopback http://127.0.0.1:8003")
    uvicorn.run("main:app", host="127.0.0.1", port=8003, reload=True)