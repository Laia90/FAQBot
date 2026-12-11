from fastapi import HTTPException, Request

from app.auth.dependencies import current_identity
from app.security.rate_limit import get_portal_limiter, get_teams_limiter


async def portal_rate_limit(request: Request) -> None:
    limiter = get_portal_limiter()
    if limiter.per_minute <= 0:
        return
    try:
        identity = await current_identity(request)
        key = identity.principal
    except HTTPException:
        raise
    except Exception:
        key = request.client.host if request.client else "anonymous"
    if not limiter.allow(key):
        raise HTTPException(
            status_code=429,
            detail=f"Rate limit exceeded ({limiter.per_minute}/min on {limiter.channel}).",
        )


def teams_rate_limit(payload: dict) -> None:
    limiter = get_teams_limiter()
    if limiter.per_minute <= 0:
        return
    key = payload.get("from", {}).get("id") or "unknown"
    if not limiter.allow(key):
        raise HTTPException(
            status_code=429,
            detail=f"Rate limit exceeded ({limiter.per_minute}/min on {limiter.channel}).",
        )
