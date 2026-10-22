"""Every coordination rule and constant: who hears about what, and how urgent it is."""
from __future__ import annotations

from coordination.models import CoordinationSignal

LOOKBACK_DAYS = 7
SKIP_THRESHOLD = 3
COMPOSE_TIMEOUT = {"urgent": 30.0, "digest": 60.0}  # seconds to wait for FastAPI wording

LEVELS: dict[str, str] = {
    "crisis": "urgent",
    "risk_critical": "urgent",
    "review_requested": "urgent",
    "risk_up": "notable",
    "lab_out_of_range": "notable",
    "adherence_drop": "notable",
    "high_distress": "notable",
    "therapy_summary": "notable",
}

_ALL = frozenset({"patient", "caregiver", "doctor"})
AUDIENCES: dict[str, frozenset[str]] = {
    "crisis": _ALL,
    "risk_critical": _ALL,
    "review_requested": frozenset({"patient", "doctor"}),
    "adherence_drop": _ALL,
    "high_distress": _ALL,
    "risk_up": frozenset({"patient", "doctor"}),
    "lab_out_of_range": frozenset({"patient", "doctor"}),
    "therapy_summary": frozenset({"caregiver", "doctor"}),
}

URGENT_TITLES = {
    "crisis": "Urgent: crisis support",
    "review_requested": "Urgent: clinician review requested",
    "risk_critical": "Urgent: risk is now critical",
}
DIGEST_TITLE = "Daily care summary"


def select(signals: list[CoordinationSignal], reason: str) -> tuple[list, list]:
    """Split into (urgent, notable); an event run never sends notable signals."""
    urgent = [s for s in signals if s.level == "urgent"]
    notable = [] if reason == "event" else [s for s in signals if s.level != "urgent"]
    return urgent, notable


def roles_payload(signals, *, has_doctor: bool, has_caregivers: bool) -> dict[str, list[dict] | None]:
    available = {"patient": True, "caregiver": has_caregivers, "doctor": has_doctor}
    payload = {}
    for role, ok in available.items():
        items = [{"kind": s.kind, "facts": s.facts[role]} for s in signals if role in s.facts]
        payload[role] = items if ok and items else None
    return payload


def urgent_title(signals) -> str:
    kinds = {s.kind for s in signals}
    return URGENT_TITLES[next(k for k in URGENT_TITLES if k in kinds)]
