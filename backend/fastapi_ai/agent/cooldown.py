"""Care-coordination cooldown state (agent/orchestrator.py's gate).

Backed by monitoring_agentcoordinationrun -- one row per patient, written
directly via psycopg (Django owns the migration; see
django_app/monitoring/models.py:AgentCoordinationRun). Same shared-DB
pattern already used for RiskAssessment/HealthAlert persistence.

Previously this state lived inside nutrition_weeklywellnessplan.clinical_snapshot
(a JSON blob on an unrelated table), and the cooldown check/stamp were two
separate reads/writes with nothing locking the row in between -- two
concurrent triggers for the same patient could both pass the check and both
dispatch. try_claim_run() below closes that race with a single atomic UPSERT.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

from core.db import get_connection_pool

logger = logging.getLogger(__name__)

COOLDOWN_MINUTES = 30


def read_last_run(patient_id: int) -> datetime | None:
    """Cheap, non-atomic read used only to skip the reasoner in the common case.

    Not the actual gate -- see try_claim_run() for the race-safe version used
    right before a real dispatch happens.
    """
    pool = get_connection_pool()
    if pool is None:
        return None
    try:
        with pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT last_run_at FROM monitoring_agentcoordinationrun WHERE patient_id = %s",
                    (patient_id,),
                )
                row = cur.fetchone()
                return row[0] if row else None
    except Exception:
        logger.warning("cooldown.read_last_run failed for patient=%s", patient_id, exc_info=True)
        return None


def is_cooled_down(last_run: datetime | None) -> bool:
    if last_run is None:
        return True
    if last_run.tzinfo is None:
        last_run = last_run.replace(tzinfo=timezone.utc)
    return datetime.now(timezone.utc) - last_run >= timedelta(minutes=COOLDOWN_MINUTES)


def try_claim_run(patient_id: int, trigger: str) -> bool:
    """Atomically claim the cooldown window right before an actual dispatch.

    Returns True if this call may proceed (claimed: no prior row, or the
    cooldown window had expired), False if a concurrent run already claimed
    the window -- the caller should skip dispatch in that case.

    Trade-off: a successful claim followed by a total dispatch failure still
    consumes the cooldown window (no compensating release). Accepted rather
    than re-introducing a second write that could race with a concurrent
    claim.
    """
    pool = get_connection_pool()
    if pool is None:
        logger.warning("cooldown.try_claim_run: DB pool unavailable, failing open for patient=%s", patient_id)
        return True
    try:
        with pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO monitoring_agentcoordinationrun (patient_id, last_run_at, last_trigger)
                    VALUES (%s, NOW(), %s)
                    ON CONFLICT (patient_id) DO UPDATE
                    SET last_run_at = EXCLUDED.last_run_at, last_trigger = EXCLUDED.last_trigger
                    WHERE monitoring_agentcoordinationrun.last_run_at IS NULL
                       OR monitoring_agentcoordinationrun.last_run_at < NOW() - (%s || ' minutes')::interval
                    RETURNING id
                    """,
                    (patient_id, trigger, COOLDOWN_MINUTES),
                )
                claimed = cur.fetchone() is not None
            conn.commit()
        return claimed
    except Exception:
        logger.warning("cooldown.try_claim_run failed for patient=%s", patient_id, exc_info=True)
        return True  # fail open rather than silently blocking care coordination


def record_run(patient_id: int, trigger: str) -> None:
    """Unconditional stamp for cooldown-exempt triggers (crisis/nutrition_skip/therapy_session).

    Doesn't gate anything itself, but keeps last_run_at current so a later
    cooldown-gated trigger (e.g. the nightly cron) correctly backs off instead
    of re-dispatching minutes after an exempt trigger already messaged everyone.
    """
    pool = get_connection_pool()
    if pool is None:
        return
    try:
        with pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO monitoring_agentcoordinationrun (patient_id, last_run_at, last_trigger)
                    VALUES (%s, NOW(), %s)
                    ON CONFLICT (patient_id) DO UPDATE
                    SET last_run_at = EXCLUDED.last_run_at, last_trigger = EXCLUDED.last_trigger
                    """,
                    (patient_id, trigger),
                )
            conn.commit()
    except Exception:
        logger.warning("cooldown.record_run failed for patient=%s", patient_id, exc_info=True)
