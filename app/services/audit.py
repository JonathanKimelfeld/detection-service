import asyncio
import hashlib
import logging
import uuid
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.db.models import AuditLog
from app.services.base_classifier import ClassificationResult

logger = logging.getLogger(__name__)


def write_audit(
    request_id: str,
    endpoint: str,
    prompt: str,
    policy_id: str,
    result: ClassificationResult,
    db: Session,
    status: str = "success",
) -> None:
    """
    Write one audit log row.
    Swallows its own exceptions so a write failure never surfaces to the caller
    """
    try:
        entry = AuditLog(
            id=str(uuid.uuid4()),
            timestamp=datetime.now(timezone.utc),
            endpoint=endpoint,
            prompt_hash=hashlib.sha256(prompt.encode()).hexdigest(),
            prompt_preview=prompt[:200],
            policy_id=policy_id,
            result=result.model_dump(),
            status=status,
            cache_hit=result.cache_hit,
            latency_ms=result.latency_ms,
            model_used=result.model_used,
            confidence_mismatch=result.confidence_mismatch,
        )
        db.add(entry)
        db.commit()
    except Exception:
        logger.exception("audit write failed", extra={"request_id": request_id})


def _write_audit_with_own_session(
    request_id: str,
    endpoint: str,
    prompt: str,
    policy_id: str,
    result: ClassificationResult,
    status: str,
) -> None:
    """
    Open a fresh DB session and write the audit entry.
    A fresh session is needed because the request-scoped session is already closed when this runs as a background task
    """
    from app.db.session import SessionLocal
    db = SessionLocal()
    try:
        write_audit(request_id, endpoint, prompt, policy_id, result, db, status)
    except Exception:
        logger.exception("audit background write failed", extra={"request_id": request_id})
        db.rollback()
    finally:
        db.close()


async def write_audit_async(
    request_id: str,
    endpoint: str,
    prompt: str,
    policy_id: str,
    result: ClassificationResult,
    status: str = "success",
) -> None:
    """Run the audit write in a thread pool so it doesn't block the event loop.
    Called fire-and-forget via asyncio.create_task."""
    loop = asyncio.get_event_loop()
    await loop.run_in_executor(
        None,
        _write_audit_with_own_session,
        request_id,
        endpoint,
        prompt,
        policy_id,
        result,
        status,
    )
