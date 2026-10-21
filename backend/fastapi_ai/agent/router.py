"""Care-coordination agent router.

NOT user-facing. Called by Django (nutrition trigger, nightly management
command) with no user JWT in the request, so it's protected by a shared
X-Internal-Key header instead (see core.internal_auth). Do not expose this
prefix through the public reverse proxy (Caddy) -- Django reaches FastAPI over
the private Docker network.
"""
from __future__ import annotations

import asyncio
import logging

from fastapi import APIRouter, Depends, HTTPException

from agent.compose import ComposeInvalid, compose
from agent.orchestrator import run_coordination
from agent.schemas import (
    ComposeRequest,
    ComposeResponse,
    CoordinateAllRequest,
    CoordinateAllResponse,
    CoordinateRequest,
    CoordinateResponse,
)
from core.db import get_connection_pool
from core.internal_auth import require_internal_key

logger = logging.getLogger(__name__)
router = APIRouter(dependencies=[Depends(require_internal_key)])


def _active_alert_patient_ids(pool) -> list[int]:
    with pool.connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT DISTINCT patient_id
                FROM monitoring_healthalert
                WHERE status = 'active'
                  AND triggered_at >= NOW() - INTERVAL '24 hours'
                ORDER BY patient_id
                """
            )
            return [row[0] for row in cur.fetchall()]


@router.post("/coordinate", response_model=CoordinateResponse)
async def coordinate_patient(req: CoordinateRequest) -> CoordinateResponse:
    """Run the care coordination agent for a single patient."""
    try:
        return await run_coordination(req.patient_id, req.trigger)
    except Exception as exc:
        logger.error("[AgentRouter] patient=%s error=%s", req.patient_id, exc, exc_info=True)
        raise HTTPException(status_code=500, detail=str(exc))


@router.post("/coordinate/all", response_model=CoordinateAllResponse)
async def coordinate_all(req: CoordinateAllRequest) -> CoordinateAllResponse:
    """Run coordination for all patients with active alerts in the last 24 hours (nightly batch)."""
    pool = get_connection_pool()
    if pool is None:
        raise HTTPException(status_code=503, detail="Database pool unavailable")

    patient_ids: list[int] = []
    try:
        # psycopg_pool is blocking; keep the query off the event loop.
        patient_ids = await asyncio.to_thread(_active_alert_patient_ids, pool)
    except Exception as exc:
        logger.error("[AgentRouter/all] DB query failed: %s", exc)
        raise HTTPException(status_code=500, detail=str(exc))

    total_dispatched = 0
    errors: list[str] = []

    for pid in patient_ids:
        try:
            result = await run_coordination(pid, req.trigger)
            total_dispatched += result.messages_dispatched
        except Exception as exc:
            msg = f"patient={pid}: {exc}"
            logger.error("[AgentRouter/all] %s", msg)
            errors.append(msg)

    return CoordinateAllResponse(
        patients_processed=len(patient_ids),
        messages_dispatched=total_dispatched,
        errors=errors,
    )


@router.post("/compose", response_model=ComposeResponse)
async def compose_messages(req: ComposeRequest) -> ComposeResponse:
    """Word the signals Django chose, per role. AIUnavailable/AIQuotaExceeded become 503/429 app-wide."""
    try:
        return await compose(req)
    except ComposeInvalid as exc:
        logger.warning("[AgentRouter/compose] patient=%s unusable reply: %s", req.patient_id, exc)
        raise HTTPException(status_code=502, detail="Unusable model reply")
