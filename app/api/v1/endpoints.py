from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.config import get_settings
from app.core.security import generate_signing_secret
from app.core.ssrf import validate_webhook_url
from app.db.models import Endpoint
from app.schemas.endpoint import (
    EndpointCreate,
    EndpointCreatedResponse,
    EndpointResponse,
    EndpointUpdate,
)

router = APIRouter(prefix="/endpoints", tags=["Endpoints"])


@router.post("", response_model=EndpointCreatedResponse, status_code=status.HTTP_201_CREATED)
def create_endpoint(body: EndpointCreate, db: Session = Depends(get_db)):
    settings = get_settings()
    try:
        validate_webhook_url(str(body.url), allow_private_ips=settings.allow_private_ips)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    endpoint = Endpoint(
        url=str(body.url),
        signing_secret=generate_signing_secret(),
        event_types=body.event_types,
    )
    db.add(endpoint)
    db.commit()
    db.refresh(endpoint)
    return endpoint


@router.get("", response_model=list[EndpointResponse])
def list_endpoints(db: Session = Depends(get_db)):
    return db.scalars(select(Endpoint).order_by(Endpoint.created_at.desc())).all()


@router.get("/{endpoint_id}", response_model=EndpointResponse)
def get_endpoint(endpoint_id: UUID, db: Session = Depends(get_db)):
    endpoint = db.get(Endpoint, endpoint_id)
    if not endpoint:
        raise HTTPException(status_code=404, detail="Endpoint not found")
    return endpoint


@router.patch("/{endpoint_id}", response_model=EndpointResponse)
def update_endpoint(endpoint_id: UUID, body: EndpointUpdate, db: Session = Depends(get_db)):
    endpoint = db.get(Endpoint, endpoint_id)
    if not endpoint:
        raise HTTPException(status_code=404, detail="Endpoint not found")

    if body.url is not None:
        settings = get_settings()
        try:
            validate_webhook_url(str(body.url), allow_private_ips=settings.allow_private_ips)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        endpoint.url = str(body.url)

    if body.event_types is not None:
        endpoint.event_types = body.event_types
    if body.is_active is not None:
        endpoint.is_active = body.is_active

    db.commit()
    db.refresh(endpoint)
    return endpoint


@router.delete("/{endpoint_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_endpoint(endpoint_id: UUID, db: Session = Depends(get_db)):
    endpoint = db.get(Endpoint, endpoint_id)
    if not endpoint:
        raise HTTPException(status_code=404, detail="Endpoint not found")
    db.delete(endpoint)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
