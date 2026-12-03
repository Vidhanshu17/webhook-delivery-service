from uuid import UUID

from pydantic import BaseModel, Field


class ReplayResponse(BaseModel):
    replayed_count: int
    event_ids: list[UUID]


class BulkReplayRequest(BaseModel):
    endpoint_id: UUID | None = None
    event_type: str | None = None
    limit: int = Field(default=100, ge=1, le=500)
