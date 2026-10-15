from __future__ import annotations

import logging

import httpx
from celery import shared_task
from django.conf import settings

from core.ai_tasks import AI_TASK_OPTIONS, retry_or_fail

logger = logging.getLogger(__name__)


def _post(path: str, body: dict, timeout: float = 120.0) -> dict:
    ai_url = getattr(settings, "AI_SERVICE_URL", "http://127.0.0.1:8001").rstrip("/")
    resp = httpx.post(
        f"{ai_url}{path}",
        json=body,
        headers={"X-Internal-Key": settings.INTERNAL_API_KEY},
        timeout=timeout,
    )
    resp.raise_for_status()
    return resp.json()


def run_coordinate_all(trigger: str) -> dict:
    """Body shared by the nightly task and the `run_coordination_agent` command."""
    return _post("/agent/coordinate/all", {"trigger": trigger}, timeout=780.0)  # sequential LLM calls; under the 840 s soft limit


@shared_task(name="monitoring.coordinate_patient", **AI_TASK_OPTIONS)
def coordinate_patient(self, patient_id: int, trigger: str) -> None:
    try:
        _post("/agent/coordinate", {"patient_id": int(patient_id), "trigger": trigger})
    except httpx.ReadTimeout:
        logger.warning("coordination timed out waiting for FastAPI; not retried (patient %s)", patient_id)
    except Exception as exc:
        retry_or_fail(
            self, exc, lambda reason: logger.warning("Coordination failed for patient %s: %s", patient_id, reason)
        )


@shared_task(name="monitoring.coordinate_all", **AI_TASK_OPTIONS)
def coordinate_all(self, trigger: str = "cron") -> None:
    try:
        run_coordinate_all(trigger)
    except httpx.ReadTimeout:  # the request reached FastAPI and may still be running: a retry would dispatch patients twice
        logger.warning("coordination timed out waiting for FastAPI; not retried (nightly run)")
    except Exception as exc:
        retry_or_fail(self, exc, lambda reason: logger.warning("Nightly coordination failed: %s", reason))
