import logging

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.db.models import AuditLog
from app.db.session import get_db
from app.dependencies.auth import require_api_key
from app.schemas import AuditLogResponse, AuditQuery

logger = logging.getLogger(__name__)
router = APIRouter(tags=["audit"], dependencies=[Depends(require_api_key)])


@router.get("/audit", response_model=list[AuditLogResponse])
def get_audit(
    policy_id: str | None = Query(default=None),
    endpoint: str | None = Query(default=None),
    from_ts: str | None = Query(default=None),
    to_ts: str | None = Query(default=None),
    status: str | None = Query(default=None),
    cache_hit: bool | None = Query(default=None),
    limit: int = Query(default=50, le=500),
    db: Session = Depends(get_db),
) -> list[AuditLog]:
    """
    Return audit records newest-first.
    All filter params are optional — omit any to skip that filter
    """

    # Build AuditQuery for validation
    query_params = AuditQuery(
        policy_id=policy_id,
        endpoint=endpoint,
        from_ts=from_ts,
        to_ts=to_ts,
        status=status,
        cache_hit=cache_hit,
        limit=limit,
    )

    q = db.query(AuditLog)
    if query_params.policy_id is not None:
        q = q.filter(AuditLog.policy_id == query_params.policy_id)
    if query_params.endpoint is not None:
        q = q.filter(AuditLog.endpoint == query_params.endpoint)
    if query_params.from_ts is not None:
        q = q.filter(AuditLog.timestamp >= query_params.from_ts)
    if query_params.to_ts is not None:
        q = q.filter(AuditLog.timestamp <= query_params.to_ts)
    if query_params.status is not None:
        q = q.filter(AuditLog.status == query_params.status)
    if query_params.cache_hit is not None:
        q = q.filter(AuditLog.cache_hit == query_params.cache_hit)

    return q.order_by(AuditLog.timestamp.desc()).limit(query_params.limit).all()
