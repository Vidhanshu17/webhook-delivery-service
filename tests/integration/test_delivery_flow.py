from datetime import datetime, timedelta, timezone
from uuid import UUID

import httpx
import respx

from app.core.security import verify_signature
from app.db.models import EventStatus, WebhookEvent
from app.services.delivery_service import DeliveryService
from app.workers import tasks


def _register_endpoint(client, url="https://client.test/webhook", event_types=None):
    resp = client.post(
        "/api/v1/endpoints",
        json={"url": url, "event_types": event_types or ["payment.succeeded"]},
    )
    assert resp.status_code == 201
    return resp.json()


@respx.mock
def test_happy_path_hmac_signature_and_audit_log(client, db_session, enqueued_tasks):
    ep = _register_endpoint(client)
    route = respx.post("https://client.test/webhook").mock(
        return_value=httpx.Response(200, json={"ok": True})
    )

    ingest = client.post(
        "/api/v1/events",
        json={"event_type": "payment.succeeded", "payload": {"order_id": "ord_1", "amount": 999}},
    )
    assert ingest.status_code == 202
    event_id = ingest.json()["event_ids"][0]
    assert enqueued_tasks == [event_id]

    result = DeliveryService().deliver_event(db_session, UUID(event_id))
    assert result.action == "DELIVERED"
    assert route.called

    # Verify receiver-side HMAC-SHA256 signature and idempotency headers
    sent_req = route.calls[0].request
    assert sent_req.headers["X-Webhook-ID"] == event_id
    assert sent_req.headers["X-Webhook-Event"] == "payment.succeeded"
    assert verify_signature(
        sent_req.content,
        ep["signing_secret"],
        sent_req.headers["X-Webhook-Signature"],
    )

    ev_resp = client.get(f"/api/v1/events/{event_id}").json()
    assert ev_resp["status"] == "DELIVERED"
    assert ev_resp["attempt_count"] == 1

    attempts = client.get(f"/api/v1/events/{event_id}/attempts").json()
    assert len(attempts) == 1
    assert attempts[0]["http_status"] == 200
    assert attempts[0]["error_type"] is None


@respx.mock
def test_transient_503_retries_then_recovers(client, db_session):
    _register_endpoint(client)
    respx.post("https://client.test/webhook").mock(
        side_effect=[
            httpx.Response(503, text="temporarily unavailable"),
            httpx.Response(200, text="recovered"),
        ]
    )

    event_id = client.post(
        "/api/v1/events",
        json={"event_type": "payment.succeeded", "payload": {"order_id": "ord_2"}},
    ).json()["event_ids"][0]

    service = DeliveryService()

    r1 = service.deliver_event(db_session, UUID(event_id))
    assert r1.action == "RETRY"
    assert r1.retry_delay is not None and r1.retry_delay >= 1
    assert client.get(f"/api/v1/events/{event_id}").json()["status"] == "RETRYING"

    r2 = service.deliver_event(db_session, UUID(event_id))
    assert r2.action == "DELIVERED"
    assert client.get(f"/api/v1/events/{event_id}").json()["status"] == "DELIVERED"

    attempts = client.get(f"/api/v1/events/{event_id}/attempts").json()
    assert [a["http_status"] for a in attempts] == [503, 200]


@respx.mock
def test_429_respects_retry_after_header(client, db_session):
    _register_endpoint(client)
    respx.post("https://client.test/webhook").mock(
        return_value=httpx.Response(429, headers={"Retry-After": "42"}, text="rate limited")
    )

    event_id = client.post(
        "/api/v1/events",
        json={"event_type": "payment.succeeded", "payload": {"order_id": "ord_429"}},
    ).json()["event_ids"][0]

    result = DeliveryService().deliver_event(db_session, UUID(event_id))
    assert result.action == "RETRY"
    assert result.retry_delay == 42


@respx.mock
def test_permanent_404_routes_immediately_to_dlq(client, db_session):
    _register_endpoint(client)
    respx.post("https://client.test/webhook").mock(
        return_value=httpx.Response(404, text="not found")
    )

    event_id = client.post(
        "/api/v1/events",
        json={"event_type": "payment.succeeded", "payload": {"order_id": "ord_404"}},
    ).json()["event_ids"][0]

    result = DeliveryService().deliver_event(db_session, UUID(event_id))
    assert result.action == "DEAD_LETTER"

    ev = client.get(f"/api/v1/events/{event_id}").json()
    assert ev["status"] == "DEAD_LETTER"
    assert ev["attempt_count"] == 1

    dlq_ids = [item["id"] for item in client.get("/api/v1/dlq").json()]
    assert event_id in dlq_ids


@respx.mock
def test_exhausted_retries_dlq_and_manual_replay(client, db_session, enqueued_tasks):
    _register_endpoint(client)
    route = respx.post("https://client.test/webhook").mock(
        return_value=httpx.Response(503, text="down")
    )

    event_id = client.post(
        "/api/v1/events",
        json={"event_type": "payment.succeeded", "payload": {"order_id": "ord_dlq"}},
    ).json()["event_ids"][0]

    service = DeliveryService()
    for _ in range(4):
        assert service.deliver_event(db_session, UUID(event_id)).action == "RETRY"
    assert service.deliver_event(db_session, UUID(event_id)).action == "DEAD_LETTER"

    # Trigger manual replay
    enqueued_tasks.clear()
    replay = client.post(f"/api/v1/dlq/{event_id}/replay")
    assert replay.status_code == 202
    assert replay.json()["replayed_count"] == 1
    assert enqueued_tasks == [event_id]

    # Recover client endpoint and execute replayed delivery
    route.mock(return_value=httpx.Response(200, text="ok"))
    assert service.deliver_event(db_session, UUID(event_id)).action == "DELIVERED"

    # Audit log keeps all 5 failures plus the 6th replayed success
    attempts = client.get(f"/api/v1/events/{event_id}/attempts").json()
    assert len(attempts) == 6
    assert attempts[-1]["http_status"] == 200


@respx.mock
def test_bulk_dlq_replay(client, db_session, enqueued_tasks):
    ep = _register_endpoint(client)
    respx.post("https://client.test/webhook").mock(return_value=httpx.Response(404))

    ids = []
    for i in range(2):
        ev_id = client.post(
            "/api/v1/events",
            json={"event_type": "payment.succeeded", "payload": {"idx": i}},
        ).json()["event_ids"][0]
        DeliveryService().deliver_event(db_session, UUID(ev_id))
        ids.append(ev_id)

    enqueued_tasks.clear()
    bulk = client.post("/api/v1/dlq/replay-bulk", json={"endpoint_id": ep["id"]})
    assert bulk.status_code == 202
    assert bulk.json()["replayed_count"] == 2
    assert set(enqueued_tasks) == set(ids)


def test_outbox_sweeper_recovers_stale_pending_event(
    client, db_session, session_factory, monkeypatch
):
    _register_endpoint(client)
    event_id = client.post(
        "/api/v1/events",
        json={"event_type": "payment.succeeded", "payload": {"order_id": "ord_stale"}},
    ).json()["event_ids"][0]

    # Backdate event to simulate a Redis crash right after PostgreSQL commit
    ev = db_session.get(WebhookEvent, UUID(event_id))
    ev.updated_at = datetime.now(timezone.utc) - timedelta(seconds=120)
    db_session.commit()

    recovered = []
    monkeypatch.setattr(tasks, "SessionLocal", session_factory)
    monkeypatch.setattr(tasks.deliver_webhook_task, "delay", lambda eid: recovered.append(eid))

    count = tasks.sweep_stale_events_task()
    assert count == 1
    assert recovered == [event_id]
