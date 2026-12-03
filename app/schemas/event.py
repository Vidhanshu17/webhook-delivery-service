from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, Field

from app.db.models import EventStatus


class EventIngestRequest(BaseModel):
    event_type: str = Field(min_length=1, max_length=128, examples=["payment.succeeded"])
    payload: dict[str, Any] = Field(examples=[{"order_id": "ord_123", "amount": 4999}])


class EventIngestResponse(BaseModel):
    accepted_count: int
    event_ids: list[UUID]


class EventResponse(BaseModel):
    id: UUID
    endpoint_id: UUID
    event_type: str
    payload: dict[str, Any]
    status: EventStatus
    attempt_count: int
    max_attempts: int
    next_retry_at: datetime | None
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class DeliveryAttemptResponse(BaseModel):
    id: UUID
    event_id: UUID
    attempt_number: int
    http_status: int | None
    latency_ms: int
    response_body_snippet: str | None
    error_type: str | None
    created_at: datetime

    model_config = {"from_attributes": True}
