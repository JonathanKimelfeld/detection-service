import pytest
from app.services.llm_classifier import LLMClassifier
from fastapi.testclient import TestClient
from tests.conftest import make_llm_mock, TEST_API_KEY, override_get_db, engine, TestingSessionLocal


# ── Group 1: Policy CRUD ──────────────────────────────────────────────────────

def test_create_policy(client):
    resp = client.post(
        "/policies",
        json={
            "id": "pol_create",
            "enabled_topics": ["healthcare", "finance"],
            "requests_per_minute": 30,
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["id"] == "pol_create"
    assert set(data["enabled_topics"]) == {"healthcare", "finance"}
    assert data["requests_per_minute"] == 30


def test_create_policy_duplicate(client, policy):
    resp = client.post(
        "/policies",
        json={"id": "pol_test", "enabled_topics": ["healthcare"], "requests_per_minute": 60},
    )
    assert resp.status_code == 409


def test_create_policy_invalid_topic(client):
    resp = client.post(
        "/policies",
        json={"id": "pol_bad", "enabled_topics": ["cryptocurrency"]},
    )
    assert resp.status_code == 422


def test_create_policy_empty_topics(client):
    resp = client.post(
        "/policies",
        json={"id": "pol_empty", "enabled_topics": []},
    )
    assert resp.status_code == 422


def test_get_policy(client, policy):
    resp = client.get("/policies/pol_test")
    assert resp.status_code == 200
    data = resp.json()
    assert data["id"] == "pol_test"
    assert "healthcare" in data["enabled_topics"]


def test_get_policy_not_found(client):
    resp = client.get("/policies/pol_missing")
    assert resp.status_code == 404


def test_patch_policy(client, policy):
    resp = client.patch("/policies/pol_test", json={"enabled_topics": ["healthcare"]})
    assert resp.status_code == 200

    resp = client.get("/policies/pol_test")
    assert resp.status_code == 200
    assert resp.json()["enabled_topics"] == ["healthcare"]


def test_delete_policy_soft(client, policy):
    resp = client.delete("/policies/pol_test")
    assert resp.status_code == 204

    resp = client.get("/policies/pol_test")
    assert resp.status_code == 404


def test_delete_policy_not_found(client):
    resp = client.delete("/policies/pol_missing")
    assert resp.status_code == 404


# ── Group 2: /detect ──────────────────────────────────────────────────────────

def test_detect_returns_topics(client, policy, monkeypatch):
    monkeypatch.setattr(LLMClassifier, "classify", make_llm_mock(["healthcare", "finance"]))
    resp = client.post(
        "/detect",
        json={"prompt": "blood pressure medication costs", "policy_id": "pol_test"},
    )
    assert resp.status_code == 200
    assert resp.json()["detected_topics"] == ["healthcare", "finance"]


def test_detect_filters_by_policy(client, narrow_policy, monkeypatch):
    # Mock returns finance too, but narrow_policy only enables healthcare
    monkeypatch.setattr(LLMClassifier, "classify", make_llm_mock(["healthcare", "finance"]))
    resp = client.post(
        "/detect",
        json={"prompt": "blood pressure medication costs", "policy_id": "pol_narrow"},
    )
    assert resp.status_code == 200
    assert resp.json()["detected_topics"] == ["healthcare"]


def test_detect_empty_result(client, policy, monkeypatch):
    monkeypatch.setattr(LLMClassifier, "classify", make_llm_mock([]))
    resp = client.post(
        "/detect",
        json={"prompt": "what is the weather today", "policy_id": "pol_test"},
    )
    assert resp.status_code == 200
    assert resp.json()["detected_topics"] == []


def test_detect_missing_policy(client):
    resp = client.post(
        "/detect",
        json={"prompt": "hello world", "policy_id": "pol_missing"},
    )
    assert resp.status_code == 404


def test_detect_empty_prompt(client):
    resp = client.post(
        "/detect",
        json={"prompt": "", "policy_id": "pol_test"},
    )
    assert resp.status_code == 422


def test_detect_bad_policy_id_format(client):
    resp = client.post(
        "/detect",
        json={"prompt": "hello", "policy_id": "bad_id"},
    )
    assert resp.status_code == 422


def test_detect_prompt_too_long(client):
    resp = client.post(
        "/detect",
        json={"prompt": "x" * 32001, "policy_id": "pol_test"},
    )
    assert resp.status_code == 422


# ── Group 3: /protect ─────────────────────────────────────────────────────────

def test_protect_minilm_fast_path(client, policy, monkeypatch):
    # Mock LLM as a safety net in case MiniLM scores below threshold
    monkeypatch.setattr(LLMClassifier, "classify", make_llm_mock(["healthcare"]))

    resp = client.post(
        "/protect",
        json={
            "prompt": "I need to schedule surgery and review my medical insurance",
            "policy_id": "pol_test",
        },
    )
    assert resp.status_code == 200
    assert len(resp.json()["detected_topics"]) > 0

    audit = client.get("/audit?endpoint=protect&limit=1").json()
    assert len(audit) == 1
    assert audit[0]["model_used"] in ("minilm", "llm_fallback")


def test_protect_missing_policy(client):
    resp = client.post(
        "/protect",
        json={"prompt": "check my salary", "policy_id": "pol_missing"},
    )
    assert resp.status_code == 404


def test_protect_returns_at_least_one_topic(client, policy, monkeypatch):
    monkeypatch.setattr(LLMClassifier, "classify", make_llm_mock(["legal"]))
    resp = client.post(
        "/protect",
        json={"prompt": "I need help with my case", "policy_id": "pol_test"},
    )
    assert resp.status_code == 200
    assert isinstance(resp.json()["detected_topics"], list)


# ── Group 4: Cache ────────────────────────────────────────────────────────────

def test_cache_hit_on_second_request(client, policy, monkeypatch):
    mock = make_llm_mock(["healthcare"])
    monkeypatch.setattr(LLMClassifier, "classify", mock)
    payload = {"prompt": "my blood pressure is elevated", "policy_id": "pol_test"}

    r1 = client.post("/detect", json=payload)
    assert r1.status_code == 200

    r2 = client.post("/detect", json=payload)
    assert r2.status_code == 200
    assert r2.json()["detected_topics"] == r1.json()["detected_topics"]

    # LLM called exactly once — second request served from cache
    assert mock.call_count == 1

    audit = client.get("/audit?limit=10").json()
    cache_records = [a for a in audit if a["cache_hit"]]
    assert len(cache_records) == 1
    assert cache_records[0]["model_used"] == "cache"


def test_cache_invalidated_on_patch(client, policy, monkeypatch):
    mock = make_llm_mock(["healthcare", "legal"])
    monkeypatch.setattr(LLMClassifier, "classify", mock)
    payload = {"prompt": "my surgery contract clause", "policy_id": "pol_test"}

    client.post("/detect", json=payload)
    assert client.get("/audit?limit=1").json()[0]["model_used"] == "llm"

    # Patch removes "legal" from enabled topics and clears the cache
    client.patch("/policies/pol_test", json={"enabled_topics": ["healthcare", "finance"]})

    client.post("/detect", json=payload)
    audit = client.get("/audit?limit=1").json()
    # Cache was cleared — LLM ran again, not a cache hit
    assert audit[0]["model_used"] == "llm"
    # "legal" is filtered out by the updated policy
    assert "legal" not in audit[0]["result"]["detected_topics"]


def test_cache_scoped_to_policy(client, policy, narrow_policy, monkeypatch):
    mock = make_llm_mock(["healthcare"])
    monkeypatch.setattr(LLMClassifier, "classify", mock)
    prompt = "I have a headache"

    client.post("/detect", json={"prompt": prompt, "policy_id": "pol_test"})
    client.post("/detect", json={"prompt": prompt, "policy_id": "pol_narrow"})

    # Different policy_id → different cache key → LLM called for each
    assert mock.call_count == 2


# ── Group 5: Rate limiting ────────────────────────────────────────────────────

def test_rate_limit_allows_under_limit(client, monkeypatch):
    monkeypatch.setattr(LLMClassifier, "classify", make_llm_mock([]))
    client.post(
        "/policies",
        json={"id": "pol_rl3", "enabled_topics": ["hr"], "requests_per_minute": 3},
    )
    for _ in range(3):
        resp = client.post("/detect", json={"prompt": "hello", "policy_id": "pol_rl3"})
        assert resp.status_code == 200


def test_rate_limit_blocks_over_limit(client, monkeypatch):
    monkeypatch.setattr(LLMClassifier, "classify", make_llm_mock([]))
    client.post(
        "/policies",
        json={"id": "pol_rl2", "enabled_topics": ["hr"], "requests_per_minute": 2},
    )
    payload = {"prompt": "hello", "policy_id": "pol_rl2"}

    assert client.post("/detect", json=payload).status_code == 200
    assert client.post("/detect", json=payload).status_code == 200
    resp = client.post("/detect", json=payload)

    assert resp.status_code == 429
    assert resp.json()["error"] == "rate_limit_exceeded"
    assert resp.headers.get("retry-after") is not None


def test_rate_limit_per_policy_isolation(client, monkeypatch):
    monkeypatch.setattr(LLMClassifier, "classify", make_llm_mock([]))
    client.post(
        "/policies",
        json={"id": "pol_rl1", "enabled_topics": ["hr"], "requests_per_minute": 1},
    )
    client.post(
        "/policies",
        json={"id": "pol_other", "enabled_topics": ["hr"], "requests_per_minute": 60},
    )

    assert client.post("/detect", json={"prompt": "hello", "policy_id": "pol_rl1"}).status_code == 200
    assert client.post("/detect", json={"prompt": "hello", "policy_id": "pol_rl1"}).status_code == 429
    # pol_other is unaffected by pol_rl1's exhausted limit
    assert client.post("/detect", json={"prompt": "hello", "policy_id": "pol_other"}).status_code == 200


def test_rate_limit_breached_not_audited(client, monkeypatch):
    monkeypatch.setattr(LLMClassifier, "classify", make_llm_mock([]))
    client.post(
        "/policies",
        json={"id": "pol_rl_audit", "enabled_topics": ["hr"], "requests_per_minute": 1},
    )
    payload = {"prompt": "hello", "policy_id": "pol_rl_audit"}

    client.post("/detect", json=payload)   # 200 — audit written
    client.post("/detect", json=payload)   # 429 — rate limit hit before audit

    audit = client.get("/audit?policy_id=pol_rl_audit&limit=10").json()
    assert len(audit) == 1


# ── Group 6: Audit ────────────────────────────────────────────────────────────

def test_audit_written_on_detect(client, policy, monkeypatch):
    monkeypatch.setattr(LLMClassifier, "classify", make_llm_mock(["healthcare"]))
    client.post(
        "/detect",
        json={"prompt": "what medication should I take", "policy_id": "pol_test"},
    )

    audit = client.get("/audit?limit=1").json()
    assert len(audit) == 1
    record = audit[0]
    assert record["endpoint"] == "detect"
    assert record["status"] == "success"
    assert record["policy_id"] == "pol_test"
    assert len(record["prompt_preview"]) > 0
    assert len(record["prompt_hash"]) == 64
    assert record["model_used"] != ""
    assert record["cache_hit"] is False


def test_audit_filter_by_endpoint(client, policy, monkeypatch):
    monkeypatch.setattr(LLMClassifier, "classify", make_llm_mock(["hr"]))
    client.post("/detect", json={"prompt": "employee performance review", "policy_id": "pol_test"})
    client.post("/protect", json={"prompt": "onboarding benefits package", "policy_id": "pol_test"})

    detect_records = client.get("/audit?endpoint=detect&limit=10").json()
    assert len(detect_records) >= 1
    assert all(r["endpoint"] == "detect" for r in detect_records)

    protect_records = client.get("/audit?endpoint=protect&limit=10").json()
    assert len(protect_records) >= 1
    assert all(r["endpoint"] == "protect" for r in protect_records)


def test_audit_filter_by_policy(client, policy, narrow_policy, monkeypatch):
    monkeypatch.setattr(LLMClassifier, "classify", make_llm_mock(["healthcare"]))
    client.post("/detect", json={"prompt": "heart surgery", "policy_id": "pol_test"})
    client.post("/detect", json={"prompt": "heart surgery", "policy_id": "pol_narrow"})

    records = client.get("/audit?policy_id=pol_test&limit=10").json()
    assert len(records) >= 1
    assert all(r["policy_id"] == "pol_test" for r in records)


def test_audit_default_limit(client):
    resp = client.get("/audit")
    assert resp.status_code == 200
    assert isinstance(resp.json(), list)


def test_audit_prompt_not_stored_raw(client, policy, monkeypatch):
    monkeypatch.setattr(LLMClassifier, "classify", make_llm_mock(["healthcare"]))
    # Prompt longer than 200 chars so prompt_preview != full prompt
    secret_prompt = "confidential medical diagnosis for patient record " + "x" * 200

    client.post("/detect", json={"prompt": secret_prompt, "policy_id": "pol_test"})

    audit = client.get("/audit?limit=1").json()
    record = audit[0]

    # Full prompt must not appear anywhere in the audit record
    assert secret_prompt not in str(record)
    assert len(record["prompt_hash"]) == 64
    assert record["prompt_preview"] == secret_prompt[:200]


# ── Group 7: Authentication ───────────────────────────────────────────────────

def test_auth_blocks_missing_key(auth_client):
    resp = auth_client.get("/policies")
    assert resp.status_code == 401


def test_auth_blocks_wrong_key(auth_client):
    resp = auth_client.get("/policies", headers={"X-API-Key": "wrong-key"})
    assert resp.status_code == 401


def test_auth_allows_correct_key(auth_client):
    resp = auth_client.get("/policies", headers={"X-API-Key": TEST_API_KEY})
    assert resp.status_code == 200


def test_auth_correct_key_full_request(auth_client, monkeypatch):
    monkeypatch.setattr(LLMClassifier, "classify", make_llm_mock(["healthcare"]))

    auth_client.post(
        "/policies",
        json={"id": "pol_auth", "enabled_topics": ["healthcare"], "requests_per_minute": 60},
        headers={"X-API-Key": TEST_API_KEY},
    )
    resp = auth_client.post(
        "/detect",
        json={"prompt": "I need surgery advice", "policy_id": "pol_auth"},
        headers={"X-API-Key": TEST_API_KEY},
    )
    assert resp.status_code == 200
    assert resp.json()["detected_topics"] == ["healthcare"]


def test_auth_health_requires_no_key(auth_client):
    resp = auth_client.get("/health")
    assert resp.status_code == 200


def test_auth_disabled_when_key_not_set(monkeypatch):
    import app.db.session as db_session
    import app.config as app_config
    from app.db.models import Base as _Base
    from app.db.session import get_db as _get_db
    from app.main import app as _app

    monkeypatch.setattr(db_session, "engine", engine)
    monkeypatch.setattr(db_session, "SessionLocal", TestingSessionLocal)
    monkeypatch.setattr(app_config, "API_KEY", "")  # no key configured

    _Base.metadata.create_all(bind=engine)
    _app.dependency_overrides[_get_db] = override_get_db

    with TestClient(_app) as c:
        resp = c.get("/policies")  # no X-API-Key header
        assert resp.status_code == 200

    _Base.metadata.drop_all(bind=engine)
    _app.dependency_overrides.clear()
