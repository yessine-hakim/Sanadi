"""FastAPI's AI-gateway errors (429 daily cap, 503 unavailable) as seen through the Django hop."""

from __future__ import annotations

import httpx

_FALLBACK = {
    429: "Daily AI usage limit reached. Try again tomorrow.",
    503: "AI service temporarily unavailable.",
}
AI_PASSTHROUGH_STATUSES = frozenset(_FALLBACK)


def ai_error_detail(response: httpx.Response) -> str:
    """FastAPI's JSON `detail` for a 429/503, or a fixed message when the body isn't usable."""
    try:
        detail = response.json().get("detail")
    except (ValueError, AttributeError):
        detail = None
    return detail if isinstance(detail, str) and detail else _FALLBACK[response.status_code]
