"""Local FastAPI app for signed Build 2 webhook intake."""

from __future__ import annotations

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from wardline.webhook import SIGNATURE_HEADER, TIMESTAMP_HEADER, WebhookError, accept_event

app = FastAPI(title="Wardline Build 2 webhook intake")


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "service": "wardline-webhook"}


@app.post("/webhooks/build2")
async def intake(request: Request) -> JSONResponse:
    body = await request.body()
    try:
        result = accept_event(
            body,
            request.headers.get(SIGNATURE_HEADER, ""),
            request.headers.get(TIMESTAMP_HEADER, ""),
        )
    except WebhookError as exc:
        return JSONResponse({"result": "rejected", "reason": exc.reason}, status_code=exc.status_code)
    return JSONResponse(
        {
            "result": result["result"],
            "idempotency_key": result["idempotency_key"],
            "event_type": result["event_type"],
            "routed_count": len(result["routed"]),
            "suppressed_count": len(result["suppressed"]),
            "routed": result["routed"],
            "suppressed": result["suppressed"],
        }
    )
