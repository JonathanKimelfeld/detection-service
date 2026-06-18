import logging
from datetime import datetime, timedelta, timezone

from fastapi import Depends, HTTPException
from sqlalchemy.orm import Session

from app.db.models import Policy, RateLimitLog
from app.db.session import get_db

logger = logging.getLogger(__name__)


def check_rate_limit(policy: Policy, db: Session = Depends(get_db)) -> None:
    """
    Count requests in the last 60 seconds for this policy.
    Raise 429 if over the limit, otherwise log this request.
    """

    window_start = datetime.now(timezone.utc) - timedelta(seconds=60)
    count = (
        db.query(RateLimitLog)
        .filter(
            RateLimitLog.policy_id == policy.id,
            RateLimitLog.timestamp >= window_start,
        )
        .count()
    )

    if count >= policy.requests_per_minute:
        raise HTTPException(
            status_code=429,
            detail={
                "error": "rate_limit_exceeded",
                "detail": f"Policy {policy.id} exceeded {policy.requests_per_minute} requests/minute",
                "retry_after": 60,
            },
            headers={"Retry-After": "60"},
        )
    db.add(RateLimitLog(policy_id=policy.id, timestamp=datetime.now(timezone.utc)))
    db.commit()
