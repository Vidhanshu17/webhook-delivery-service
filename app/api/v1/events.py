import logging
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.config import get_settings
from app.db.models import DeliveryAttempt, Endpoint, EventStatus, WebhookEvent
from app.schemas.event import (
    DeliveryAttemptResponse,
    EventIngestRequest,
    EventIngestResponse,
    EventResponse,
)
from app.workers.tasks import deliver_webhook_task

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/events", tags=["Events"])


@router.post("", response_model=EventIngestResponse, status_code=status.HTTP_202_ACCEPTED)
def ingest_event(body: EventIngestRequest, db: Session = Depends(get_db)):
    settings = get_settings()
    active_endpoints = db.scalars(select(Endpoint).where(Endpoint.is_active.is_(True))).all()
    matching = [
        ep
        for ep in active_endpoints
        if body.event_type in ep.event_types or "*" in ep.event_types
    ]

    if not matching:
        return EventIngestResponse(accepted_count=0, event_ids=[])

    created_events: list[WebhookEvent] = []
    for ep in matching:
        event = WebhookEvent(
            endpoint_id=ep.id,
            event_type=body.event_type,
            payload=body.payload,
            status=EventStatus.PENDING,
            max_attempts=settings.default_max_attempts,
        )
        db.add(event)
        created_events.append(event)

    # Persist before enqueueing so outbox sweeper guarantees zero dropped events
    db.commit()

    event_ids = [ev.id for ev in created_events]
    for ev_id in event_ids:
        try:
            deliver_webhook_task.delay(str(ev_id))
        except Exception as exc:
            logger.error(
                "Redis enqueue failed for event %s; outbox sweeper will recover: %s",
                ev_id,
                exc,
            )

    return EventIngestResponse(accepted_count=len(event_ids), event_ids=event_ids)


@router.get("", response_model=list[EventResponse])
def list_events(
    event_status: EventStatus | None = Query(default=None, alias="status"),
    endpoint_id: UUID | None = None,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
):
    stmt = select(WebhookEvent).order_by(WebhookEvent.created_at.desc())
    if event_status is not None:
        stmt = stmt.where(WebhookEvent.status == event_status)
    if endpoint_id is not None:
        stmt = stmt.where(WebhookEvent.endpoint_id == endpoint_id)
    return db.scalars(stmt.offset(offset).limit(limit)).all()


@router.get("/{event_id}", response_model=EventResponse)
def get_event(event_id: UUID, db: Session = Depends(get_db)):
    event = db.get(WebhookEvent, event_id)
    if not event:
        raise HTTPException(status_code=404, detail="Event not found")
    return event


@router.get("/{event_id}/attempts", response_model=list[DeliveryAttemptResponse])
def get_event_attempts(event_id: UUID, db: Session = Depends(get_db)):
    event = db.get(WebhookEvent, event_id)
    if not event:
        raise HTTPException(status_code=404, detail="Event not found")
    return db.scalars(
        select(DeliveryAttempt)
        .where(DeliveryAttempt.event_id == event_id)
        .order_by(DeliveryAttempt.attempt_number.asc())
    ).all()
