import asyncio
import hashlib
import hmac
import time
from fastapi import FastAPI, HTTPException, Request, Response
from pydantic import BaseModel

app = FastAPI(title="Chaos Webhook Mock Receiver")

STATE = {
    "mode": "ok",            # "ok" | "fail_503" | "fail_404" | "slow"
    "delay_seconds": 12.0,
    "signing_secret": None,  # Optional: if set, enforces HMAC-SHA256 verification
    "received_ids": set(),
    "total_requests": 0,
    "rejected_signatures": 0,
}


class ChaosConfig(BaseModel):
    mode: str | None = None
    delay_seconds: float | None = None
    signing_secret: str | None = None


def verify_hmac(raw_body: bytes, secret: str, sig_header: str) -> bool:
    try:
        parts = dict(item.split("=", 1) for item in sig_header.split(","))
        ts = int(parts["t"])
        received_sig = parts["v1"]
    except (ValueError, KeyError):
        return False

    if abs(int(time.time()) - ts) > 300:
        return False

    signed_content = f"{ts}.".encode("utf-8") + raw_body
    expected_sig = hmac.new(
        secret.encode("utf-8"), signed_content, hashlib.sha256
    ).hexdigest()
    return hmac.compare_digest(received_sig, expected_sig)


@app.post("/chaos")
def update_chaos(cfg: ChaosConfig):
    if cfg.mode is not None:
        if cfg.mode not in {"ok", "fail_503", "fail_404", "slow"}:
            raise HTTPException(status_code=400, detail="Invalid mode")
        STATE["mode"] = cfg.mode
    if cfg.delay_seconds is not None:
        STATE["delay_seconds"] = cfg.delay_seconds
    if cfg.signing_secret is not None:
        STATE["signing_secret"] = cfg.signing_secret
    return {
        "mode": STATE["mode"],
        "delay_seconds": STATE["delay_seconds"],
        "secret_configured": STATE["signing_secret"] is not None,
    }


@app.post("/reset")
def reset_stats():
    STATE["received_ids"].clear()
    STATE["total_requests"] = 0
    STATE["rejected_signatures"] = 0
    return {"status": "reset"}


@app.get("/stats")
def get_stats():
    return {
        "mode": STATE["mode"],
        "unique_verified_events": len(STATE["received_ids"]),
        "total_requests": STATE["total_requests"],
        "rejected_signatures": STATE["rejected_signatures"],
    }


@app.post("/webhook")
async def receive_webhook(request: Request):
    STATE["total_requests"] += 1
    mode = STATE["mode"]

    if mode == "fail_503":
        return Response(content="Service temporarily unavailable", status_code=503)
    if mode == "fail_404":
        return Response(content="Endpoint removed", status_code=404)
    if mode == "slow":
        await asyncio.sleep(STATE["delay_seconds"])
        return {"status": "delayed_ok"}

    raw_body = await request.body()
    secret = STATE["signing_secret"]
    if secret:
        sig_header = request.headers.get("X-Webhook-Signature", "")
        if not verify_hmac(raw_body, secret, sig_header):
            STATE["rejected_signatures"] += 1
            return Response(content="Invalid HMAC signature", status_code=401)

    webhook_id = request.headers.get("X-Webhook-ID")
    if webhook_id:
        STATE["received_ids"].add(webhook_id)

    return {"received": True, "webhook_id": webhook_id}
