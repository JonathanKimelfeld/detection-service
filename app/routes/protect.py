import logging

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.db.models import Policy
from app.db.session import get_db
from app.dependencies.auth import require_api_key
from app.dependencies.rate_limit import check_rate_limit
from app.schemas import DetectResponse, ErrorResponse, ProtectRequest
from app.services.classification_flow import run_classification
from app.services.embedding_classifier import embedder

logger = logging.getLogger(__name__)
router = APIRouter(tags=["protect"], dependencies=[Depends(require_api_key)])


@router.post("/protect", response_model=DetectResponse)
async def protect(body: ProtectRequest, request: Request, db: Session = Depends(get_db)):
    """
    Same flow as /detect but runs MiniLM first.
    Falls back to the LLM only if the cosine score is below threshold.
    """
    request_id = getattr(request.state, "request_id", None)

    policy = db.query(Policy).filter(Policy.id == body.policy_id, Policy.deleted_at.is_(None)).first()
    if not policy:
        return JSONResponse(
            status_code=404,
            content=ErrorResponse(
                error="policy not found",
                detail=f"policy '{body.policy_id}' does not exist or has been deleted",
                request_id=request_id,
            ).model_dump(),
        )

    check_rate_limit(policy=policy, db=db)

    try:
        result = await run_classification(
            prompt=body.prompt,
            policy=policy,
            classifier=embedder,
            endpoint="protect",
            request_id=request_id or "",
            db=db,
        )
    except ValueError as exc:
        logger.error("classification failed: %s", exc, extra={"request_id": request_id})
        return JSONResponse(
            status_code=502,
            content=ErrorResponse(
                error="classification failed",
                request_id=request_id,
            ).model_dump(),
        )

    return DetectResponse(detected_topics=result.detected_topics)
