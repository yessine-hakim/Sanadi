from __future__ import annotations

import asyncio
import logging
from functools import partial

from fastapi import APIRouter, Depends, HTTPException

from core import llm
from core.consent import assert_patient_consent
from core.internal_auth import require_internal_key
from core.llm import AIQuotaExceeded, AIUnavailable
from .weekly_wellness_pipeline import generate_weekly_wellness_plan
from .weekly_wellness_schema import WeeklyWellnessPlanRequest

log = logging.getLogger(__name__)
router = APIRouter(prefix="/wellness", tags=["wellness"])


@router.post("/weekly-plan/generate", dependencies=[Depends(require_internal_key)])
async def generate_plan(req: WeeklyWellnessPlanRequest) -> dict:
    await asyncio.to_thread(assert_patient_consent, req.patient_id)
    try:
        loop = asyncio.get_running_loop()
        result = await loop.run_in_executor(None, partial(generate_weekly_wellness_plan, req))
        return result
    except EnvironmentError as exc:
        log.error("Missing environment variable: %s", exc)
        raise HTTPException(status_code=503, detail=str(exc))
    except (AIQuotaExceeded, AIUnavailable):
        raise
    except Exception as exc:
        log.exception("Wellness plan generation failed for patient_id=%s", req.patient_id)
        raise HTTPException(status_code=500, detail=f"Plan generation failed: {exc}")


@router.get("/health")
def health() -> dict:
    return {"status": "ok", "ai_configured": llm.is_configured()}
