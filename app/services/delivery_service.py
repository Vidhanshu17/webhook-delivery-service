from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import time
from uuid import UUID

import httpx
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.core.backoff import compute_backoff_seconds
from app.core.security import canonicalize_payload, sign_payload
from app.core.ssrf import validate_webhook_url
from app.db.models import DeliveryAttempt, Endpoint, EventStatus, WebhookEvent

PERMANENT_HTTP_FAILURES = {400, 401, 403, 404, 405, 410, 422}


@dataclass
class DeliveryResult:
    action: str  # "DELIVERED", "RETRY", "DEAD_LETTER", "SKIP"
    retry_delay: int | None = None


class DeliveryService:
    def __init__(self, http_client: httpx.Client | None = None):
        self.settings = get_settings()
        self._http_client = http_client

    def deliver_event(self, db: Session, event_id: UUID) -> DeliveryResult:
        event = db.get(WebhookEvent, event_id)
        if not event:
            return DeliveryResult(action="SKIP")

        # Idempotency guard: never redeliver an already-succeeded event
        if event.status == EventStatus.DELIVERED:
            return DeliveryResult(action="SKIP")

        endpoint = db.get(Endpoint, event.endpoint_id)
        if not endpoint or not endpoint.is_active:
            event.status = EventStatus.DEAD_LETTER
            db.commit()
            return DeliveryResult(action="DEAD_LETTER")

        # Defense in depth: re-check SSRF right before sending outbound HTTP
        try:
            validate_webhook_url(endpoint.url, allow_private_ips=self.settings.allow_private_ips)
        except ValueError as exc:
            self._record_attempt(
                db,
                event,
                http_status=None,
                latency_ms=0,
                error_type="SSRF_BLOCKED",
                snippet=str(exc)[:1000],
            )
            event.status = EventStatus.DEAD_LETTER
            db.commit()
            return DeliveryResult(action="DEAD_LETTER")

        raw_body = canonicalize_payload(event.payload)
        ts, sig_header = sign_payload(raw_body, endpoint.signing_secret)
        headers = {
            "Content-Type": "application/json",
            "User-Agent": "WebhookEngine/1.0",
            "X-Webhook-ID": str(event.id),
            "X-Webhook-Event": event.event_type,
            "X-Webhook-Timestamp": str(ts),
            "X-Webhook-Signature": sig_header,
        }

        http_status: int | None = None
        snippet: str | None = None
        error_type: str | None = None
        retry_after: str | None = None

        start = time.perf_counter()
        try:
            response = self._send_post(endpoint.url, raw_body, headers)
            http_status = response.status_code
            snippet = response.text[:1000] if response.text else None
            retry_after = response.headers.get("Retry-After")
            if http_status >= 500:
                error_type = "HTTP_5XX"
            elif http_status >= 400:
                error_type = f"HTTP_{http_status}"
        except httpx.TimeoutException as exc:
            error_type = "TIMEOUT"
            snippet = str(exc)[:1000]
        except httpx.RequestError as exc:
            error_type = "CONNECTION_ERROR"
            snippet = str(exc)[:1000]

        latency_ms = int((time.perf_counter() - start) * 1000)

        event.attempt_count += 1
        self._record_attempt(
            db,
            event,
            http_status=http_status,
            latency_ms=latency_ms,
            error_type=error_type,
            snippet=snippet,
        )

        # 1. Success (2xx)
        if http_status is not None and 200 <= http_status < 300:
            event.status = EventStatus.DELIVERED
            event.next_retry_at = None
            db.commit()
            return DeliveryResult(action="DELIVERED")

        # 2. Permanent 4xx error -> immediate DLQ
        if http_status in PERMANENT_HTTP_FAILURES:
            event.status = EventStatus.DEAD_LETTER
            event.next_retry_at = None
            db.commit()
            return DeliveryResult(action="DEAD_LETTER")

        # 3. Transient failure -> exponential backoff with jitter if retries remain
        if event.attempt_count < event.max_attempts:
            delay = compute_backoff_seconds(
                attempt_number=event.attempt_count,
                base_seconds=self.settings.backoff_base_seconds,
                max_seconds=self.settings.backoff_max_seconds,
                retry_after_header=retry_after,
            )
            event.status = EventStatus.RETRYING
            event.next_retry_at = datetime.now(timezone.utc) + timedelta(seconds=delay)
            db.commit()
            return DeliveryResult(action="RETRY", retry_delay=delay)

        # 4. Exhausted all attempts -> DLQ
        event.status = EventStatus.DEAD_LETTER
        event.next_retry_at = None
        db.commit()
        return DeliveryResult(action="DEAD_LETTER")

    def _send_post(self, url: str, content: bytes, headers: dict[str, str]) -> httpx.Response:
        timeout = httpx.Timeout(
            connect=3.0,
            read=self.settings.http_timeout_seconds,
            write=3.0,
            pool=2.0,
        )
        if self._http_client is not None:
            return self._http_client.post(url, content=content, headers=headers, timeout=timeout)
        with httpx.Client(timeout=timeout, follow_redirects=False) as client:
            return client.post(url, content=content, headers=headers)

    def _record_attempt(
        self,
        db: Session,
        event: WebhookEvent,
        http_status: int | None,
        latency_ms: int,
        error_type: str | None,
        snippet: str | None,
    ) -> None:
        last_num = db.scalar(
            select(func.coalesce(func.max(DeliveryAttempt.attempt_number), 0)).where(
                DeliveryAttempt.event_id == event.id
            )
        )
        attempt = DeliveryAttempt(
            event_id=event.id,
            attempt_number=(last_num or 0) + 1,
            http_status=http_status,
            latency_ms=latency_ms,
            response_body_snippet=snippet,
            error_type=error_type,
        )
        db.add(attempt)
