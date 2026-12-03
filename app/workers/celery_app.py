from celery import Celery

from app.config import get_settings

settings = get_settings()

celery_app = Celery(
    "webhook_engine",
    broker=settings.redis_url,
    backend=settings.redis_url,
    include=["app.workers.tasks"],
)

celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    timezone="UTC",
    enable_utc=True,
    broker_connection_retry_on_startup=True,
    # Reliability settings: prevent losing in-flight jobs or worker starvation
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    # Outbox sweeper runs every 60s via Celery Beat
    beat_schedule={
        "sweep-stale-events-every-60s": {
            "task": "app.workers.tasks.sweep_stale_events_task",
            "schedule": 60.0,
        }
    },
)
