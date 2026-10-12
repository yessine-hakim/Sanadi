from __future__ import annotations

from fastapi import Header, HTTPException, status

from core.config import settings


def require_internal_key(x_internal_key: str | None = Header(default=None, alias="X-Internal-Key")) -> None:
    """Gate service-to-service routes (Django -> FastAPI) that carry no user JWT.

    These routes are triggered by Django's backend process, not a browser, so
    role/JWT auth doesn't apply. Fails closed: an unset INTERNAL_API_KEY denies
    every request rather than accepting a blank header, so a missing prod
    secret can't silently leave the route open.
    """
    expected = (settings.internal_api_key or "").strip()
    if not expected or x_internal_key != expected:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing internal service key",
        )
