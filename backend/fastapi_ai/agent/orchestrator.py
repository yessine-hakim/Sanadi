"""Orchestrator — pure Python coordinator (no MCP, no subprocess).

Sequence:
  1. ContextAgent      — parallel DB reads -> PatientContext.
  2. Cooldown guard     — cheap read to skip the reasoner in the common case.
  3. RiskReasonerAgent — LLM reasoning -> ReasoningOutput.
  4. Cooldown claim     — atomic, closes the race right before a real dispatch.
  5. DispatchAgent      — deterministic recipient routing + DB writes.

Cooldown: cron/manual triggers (with no open crisis) skip if the patient was
already dispatched to within COOLDOWN_MINUTES; crisis/nutrition_skip/
therapy_session always run regardless of cooldown.
"""

from __future__ import annotations

import asyncio
import logging

from agent import cooldown
from agent.agents import context_agent, dispatch_agent, risk_reasoner_agent
from agent.schemas import CoordinateResponse

logger = logging.getLogger(__name__)

_NO_COOLDOWN_GATE = {"nutrition_skip", "crisis", "therapy_session"}
_FORCE_DISPATCH = {"manual", "nutrition_skip", "crisis", "therapy_session"}


async def run_coordination(patient_id: int, trigger: str) -> CoordinateResponse:
    logger.info("[Orchestrator] START patient=%s trigger=%s", patient_id, trigger)

    # ── Step 1: gather context ────────────────────────────────────────────────
    ctx = await context_agent.run(patient_id)

    # ── Step 2: cooldown guard (cheap, non-atomic — skips the reasoner in the
    #    common uncontested case; the real gate is the atomic claim in step 4) ─
    open_crisis = int((ctx.psychology or {}).get("open_crisis") or 0)
    cooldown_gated = open_crisis <= 0 and trigger not in _NO_COOLDOWN_GATE
    if cooldown_gated:
        last_run = await asyncio.to_thread(cooldown.read_last_run, patient_id)
        if not cooldown.is_cooled_down(last_run):
            logger.info("[Orchestrator] SKIPPED patient=%s reason=cooldown last_run=%s", patient_id, last_run)
            return CoordinateResponse(
                status="skipped",
                patient_id=patient_id,
                messages_dispatched=0,
                trigger=trigger,
                risk_tier=None,
                skipped_reason=f"cooldown: last run {last_run}",
            )

    # ── Step 3: reason ─────────────────────────────────────────────────────────
    reasoning = await risk_reasoner_agent.run(ctx, trigger)

    if not reasoning.should_dispatch and trigger not in _FORCE_DISPATCH:
        logger.info(
            "[Orchestrator] NO DISPATCH patient=%s tier=%s",
            patient_id, reasoning.risk_tier,
        )
        return CoordinateResponse(
            status="ok",
            patient_id=patient_id,
            messages_dispatched=0,
            trigger=trigger,
            risk_tier=reasoning.risk_tier,
            skipped_reason="signals within normal range",
        )

    # ── Step 4: atomic cooldown claim (gated triggers only) ─────────────────────
    # Closes the read-then-write race: two concurrent gated runs for the same
    # patient can no longer both pass step 2 and both dispatch.
    if cooldown_gated:
        claimed = await asyncio.to_thread(cooldown.try_claim_run, patient_id, trigger)
        if not claimed:
            logger.info("[Orchestrator] SKIPPED patient=%s reason=concurrent cooldown claim", patient_id)
            return CoordinateResponse(
                status="skipped",
                patient_id=patient_id,
                messages_dispatched=0,
                trigger=trigger,
                risk_tier=reasoning.risk_tier,
                skipped_reason="cooldown: concurrent run already claimed",
            )

    # ── Step 5: dispatch ──────────────────────────────────────────────────────
    result = await dispatch_agent.run(reasoning, ctx.care_team, trigger)

    # Exempt triggers never claim the cooldown window up front (they must always
    # run), so stamp it now for audit + so a later gated trigger backs off.
    if not cooldown_gated:
        await asyncio.to_thread(cooldown.record_run, patient_id, trigger)

    logger.info(
        "[Orchestrator] DONE patient=%s dispatched=%s recipients=%s",
        patient_id, result.messages_dispatched, result.recipients,
    )
    return CoordinateResponse(
        status="ok",
        patient_id=patient_id,
        messages_dispatched=result.messages_dispatched,
        trigger=trigger,
        risk_tier=reasoning.risk_tier,
    )
