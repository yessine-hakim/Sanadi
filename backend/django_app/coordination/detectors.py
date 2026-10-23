"""One detector per signal kind. Each reads Django models only and returns what it found."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from django.db.models.functions import Coalesce

from django.utils import timezone

from coordination.policy import (
    GLUCOSE_HIGH_MIN_PCT,
    GLUCOSE_HIGH_MIN_READINGS,
    GLUCOSE_LOW_WINDOW,
    LOOKBACK_DAYS,
    SKIP_THRESHOLD,
)
from monitoring.glucose import SEVERE_LOW, VERY_HIGH
from monitoring.models import GlucoseReading, PatientLabResult, RiskAssessment
from nutrition.models import ExerciseSession, Meal
from psychology.models import EmotionAssessment, PsychologyCrisisEvent, PsychologyProfile, PsychologySession


@dataclass(frozen=True)
class Detected:
    kind: str
    key: str
    facts: dict[str, dict]  # only the roles in policy.AUDIENCES[kind]


def detect_crisis(patient, since: datetime, now: datetime) -> list[Detected]:
    events = PsychologyCrisisEvent.objects.filter(patient=patient, acknowledged_at__isnull=True, created_at__gte=since)
    out = []
    for e in events:
        out.append(Detected("crisis", str(e.id), {
            "patient": {"action_taken": e.action_taken},  # no probability: the patient is never quoted a number
            "doctor": {"probability": e.probability, "action_taken": e.action_taken},
            "caregiver": {"distress": "crisis"},
        }))
    return out


_TIER_RANK = {"low": 0, "moderate": 1, "high": 2, "critical": 3}  # as FastAPI monitoring/services/persistence.py


def detect_risk(patient, since: datetime, now: datetime) -> list[Detected]:
    # Every step in the window is checked against its predecessor, so no transition is lost between runs.
    recent = list(RiskAssessment.objects.filter(patient=patient, assessed_at__gte=since).order_by("assessed_at", "id"))
    if not recent:
        return []
    before = (
        RiskAssessment.objects.filter(patient=patient, assessed_at__lt=since).order_by("-assessed_at", "-id").first()
    )
    previous = before.tier if before else "low"  # no previous assessment counts as low
    out = []
    for a in recent:
        specifics = {"tier": a.tier, "score": a.score, "drivers": a.drivers}
        if a.tier == "critical" and previous != "critical":
            out.append(Detected("risk_critical", str(a.id), {
                "patient": specifics, "doctor": specifics, "caregiver": {"tier_label": "critical"},
            }))
        elif a.tier == "high" and _TIER_RANK.get(previous, 0) < _TIER_RANK["high"]:
            out.append(Detected("risk_up", str(a.id), {"patient": specifics, "doctor": specifics}))
        previous = a.tier
    return out


def detect_lab_out_of_range(patient, since: datetime, now: datetime) -> list[Detected]:
    labs = PatientLabResult.objects.annotate(seen=Coalesce("observed_at", "created_at")).filter(
        patient=patient, is_out_of_range=True, seen__gte=since
    )
    out = []
    for lab in labs:
        facts = {"test": lab.test_name, "value": lab.value, "unit": lab.unit, "reference_range": lab.reference_range}
        out.append(Detected("lab_out_of_range", str(lab.id), {"patient": facts, "doctor": facts}))
    return out


def detect_adherence_drop(patient, since: datetime, now: datetime) -> list[Detected]:
    exercises = ExerciseSession.objects.filter(patient=patient, status="skipped", scheduled_for__gte=since).count()
    # A meal's date is its plan's week_start + day_index (0-6), so plans starting 6+ days before `since` can't qualify.
    first_day = since.date()
    meals = sum(
        1
        for week_start, day in Meal.objects.filter(
            wellness_plan__patient=patient,
            status="skipped",
            wellness_plan__week_start__gte=first_day - timedelta(days=6),
        ).values_list("wellness_plan__week_start", "day_index")
        if week_start + timedelta(days=day) >= first_day
    )
    if exercises + meals < SKIP_THRESHOLD:
        return []
    iso = now.isocalendar()
    specifics = {"skipped_exercises": exercises, "skipped_meals": meals}
    return [Detected("adherence_drop", f"{iso.year}-W{iso.week:02d}", {
        "patient": specifics, "doctor": specifics, "caregiver": {"skips": exercises + meals},
    })]


def detect_high_distress(patient, since: datetime, now: datetime) -> list[Detected]:
    # Only the latest assessment counts: an earlier high that has since eased is no longer news.
    a = EmotionAssessment.objects.filter(patient=patient, assessed_at__gte=since).order_by("-assessed_at", "-id").first()
    if a is None or a.distress_level not in ("high", "crisis"):
        return []
    specifics = {"emotion": a.dominant_emotion, "distress_level": a.distress_level}
    return [Detected("high_distress", str(a.id), {
        "patient": specifics, "doctor": specifics, "caregiver": {"distress": a.distress_level},
    })]


def _emotion_labels(trail) -> list[str]:
    """Up to 3 distinct emotion labels from build_summary_dict's emotions_trail; labels only, never free text."""
    labels = [x for x in trail if isinstance(x, str) and x] if isinstance(trail, list) else []
    return list(dict.fromkeys(labels))[:3]


