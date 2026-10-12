"""ContextAgent — parallel DB reads -> PatientContext.

Runs nutrition, psychology, and care-team lookups concurrently (off the event
loop, since core.db's pool is a blocking psycopg_pool) and aggregates results
for RiskReasonerAgent (no screening / risk-assessment feeds).
"""

from __future__ import annotations

import asyncio
import logging

from agent import data_access
from agent.schemas import PatientContext

logger = logging.getLogger(__name__)


async def run(patient_id: int) -> PatientContext:
    """Fan-out DB reads (nutrition, psychology, care team), return PatientContext."""

    nutrition, psychology, care_team = await asyncio.gather(
        asyncio.to_thread(data_access.get_nutrition_summary, patient_id),
        asyncio.to_thread(data_access.get_psychology_state, patient_id),
        asyncio.to_thread(data_access.get_care_team, patient_id),
    )

    logger.info(
        "[ContextAgent] patient=%s sessions_7d=%s skipped_sessions=%s",
        patient_id,
        psychology.get("sessions_7d", "?"),
        nutrition.get("skipped_sessions", "?"),
    )

    return PatientContext(
        patient_id=patient_id,
        nutrition=nutrition,
        psychology=psychology,
        care_team=care_team,
    )
