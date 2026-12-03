import redis
from fastapi import APIRouter, Depends, status
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.config import get_settings

router = APIRouter(tags=["Health"])


@router.get("/health/live")
def liveness_check():
    return {"status": "alive"}


@router.get("/health")
def readiness_check(db: Session = Depends(get_db)):
    settings = get_settings()
    checks = {"postgres": "ok", "redis": "ok"}
    healthy = True

    try:
        db.execute(text("SELECT 1"))
    except Exception:
        checks["postgres"] = "error"
        healthy = False

    redis_client = None
    try:
        redis_client = redis.from_url(
            settings.redis_url,
            socket_connect_timeout=2,
            socket_timeout=2,
        )
        redis_client.ping()
    except Exception:
        checks["redis"] = "error"
        healthy = False
    finally:
        if redis_client is not None:
            redis_client.close()

    code = status.HTTP_200_OK if healthy else status.HTTP_503_SERVICE_UNAVAILABLE
    return JSONResponse(
        status_code=code,
        content={"status": "ok" if healthy else "degraded", "checks": checks},
    )
