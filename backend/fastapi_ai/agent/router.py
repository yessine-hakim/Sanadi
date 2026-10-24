"""Care-coordination compose router.

NOT user-facing. Called by Django (coordination app) with no user JWT in the
request, so it's protected by a shared X-Internal-Key header instead (see
core.internal_auth). Do not expose this prefix through the public reverse proxy
(Caddy) -- Django reaches FastAPI over the private Docker network.
"""
from __future__ import annotations

import asyncio
import logging

from fastapi import APIRouter, Depends, HTTPException

from agent.compose import ComposeInvalid, compose
from agent.schemas import ComposeRequest, ComposeResponse
from core.consent import assert_patient_consent
from core.internal_auth import require_internal_key

logger = logging.getLogger(__name__)
router = APIRouter(dependencies=[Depends(require_internal_key)])


@router.post("/compose", response_model=ComposeResponse)
async def compose_messages(req: ComposeRequest) -> ComposeResponse:
    """Word the signals Django chose, per role. AIUnavailable/AIQuotaExceeded become 503/429 app-wide."""
    await asyncio.to_thread(assert_patient_consent, req.patient_id)
    try:
        return await compose(req)
    except ComposeInvalid as exc:
        logger.warning("[AgentRouter/compose] patient=%s unusable reply: %s", req.patient_id, exc)
        raise HTTPException(status_code=502, detail="Unusable model reply")