def detect_therapy_summary(patient, since: datetime, now: datetime) -> list[Detected]:
    sessions = PsychologySession.objects.filter(
        patient=patient, ended_at__gte=since, session_summary_json__isnull=False
    )
    out = []
    for s in sessions:
        summary = s.session_summary_json if isinstance(s.session_summary_json, dict) else {}
        themes = _emotion_labels(summary.get("emotions_trail"))
        out.append(Detected("therapy_summary", str(s.session_id), {
            "caregiver": {"themes": themes},
            "doctor": {
                "last_state": summary.get("last_state"),
                "techniques_used": summary.get("techniques_used") or [],
                "risk_flags": summary.get("risk_flags") or [],
                "themes": themes,
            },
        }))
    return out


def detect_review_requested(patient, since: datetime, now: datetime) -> list[Detected]:
    # Keyed by request time alone, not windowed or gated on the lock: a close can clear the lock before this runs,
    # a sent key is a no-op (signal unique key), and a re-request is a new case.
    profile = PsychologyProfile.objects.filter(user=patient, physician_review_requested_at__isnull=False).first()
    if profile is None:
        return []
    return [Detected("review_requested", profile.physician_review_requested_at.isoformat(), {
        "patient": {}, "doctor": {"source": "session_summary"},
    })]


def glucose_hour_key(at: datetime) -> str:
    """The signal key of a low: the local date and hour, so one signal per hour however many readings."""
    return timezone.localtime(at).strftime("%Y-%m-%dT%H")


def detect_glucose_low(patient, since: datetime, now: datetime) -> list[Detected]:
    lowest: dict[str, int] = {}
    rows = GlucoseReading.objects.filter(
        patient=patient, mg_dl__lt=SEVERE_LOW, measured_at__gte=now - GLUCOSE_LOW_WINDOW
    ).values_list("measured_at", "mg_dl")
    for at, mg_dl in rows:
        key = glucose_hour_key(at)
        lowest[key] = min(mg_dl, lowest.get(key, mg_dl))
    return [
        Detected("glucose_low", key, {
            "patient": {"mg_dl": mg_dl}, "doctor": {"mg_dl": mg_dl},
            "caregiver": {"glucose": "very_low"},  # caregivers never see the number
        })
        for key, mg_dl in sorted(lowest.items())
    ]


def detect_glucose_high(patient, since: datetime, now: datetime) -> list[Detected]:
    values = list(GlucoseReading.objects.filter(patient=patient, measured_at__gte=since).values_list("mg_dl", flat=True))
    over = sum(1 for v in values if v > VERY_HIGH)
    if over < GLUCOSE_HIGH_MIN_READINGS or 100 * over <= GLUCOSE_HIGH_MIN_PCT * len(values):
        return []
    iso = now.isocalendar()
    specifics = {"readings_over_250": over, "pct_over_250": round(100 * over / len(values), 1)}
    return [Detected("glucose_high", f"{iso.year}-W{iso.week:02d}", {"patient": specifics, "doctor": specifics})]


DETECTORS = (
    detect_crisis,
    detect_risk,
    detect_lab_out_of_range,
    detect_adherence_drop,
    detect_high_distress,
    detect_therapy_summary,
    detect_review_requested,
    detect_glucose_low,
    detect_glucose_high,
)


def detect_all(patient, now: datetime) -> list[Detected]:
    since = now - timedelta(days=LOOKBACK_DAYS)
    return [found for detect in DETECTORS for found in detect(patient, since, now)]
