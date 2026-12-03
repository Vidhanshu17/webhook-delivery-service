import os

os.environ["ALLOW_PRIVATE_IPS"] = "true"

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.deps import get_db
from app.api.v1 import dlq as dlq_router
from app.api.v1 import events as events_router
from app.config import get_settings
from app.db.base import Base
from app.main import app


@pytest.fixture
def engine():
    get_settings.cache_clear()
    eng = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=eng)
    yield eng
    Base.metadata.drop_all(bind=eng)
    eng.dispose()


@pytest.fixture
def session_factory(engine):
    return sessionmaker(autocommit=False, autoflush=False, bind=engine)


@pytest.fixture
def db_session(session_factory):
    db = session_factory()
    try:
        yield db
    finally:
        db.close()


@pytest.fixture
def enqueued_tasks():
    return []


@pytest.fixture
def client(session_factory, enqueued_tasks, monkeypatch):
    def override_get_db():
        db = session_factory()
        try:
            yield db
        finally:
            db.close()

    def fake_delay(event_id: str):
        enqueued_tasks.append(event_id)

    app.dependency_overrides[get_db] = override_get_db
    monkeypatch.setattr(events_router.deliver_webhook_task, "delay", fake_delay)
    monkeypatch.setattr(dlq_router.deliver_webhook_task, "delay", fake_delay)

    with TestClient(app) as test_client:
        yield test_client

    app.dependency_overrides.clear()
