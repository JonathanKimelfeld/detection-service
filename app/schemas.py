from datetime import datetime
from typing import Any, Optional
from pydantic import BaseModel, field_validator


# ── Request models ────────────────────────────────────────────────────────────

class DetectRequest(BaseModel):
    prompt: str
    policy_id: str

    @field_validator("prompt")
    @classmethod
    def prompt_valid(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("prompt cannot be empty")
        if len(v) > 32000:
            raise ValueError("prompt exceeds 32000 character limit")
        return v

    @field_validator("policy_id")
    @classmethod
    def policy_id_format(cls, v: str) -> str:
        if not v.startswith("pol_"):
            raise ValueError("policy_id must start with 'pol_'")
        return v


class ProtectRequest(DetectRequest):
    pass


class DetectResponse(BaseModel):
    detected_topics: list[str]


# ── Policy models ─────────────────────────────────────────────────────────────

class PolicyCreate(BaseModel):
    id: str
    enabled_topics: list[str]
    requests_per_minute: Optional[int] = 60

    @field_validator("id")
    @classmethod
    def id_format(cls, v: str) -> str:
        if not v.startswith("pol_"):
            raise ValueError("policy id must start with 'pol_'")
        return v

    @field_validator("enabled_topics")
    @classmethod
    def topics_valid(cls, v: list[str]) -> list[str]:
        from app.services.topic_registry import registry
        if not v:
            raise ValueError("enabled_topics cannot be empty")
        invalid = set(v) - registry.all_names()
        if invalid:
            raise ValueError(f"unsupported topics: {sorted(invalid)}")
        return v


class PolicyUpdate(BaseModel):
    enabled_topics: Optional[list[str]] = None
    requests_per_minute: Optional[int] = None

    @field_validator("enabled_topics")
    @classmethod
    def topics_valid(cls, v: Optional[list[str]]) -> Optional[list[str]]:
        if v is None:
            return v
        from app.services.topic_registry import registry
        if not v:
            raise ValueError("enabled_topics cannot be empty")
        invalid = set(v) - registry.all_names()
        if invalid:
            raise ValueError(f"unsupported topics: {sorted(invalid)}")
        return v


class PolicyResponse(BaseModel):
    id: str
    enabled_topics: list[str]
    requests_per_minute: int
    created_at: datetime

    model_config = {"from_attributes": True}


# ── Audit models ──────────────────────────────────────────────────────────────

class AuditLogResponse(BaseModel):
    id: str
    timestamp: datetime
    endpoint: str
    prompt_preview: str
    prompt_hash: str
    policy_id: str
    result: Any
    status: str
    cache_hit: bool
    latency_ms: int
    model_used: str
    confidence_mismatch: bool

    model_config = {"from_attributes": True}


class AuditQuery(BaseModel):
    policy_id: Optional[str] = None
    endpoint: Optional[str] = None
    from_ts: Optional[datetime] = None
    to_ts: Optional[datetime] = None
    status: Optional[str] = None
    cache_hit: Optional[bool] = None
    limit: int = 50

    @field_validator("limit")
    @classmethod
    def limit_range(cls, v: int) -> int:
        if v > 500:
            raise ValueError("limit cannot exceed 500")
        return v


# ── Health / error ────────────────────────────────────────────────────────────

class HealthResponse(BaseModel):
    status: str
    model_loaded: bool
    db_ok: bool
    supported_topics: list[str]
    version: str = "1.0.0"


class ErrorResponse(BaseModel):
    error: str
    detail: Optional[str] = None
    request_id: Optional[str] = None

