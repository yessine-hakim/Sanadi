from __future__ import annotations

import httpx
from celery import shared_task
from django.conf import settings

from core.ai_tasks import AI_TASK_OPTIONS, retry_or_fail
from nutrition.models import WeeklyWellnessPlan


def _generate(body: dict, timeout: int) -> dict:
    resp = httpx.post(
        f"{settings.AI_SERVICE_URL.rstrip('/')}/wellness/weekly-plan/generate",
        json=body,
        headers={"X-Internal-Key": settings.INTERNAL_API_KEY},
        timeout=timeout,
    )
    resp.raise_for_status()
    return resp.json()


@shared_task(name="nutrition.generate_plan", **AI_TASK_OPTIONS)
def generate_plan(self, plan_id: int) -> None:
    from nutrition.views import _persist_wellness_plan  # views imports this module

    plan = WeeklyWellnessPlan.objects.select_related("patient").filter(pk=plan_id).first()
    # Redelivery after a worker crash, or a swept row: only a pending plan is worked on.
    if plan is None or plan.status != WeeklyWellnessPlan.Status.PENDING:
        return

    def fail(reason: str) -> None:
        plan.status = plan.status_after_failed_generation()
        plan.generation_error = reason
        plan.save(update_fields=["status", "generation_error", "updated_at"])

    try:
        plan_data = _generate(plan.clinical_snapshot, 600)
        _persist_wellness_plan(plan.patient, plan_data, plan.clinical_snapshot)
    except Exception as exc:
        retry_or_fail(self, exc, fail)


@shared_task(name="nutrition.regenerate_day", **AI_TASK_OPTIONS)
def regenerate_day(self, plan_id: int, day_index: int) -> None:
    from nutrition.views import _persist_wellness_plan

    plan = WeeklyWellnessPlan.objects.select_related("patient").filter(pk=plan_id).first()
    # Only the day the view flagged is worked on; a redelivered or superseded run changes nothing.
    if plan is None or plan.regenerating_day != day_index:
        return

    def fail(reason: str) -> None:
        plan.regenerating_day = None
        plan.generation_error = reason
        plan.save(update_fields=["regenerating_day", "generation_error", "updated_at"])

    try:
        plan_data = _generate({**plan.clinical_snapshot, "day_index": day_index}, 180)
        _persist_wellness_plan(plan.patient, plan_data, plan.clinical_snapshot)
    except Exception as exc:
        retry_or_fail(self, exc, fail)
