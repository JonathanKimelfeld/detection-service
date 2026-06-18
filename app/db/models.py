from datetime import datetime
from sqlalchemy import Boolean, Column, DateTime, Integer, JSON, String, Text
from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    pass


class Policy(Base):
    __tablename__ = "policies"
    id = Column(String, primary_key=True)
    enabled_topics = Column(JSON, nullable=False)
    requests_per_minute = Column(Integer, default=60)
    created_at = Column(DateTime, default=datetime.utcnow)
    deleted_at = Column(DateTime, nullable=True)


class AuditLog(Base):
    __tablename__ = "audit_logs"
    id = Column(String, primary_key=True)
    timestamp = Column(DateTime, default=datetime.utcnow)
    endpoint = Column(String)
    prompt_hash = Column(String)
    prompt_preview = Column(Text)
    policy_id = Column(String)
    result = Column(JSON)
    status = Column(String)
    cache_hit = Column(Boolean, default=False)
    latency_ms = Column(Integer)
    model_used = Column(String)
    confidence_mismatch = Column(Boolean, default=False)

# My additions:

class CacheEntry(Base):
    __tablename__ = "cache"
    key = Column(String, primary_key=True)
    policy_id = Column(String)
    result = Column(JSON)
    created_at = Column(DateTime, default=datetime.utcnow)
    expires_at = Column(DateTime)


class RateLimitLog(Base):

    # No TTL, rows accumulate indefinitely.
    # In production the fix will be to DELETE WHERE timestamp < now - 60s at the start of
    # check_rate_limit, or a nightly cleanup job

    __tablename__ = "rate_limit_log"
    id = Column(Integer, primary_key=True, autoincrement=True)
    policy_id = Column(String, index=True)
    timestamp = Column(DateTime, default=datetime.utcnow, index=True)


