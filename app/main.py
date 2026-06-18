import json
import logging
import uuid
from contextlib import asynccontextmanager
from typing import AsyncGenerator

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from sqlalchemy import text
from starlette.middleware.base import BaseHTTPMiddleware

from app.db.session import init_db, SessionLocal
from app.routes import policies, detect, audit, protect
from app.schemas import ErrorResponse, HealthResponse
from app.services.embedding_classifier import embedder
from app.services.topic_registry import registry
from app.config import OPENAI_API_KEY  # raises KeyError if missing
from app.config import LOG_LEVEL


# ── Logging ───────────────────────────────────────────────────────────────────

class _JSONFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "ts": self.formatTime(record, "%Y-%m-%dT%H:%M:%S"),
            "level": record.levelname,
            "msg": record.getMessage(),
        }
        if request_id := getattr(record, "request_id", None):
            payload["request_id"] = request_id
        return json.dumps(payload)


def _configure_logging(level: str) -> None:
    handler = logging.StreamHandler()
    handler.setFormatter(_JSONFormatter())
    logging.root.handlers = [handler]
    logging.root.setLevel(getattr(logging, LOG_LEVEL, logging.INFO))


_configure_logging("INFO")
logger = logging.getLogger(__name__)


# ── Middleware ────────────────────────────────────────────────────────────────

class RequestIDMiddleware(BaseHTTPMiddleware):
    """
    Attach a UUID to every request so it can be traced through logs and audit records
    """

    async def dispatch(self, request: Request, call_next):
        """
        Inject request_id into request.state and echo it back in the X-Request-ID response header
        """
        request_id = str(uuid.uuid4())
        request.state.request_id = request_id
        response = await call_next(request)
        response.headers["X-Request-ID"] = request_id
        return response


# ── Lifespan ──────────────────────────────────────────────────────────────────

@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    """
    Startup: verify config, create DB tables, load MiniLM from disk, warm it up.
    Fails loudly if anything is missing.
    """
    init_db()
    embedder.load()
    embedder.warmup()
    logger.info("startup complete", extra={"supported_topics": sorted(registry.all_names())})
    yield


# ── App ───────────────────────────────────────────────────────────────────────

app = FastAPI(lifespan=lifespan)
app.add_middleware(RequestIDMiddleware)
app.include_router(policies.router)
app.include_router(detect.router)
app.include_router(audit.router)
app.include_router(protect.router)


@app.exception_handler(HTTPException)
async def http_exception_handler(request: Request, exc: HTTPException) -> JSONResponse:
    request_id = getattr(request.state, "request_id", None)
    if exc.status_code == 429 and isinstance(exc.detail, dict):
        return JSONResponse(
            status_code=429,
            headers=dict(exc.headers or {}),
            content=ErrorResponse(
                error=exc.detail.get("error", "rate_limit_exceeded"),
                detail=exc.detail.get("detail"),
                request_id=request_id,
            ).model_dump(),
        )
    return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail})


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    request_id = getattr(request.state, "request_id", None)
    logger.exception("unhandled error", extra={"request_id": request_id})
    return JSONResponse(
        status_code=500,
        content=ErrorResponse(
            error="internal server error",
            detail=str(exc),
            request_id=request_id,
        ).model_dump(),
    )


@app.get("/health", response_model=HealthResponse)
def health(request: Request) -> HealthResponse:
    db_ok = False
    try:
        db = SessionLocal()
        db.execute(text("SELECT 1"))
        db.close()
        db_ok = True
    except Exception:
        logger.exception("db health check failed")

    return HealthResponse(
        status="ok",
        model_loaded=embedder.is_loaded,
        db_ok=db_ok,
        supported_topics=sorted(registry.all_names()),
    )
