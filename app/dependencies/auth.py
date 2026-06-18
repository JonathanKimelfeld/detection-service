import secrets
from fastapi import Header, HTTPException
from app import config


async def require_api_key(x_api_key: str = Header(default="")) -> None:
    """Check X-API-Key header against the configured API_KEY. Skipped if API_KEY is not set."""
    if not config.API_KEY:
        return
    if not secrets.compare_digest(x_api_key.encode(), config.API_KEY.encode()):
        raise HTTPException(status_code=401, detail="invalid api key")
