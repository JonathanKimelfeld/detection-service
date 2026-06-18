import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from unittest.mock import AsyncMock

from app.db.models import Base
from app.db.session import get_db
from app.dependencies.auth import require_api_key
from app.main import app
from app.services.base_classifier import ClassificationResult

TEST_DB_URL = "sqlite:///:memory:"

# StaticPool forces a single connection so all sessions share the same
# in-memory database — without it, concurrent sessions see different DBs.
engine = create_engine(
    TEST_DB_URL,
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


def override_get_db():
    db = TestingSessionLocal()
    try:
        yield db
    finally:
        db.close()


TEST_API_KEY = "test-secret-key-abc123"


def make_llm_mock(topics: list[str]):
    """Returns a mock that makes LLMClassifier.classify return the given topics."""
    result = ClassificationResult(
        detected_topics=topics,
        model_used="llm",
        latency_ms=10,
        cache_hit=False,
    )
    return AsyncMock(return_value=result)


@pytest.fixture(scope="function")
def client(monkeypatch):
    import app.db.session as db_session

    # Redirect the module-level engine and SessionLocal so that:
    # - init_db() in lifespan writes to the in-memory DB
    # - audit background tasks (which call SessionLocal() directly) also
    #   write to the in-memory DB, not detection.db
    monkeypatch.setattr(db_session, "engine", engine)
    monkeypatch.setattr(db_session, "SessionLocal", TestingSessionLocal)

    # Replace write_audit_async with a version that writes inline (no
    # run_in_executor thread hop), so audit records are visible by the
    # time the next request arrives and drains the event loop task queue.
    async def _fake_write_audit(
        request_id, endpoint, prompt, policy_id, result, status="success"
    ):
        from app.services.audit import write_audit

        db = TestingSessionLocal()
        try:
            write_audit(request_id, endpoint, prompt, policy_id, result, db, status)
        finally:
            db.close()

    monkeypatch.setattr(
        "app.services.classification_flow.write_audit_async", _fake_write_audit
    )

    Base.metadata.create_all(bind=engine)
    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[require_api_key] = lambda: None

    with TestClient(app) as c:
        yield c

    Base.metadata.drop_all(bind=engine)
    app.dependency_overrides.clear()


@pytest.fixture(scope="function")
def auth_client(monkeypatch):
    """Test client with auth enforced — require_api_key is NOT bypassed.
    Use TEST_API_KEY in the X-API-Key header to authenticate requests."""
    import app.db.session as db_session
    import app.config as app_config

    monkeypatch.setattr(db_session, "engine", engine)
    monkeypatch.setattr(db_session, "SessionLocal", TestingSessionLocal)
    monkeypatch.setattr(app_config, "API_KEY", TEST_API_KEY)

    async def _fake_write_audit(
        request_id, endpoint, prompt, policy_id, result, status="success"
    ):
        from app.services.audit import write_audit
        db = TestingSessionLocal()
        try:
            write_audit(request_id, endpoint, prompt, policy_id, result, db, status)
        finally:
            db.close()

    monkeypatch.setattr(
        "app.services.classification_flow.write_audit_async", _fake_write_audit
    )

    Base.metadata.create_all(bind=engine)
    app.dependency_overrides[get_db] = override_get_db

    with TestClient(app) as c:
        yield c

    Base.metadata.drop_all(bind=engine)
    app.dependency_overrides.clear()


@pytest.fixture(scope="function")
def policy(client):
    resp = client.post(
        "/policies",
        json={
            "id": "pol_test",
            "enabled_topics": ["healthcare", "finance", "legal", "hr"],
            "requests_per_minute": 60,
        },
    )
    assert resp.status_code == 200
    return resp.json()


@pytest.fixture(scope="function")
def narrow_policy(client):
    resp = client.post(
        "/policies",
        json={
            "id": "pol_narrow",
            "enabled_topics": ["healthcare"],
            "requests_per_minute": 60,
        },
    )
    assert resp.status_code == 200
    return resp.json()
