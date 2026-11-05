"""Every coordination rule and constant: who hears about what, and how urgent it is."""
from __future__ import annotations

from datetime import timedelta

from coordination.models import CoordinationSignal

LOOKBACK_DAYS = 7
GLUCOSE_LOW_WINDOW = timedelta(hours=24)  # a severe low older than this is no longer an emergency
GLUCOSE_HIGH_MIN_READINGS = 3
GLUCOSE_HIGH_MIN_PCT = 5  # of all readings in the lookback, strictly more
SKIP_THRESHOLD = 3
COMPOSE_TIMEOUT = {"urgent": 30.0, "digest": 60.0}  # seconds to wait for FastAPI wording

LEVELS: dict[str, str] = {
    "crisis": "urgent",
    "risk_critical": "urgent",
    "review_requested": "urgent",
    "glucose_low": "urgent",
    "risk_up": "notable",
    "lab_out_of_range": "notable",
    "adherence_drop": "notable",
    "high_distress": "notable",
    "therapy_summary": "notable",
    "glucose_high": "notable",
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
    "glucose_low": _ALL,
    "glucose_high": frozenset({"patient", "doctor"}),
}

URGENT_TITLES = {
    "crisis": "Urgent: crisis support",
    "review_requested": "Urgent: clinician review requested",
    "risk_critical": "Urgent: risk is now critical",
    "glucose_low": "Urgent: very low glucose reading",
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


def urgent_title_key(signals) -> str:
    kinds = {s.kind for s in signals}
    return next(k for k in URGENT_TITLES if k in kinds)


def urgent_title(signals) -> str:
    return URGENT_TITLES[urgent_title_key(signals)]
