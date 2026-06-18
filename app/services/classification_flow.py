import asyncio
import hashlib
import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from app import config
from app.db.models import CacheEntry, Policy
from app.services.audit import write_audit_async
from app.services.base_classifier import BaseClassifier, ClassificationResult
from app.services.utils import filter_topics

logger = logging.getLogger(__name__)


def _cache_key(prompt: str, policy_id: str) -> str:
    """
    SHA-256 of prompt + policy_id.
    Including policy_id means the same prompt under different policies never shares a cache entry.
    """
    return hashlib.sha256(f"{prompt}{policy_id}".encode()).hexdigest()


async def run_classification(
    prompt: str,
    policy: Policy,
    classifier: BaseClassifier,
    endpoint: str,
    request_id: str,
    db: Session,
) -> ClassificationResult:
    """
    Full pipeline for both /detect and /protect:
    check cache →
    classify →
    filter topics to policy →
    write cache →
    fire audit log.
    """
    key = _cache_key(prompt, policy.id)
    now = datetime.now(timezone.utc)

    # 1. Cache read
    cached = (
        db.query(CacheEntry)
        .filter(CacheEntry.key == key, CacheEntry.expires_at > now)
        .first()
    )
    if cached:
        result = ClassificationResult(
            detected_topics=cached.result["detected_topics"],
            model_used="cache",
            latency_ms=0,
            cache_hit=True,
        )
        asyncio.create_task(
            write_audit_async(request_id, endpoint, prompt, policy.id, result)
        )
        return result

    # 2. Classify
    result = await classifier.classify(prompt, policy.enabled_topics)
    # Filter here, not inside classifiers — single enforcement point regardless of which backend ran
    result.detected_topics = filter_topics(result.detected_topics, policy.enabled_topics)

    # 3. Cache write (successful results only)
    if result.error is None:
        expires_at = now + timedelta(seconds=config.CACHE_TTL_SECONDS)
        entry = db.query(CacheEntry).filter(CacheEntry.key == key).first()
        if entry:
            entry.result = result.model_dump()
            entry.expires_at = expires_at
        else:
            db.add(CacheEntry(
                key=key,
                policy_id=policy.id,
                result=result.model_dump(),
                expires_at=expires_at,
            ))
        try:
            db.commit()
        except Exception:
            logger.exception("cache write failed", extra={"request_id": request_id})
            db.rollback()

    # 4. Fire-and-forget audit
    asyncio.create_task(
        write_audit_async(request_id, endpoint, prompt, policy.id, result)
    )

    return result
