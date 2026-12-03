from app.core.security import (
    canonicalize_payload,
    generate_signing_secret,
    sign_payload,
    verify_signature,
)


def test_generate_signing_secret_format():
    secret = generate_signing_secret()
    assert secret.startswith("whsec_")
    assert len(secret) == 70  # "whsec_" (6) + 64 hex chars


def test_canonicalize_payload_is_key_order_independent():
    a = canonicalize_payload({"b": 2, "a": 1})
    b = canonicalize_payload({"a": 1, "b": 2})
    assert a == b == b'{"a":1,"b":2}'


def test_sign_and_verify_valid_signature():
    secret = generate_signing_secret()
    body = canonicalize_payload({"event": "payment.succeeded", "amount": 500})
    ts, header = sign_payload(body, secret, timestamp=1700000000)

    assert ts == 1700000000
    assert verify_signature(body, secret, header, now=1700000100) is True


def test_verify_rejects_tampered_payload():
    secret = generate_signing_secret()
    body = canonicalize_payload({"amount": 500})
    _, header = sign_payload(body, secret, timestamp=1700000000)

    tampered = canonicalize_payload({"amount": 999999})
    assert verify_signature(tampered, secret, header, now=1700000010) is False


def test_verify_rejects_wrong_secret():
    body = canonicalize_payload({"amount": 500})
    _, header = sign_payload(body, "whsec_correct", timestamp=1700000000)

    assert verify_signature(body, "whsec_wrong", header, now=1700000010) is False


def test_verify_rejects_expired_timestamp():
    secret = generate_signing_secret()
    body = canonicalize_payload({"amount": 500})
    _, header = sign_payload(body, secret, timestamp=1700000000)

    # 301 seconds later exceeds default 300s replay window
    assert verify_signature(body, secret, header, now=1700000301) is False


def test_verify_rejects_malformed_header():
    assert verify_signature(b"{}", "whsec_abc", "invalid-header") is False
