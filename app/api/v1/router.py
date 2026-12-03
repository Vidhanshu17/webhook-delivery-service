from fastapi import APIRouter

from app.api.v1 import dlq, endpoints, events

api_router = APIRouter()
api_router.include_router(endpoints.router)
api_router.include_router(events.router)
api_router.include_router(dlq.router)
