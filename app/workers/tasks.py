from datetime import datetime, timedelta, timezone
import logging
from uuid import UUID

from sqlalchemy import and_, or_, select

from app.config import get_settings
from app.db.models import EventStatus, WebhookEvent
from app.db.session import SessionLocal
from app.services.delivery_service import DeliveryService
from app.workers.celery_app import celery_app

logger = logging.getLogger(__name__)


@celery_app.task(bind=True, max_retries=None, name="app.workers.tasks.deliver_webhook_task")
def deliver_webhook_task(self, event_id: str) -> str:
    db = SessionLocal()
    try:
        service = DeliveryService()
        result = service.deliver_event(db, UUID(event_id))
    finally:
        db.close()

    if result.action == "RETRY" and result.retry_delay is not None:
        logger.warning(
            "Event %s failed transiently; scheduling retry in %ss",
            event_id,
            result.retry_delay,
        )
        raise self.retry(countdown=result.retry_delay)

    return result.action


@celery_app.task(name="app.workers.tasks.sweep_stale_events_task")
def sweep_stale_events_task() -> int:
    """Outbox sweeper: re-enqueues stale PENDING and overdue RETRYING events."""
    settings = get_settings()
    now = datetime.now(timezone.utc)
    stale_cutoff = now - timedelta(seconds=settings.stale_pending_seconds)
    overdue_cutoff = now - timedelta(seconds=30)

    db = SessionLocal()
    try:
        stale_ids = db.scalars(
            select(WebhookEvent.id)
            .where(
                or_(
                    and_(
                        WebhookEvent.status == EventStatus.PENDING,
                        WebhookEvent.updated_at < stale_cutoff,
                    ),
                    and_(
                        WebhookEvent.status == EventStatus.RETRYING,
                        WebhookEvent.next_retry_at.is_not(None),
                        WebhookEvent.next_retry_at < overdue_cutoff,
                    ),
                )
            )
            .limit(200)
        ).all()
    finally:
        db.close()

    for event_id in stale_ids:
        deliver_webhook_task.delay(str(event_id))

    if stale_ids:
        logger.info("Outbox sweeper re-enqueued %d stale/overdue events", len(stale_ids))
    return len(stale_ids)
