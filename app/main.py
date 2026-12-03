from fastapi import FastAPI

from app.api.v1 import health
from app.api.v1.router import api_router

app = FastAPI(
    title="Fault-Tolerant Webhook Delivery Service",
    version="1.0.0",
    description="Asynchronous webhook ingestion, HMAC signing, exponential backoff retries, and DLQ replay.",
)

app.include_router(health.router)
app.include_router(api_router, prefix="/api/v1")
