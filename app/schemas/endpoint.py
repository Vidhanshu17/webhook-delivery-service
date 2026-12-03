from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, Field, HttpUrl


class EndpointCreate(BaseModel):
    url: HttpUrl
    event_types: list[str] = Field(
        min_length=1,
        examples=[["payment.succeeded", "invoice.paid"]],
    )


class EndpointUpdate(BaseModel):
    url: HttpUrl | None = None
    event_types: list[str] | None = Field(default=None, min_length=1)
    is_active: bool | None = None


class EndpointCreatedResponse(BaseModel):
    id: UUID
    url: str
    signing_secret: str
    event_types: list[str]
    is_active: bool
    created_at: datetime

    model_config = {"from_attributes": True}


class EndpointResponse(BaseModel):
    id: UUID
    url: str
    event_types: list[str]
    is_active: bool
    created_at: datetime

    model_config = {"from_attributes": True}
