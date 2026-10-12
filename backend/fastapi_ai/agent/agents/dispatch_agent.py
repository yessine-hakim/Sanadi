"""DispatchAgent — deterministic recipient routing + direct DB dispatch.

Recipient rules are fixed, not model judgment: patient always gets
patient_nudge; each accepted caregiver gets caregiver_update when set; the
linked doctor gets doctor_summary when set. Messages are sent verbatim, so
this stage doesn't need an LLM. It previously ran a second Groq model in a
tool-calling loop purely to reproduce this if/else -- which is also why a
duplicate-tool-call dedup step existed (removed: routing straight from
`care_team` data can't double-emit a recipient the way a model occasionally
did).
"""

from __future__ import annotations

import asyncio
import logging

from agent import data_access
from agent.schemas import DispatchResult, ReasoningOutput

logger = logging.getLogger(__name__)

_TRIGGER_TITLES = {
    "nutrition_skip": "Meal Check-in",
    "therapy_session": "Therapy Session Summary",
    "crisis": "Crisis Support Alert",
}


def _title_for(trigger: str, risk_tier: str) -> str:
    if trigger in _TRIGGER_TITLES:
        return _TRIGGER_TITLES[trigger]
    if risk_tier in ("HIGH", "CRITICAL"):
        return "Health Alert"
    return "Care Coordinator Update"


def _build_calls(reasoning: ReasoningOutput, care_team: dict, trigger: str) -> list[dict]:
    doctor = care_team.get("doctor")
    caregivers = care_team.get("caregivers") or []
    title = _title_for(trigger, reasoning.risk_tier)

    calls: list[dict] = []
    if reasoning.patient_nudge:
        calls.append({
            "patient_id": reasoning.patient_id,
            "recipient_type": "patient",
            "message": reasoning.patient_nudge,
            "title": title,
        })

    if reasoning.caregiver_update and caregivers:
        seen_caregiver_ids: set[int] = set()
        for cg in caregivers:
            try:
                cg_id = int(cg.get("id"))
            except (TypeError, ValueError):
                continue
            if cg_id in seen_caregiver_ids:
                continue
            seen_caregiver_ids.add(cg_id)
            calls.append({
                "patient_id": reasoning.patient_id,
                "recipient_type": "caregiver",
                "recipient_id": cg_id,
                "message": reasoning.caregiver_update,
                "title": title,
            })

    if reasoning.doctor_summary and doctor:
        calls.append({
            "patient_id": reasoning.patient_id,
            "recipient_type": "doctor",
            "message": reasoning.doctor_summary,
            "title": title,
        })

    return calls


async def run(
    reasoning: ReasoningOutput,
    care_team: dict,
    trigger: str = "manual",
) -> DispatchResult:
    dispatched = 0
    recipients: list[str] = []

    for args in _build_calls(reasoning, care_team, trigger):
        result_data = await asyncio.to_thread(data_access.dispatch_update, **args)
        if result_data.get("ok"):
            dispatched += 1
            recipients.append(args["recipient_type"])
            logger.info(
                "[DispatchAgent] dispatched patient=%s recipient=%s family_update=%s health_alert=%s",
                args["patient_id"],
                args["recipient_type"],
                result_data.get("family_update_id"),
                result_data.get("health_alert_id"),
            )
        else:
            logger.warning(
                "[DispatchAgent] dispatch failed patient=%s recipient=%s error=%s",
                args["patient_id"], args["recipient_type"], result_data.get("error"),
            )

    return DispatchResult(
        patient_id=reasoning.patient_id,
        messages_dispatched=dispatched,
        recipients=recipients,
    )
