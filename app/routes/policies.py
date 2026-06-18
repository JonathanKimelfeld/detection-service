import logging
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.db.models import CacheEntry, Policy
from app.db.session import get_db
from app.dependencies.auth import require_api_key
from app.schemas import PolicyCreate, PolicyResponse, PolicyUpdate

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/policies", tags=["policies"], dependencies=[Depends(require_api_key)])


def _get_active_policy(policy_id: str, db: Session) -> Policy:
    """Fetch a non-deleted policy by ID. Raises 404 if missing or soft-deleted."""
    policy = db.query(Policy).filter(Policy.id == policy_id, Policy.deleted_at.is_(None)).first()
    if not policy:
        raise HTTPException(status_code=404, detail=f"policy '{policy_id}' not found")
    return policy


@router.post("", response_model=PolicyResponse)
def create_policy(body: PolicyCreate, db: Session = Depends(get_db)) -> Policy:
    """Create a new policy. Returns 409 if the ID already exists, even if the original was soft-deleted."""

    # Check any row with this ID — soft-deleted IDs cannot be reused (PK constraint)
    existing = db.query(Policy).filter(Policy.id == body.id).first()
    if existing:
        raise HTTPException(status_code=409, detail=f"policy '{body.id}' already exists")

    policy = Policy(
        id=body.id,
        enabled_topics=body.enabled_topics,
        requests_per_minute=body.requests_per_minute,
    )
    db.add(policy)
    db.commit()
    db.refresh(policy)
    logger.info("created policy", extra={"policy_id": policy.id})
    return policy


@router.get("", response_model=list[PolicyResponse])
def list_policies(db: Session = Depends(get_db)) -> list[Policy]:
    return db.query(Policy).filter(Policy.deleted_at.is_(None)).all()


@router.get("/{policy_id}", response_model=PolicyResponse)
def get_policy(policy_id: str, db: Session = Depends(get_db)) -> Policy:
    return _get_active_policy(policy_id, db)


@router.patch("/{policy_id}", response_model=PolicyResponse)
def update_policy(policy_id: str, body: PolicyUpdate, db: Session = Depends(get_db)) -> Policy:
    """
    Update topic list or rate limit.
    If enabled_topics changes, clears the policy's cache so stale filtered results don't slip through.
    """

    policy = _get_active_policy(policy_id, db)

    if body.enabled_topics is not None:
        policy.enabled_topics = body.enabled_topics
    if body.requests_per_minute is not None:
        policy.requests_per_minute = body.requests_per_minute

    db.commit()

    if body.enabled_topics is not None:
        # Invalidate cached results — stale entries would filter against the old topic set
        db.query(CacheEntry).filter(CacheEntry.policy_id == policy_id).delete()
        db.commit()

    db.refresh(policy)
    logger.info("updated policy", extra={"policy_id": policy_id})
    return policy


@router.delete("/{policy_id}", status_code=204)
def delete_policy(policy_id: str, db: Session = Depends(get_db)) -> None:
    """Soft-delete a policy by setting deleted_at. The ID is then permanently unavailable."""
    policy = _get_active_policy(policy_id, db)
    policy.deleted_at = datetime.now(timezone.utc)
    db.commit()
    logger.info("soft-deleted policy", extra={"policy_id": policy_id})
