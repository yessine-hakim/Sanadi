"""Ask FastAPI to word the messages; fall back to fixed templates so a message always goes out."""
from __future__ import annotations

import logging

import httpx
from django.conf import settings

from coordination import templates
from coordination.policy import COMPOSE_TIMEOUT

logger = logging.getLogger(__name__)


def _valid(body, roles) -> bool:
    if not isinstance(body, dict):
        return False
    return all(
        (isinstance(body.get(role), str) and bool(body[role].strip())) if items else body.get(role) is None
        for role, items in roles.items()
    )


def compose(patient_id: int, urgency: str, roles: dict) -> tuple[dict[str, str | None], str]:
    try:
        ai_url = getattr(settings, "AI_SERVICE_URL", "http://127.0.0.1:8001").rstrip("/")
        resp = httpx.post(
            f"{ai_url}/agent/compose",
            json={"patient_id": patient_id, "urgency": urgency, "roles": roles},
            headers={"X-Internal-Key": settings.INTERNAL_API_KEY},
            timeout=COMPOSE_TIMEOUT[urgency],
        )
        if resp.status_code != 200:
            reason = f"status {resp.status_code}"
        else:
            body = resp.json()
            if _valid(body, roles):
                return {role: body[role] if items else None for role, items in roles.items()}, "llm"
            reason = "invalid response"
    except Exception as exc:  # str(exc) can carry the internal URL
        reason = type(exc).__name__
    logger.warning("compose fell back to templates for patient %s: %s", patient_id, reason)
    return templates.render(urgency, roles), "template"
