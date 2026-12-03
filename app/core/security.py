import hashlib
import hmac
import json
import secrets
import time


def generate_signing_secret() -> str:
    return f"whsec_{secrets.token_hex(32)}"


def canonicalize_payload(payload: dict) -> bytes:
    return json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")


def sign_payload(raw_body: bytes, secret: str, timestamp: int | None = None) -> tuple[int, str]:
    ts = timestamp if timestamp is not None else int(time.time())
    signed_content = f"{ts}.".encode("utf-8") + raw_body
    digest = hmac.new(secret.encode("utf-8"), signed_content, hashlib.sha256).hexdigest()
    return ts, f"t={ts},v1={digest}"


def verify_signature(
    raw_body: bytes,
    secret: str,
    signature_header: str,
    tolerance_seconds: int = 300,
    now: int | None = None,
) -> bool:
    try:
        parts = dict(item.split("=", 1) for item in signature_header.split(","))
        ts = int(parts["t"])
        received_sig = parts["v1"]
    except (ValueError, KeyError):
        return False

    current_ts = now if now is not None else int(time.time())
    if abs(current_ts - ts) > tolerance_seconds:
        return False

    _, expected_header = sign_payload(raw_body, secret, timestamp=ts)
    expected_sig = expected_header.split("v1=")[1]
    return hmac.compare_digest(received_sig, expected_sig)
