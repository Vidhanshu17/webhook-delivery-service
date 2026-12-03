import logging
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.db.models import EventStatus, WebhookEvent
from app.schemas.dlq import BulkReplayRequest, ReplayResponse
from app.schemas.event import EventResponse
from app.workers.tasks import deliver_webhook_task

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/dlq", tags=["Dead Letter Queue"])


@router.get("", response_model=list[EventResponse])
def list_dlq_events(
    endpoint_id: UUID | None = None,
    event_type: str | None = None,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
):
    stmt = (
        select(WebhookEvent)
        .where(WebhookEvent.status == EventStatus.DEAD_LETTER)
        .order_by(WebhookEvent.updated_at.desc())
    )
    if endpoint_id is not None:
        stmt = stmt.where(WebhookEvent.endpoint_id == endpoint_id)
    if event_type is not None:
        stmt = stmt.where(WebhookEvent.event_type == event_type)
    return db.scalars(stmt.offset(offset).limit(limit)).all()


@router.post(
    "/{event_id}/replay",
    response_model=ReplayResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
def replay_single_event(event_id: UUID, db: Session = Depends(get_db)):
    event = db.get(WebhookEvent, event_id)
    if not event:
        raise HTTPException(status_code=404, detail="Event not found")
    if event.status != EventStatus.DEAD_LETTER:
        raise HTTPException(
            status_code=400,
            detail=f"Only DEAD_LETTER events can be replayed (current status: {event.status.value})",
        )

    event.status = EventStatus.PENDING
    event.attempt_count = 0
    event.next_retry_at = None
    db.commit()

    try:
        deliver_webhook_task.delay(str(event.id))
    except Exception as exc:
        logger.error("Redis enqueue failed on replay for %s: %s", event.id, exc)

    return ReplayResponse(replayed_count=1, event_ids=[event.id])


@router.post(
    "/replay-bulk",
    response_model=ReplayResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
def replay_bulk_events(body: BulkReplayRequest, db: Session = Depends(get_db)):
    stmt = (
        select(WebhookEvent)
        .where(WebhookEvent.status == EventStatus.DEAD_LETTER)
        .order_by(WebhookEvent.created_at.asc())
        .limit(body.limit)
    )
    if body.endpoint_id is not None:
        stmt = stmt.where(WebhookEvent.endpoint_id == body.endpoint_id)
    if body.event_type is not None:
        stmt = stmt.where(WebhookEvent.event_type == body.event_type)

    events = db.scalars(stmt).all()
    if not events:
        return ReplayResponse(replayed_count=0, event_ids=[])

    event_ids: list[UUID] = []
    for event in events:
        event.status = EventStatus.PENDING
        event.attempt_count = 0
        event.next_retry_at = None
        event_ids.append(event.id)

    db.commit()

    for ev_id in event_ids:
        try:
            deliver_webhook_task.delay(str(ev_id))
        except Exception as exc:
            logger.error("Redis enqueue failed on bulk replay for %s: %s", ev_id, exc)

    return ReplayResponse(replayed_count=len(event_ids), event_ids=event_ids)
