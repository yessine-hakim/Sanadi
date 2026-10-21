"""One detector per signal kind. Each reads Django models only and returns what it found."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from django.db.models.functions import Coalesce

from coordination.policy import LOOKBACK_DAYS, SKIP_THRESHOLD
from monitoring.models import PatientLabResult, RiskAssessment
from nutrition.models import ExerciseSession, Meal
from psychology.models import EmotionAssessment, PsychologyCrisisEvent, PsychologySession


@dataclass(frozen=True)
class Detected:
    kind: str
    key: str
    facts: dict[str, dict]  # only the roles in policy.AUDIENCES[kind]


def detect_crisis(patient, since: datetime, now: datetime) -> list[Detected]:
    events = PsychologyCrisisEvent.objects.filter(patient=patient, acknowledged_at__isnull=True, created_at__gte=since)
    out = []
    for e in events:
        specifics = {"probability": e.probability, "action_taken": e.action_taken}
        out.append(Detected("crisis", str(e.id), {
            "patient": specifics, "doctor": specifics, "caregiver": {"distress": "crisis"},
        }))
    return out


def detect_risk(patient, since: datetime, now: datetime) -> list[Detected]:
    latest = list(RiskAssessment.objects.filter(patient=patient).order_by("-assessed_at", "-id")[:2])
    if not latest or latest[0].assessed_at < since:
        return []
    newest = latest[0]
    before = latest[1].tier if len(latest) > 1 else "low"  # no previous assessment counts as low
    specifics = {"tier": newest.tier, "score": newest.score, "drivers": newest.drivers}
    if newest.tier == "critical" and before != "critical":
        return [Detected("risk_critical", str(newest.id), {
            "patient": specifics, "doctor": specifics, "caregiver": {"tier_label": "critical"},
        })]
    if newest.tier == "high" and before == "low":
        return [Detected("risk_up", str(newest.id), {"patient": specifics, "doctor": specifics})]
    return []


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


def detect_therapy_summary(patient, since: datetime, now: datetime) -> list[Detected]:
    sessions = PsychologySession.objects.filter(
        patient=patient, ended_at__gte=since, session_summary_json__isnull=False
    )
    out = []
    for s in sessions:
        summary = s.session_summary_json if isinstance(s.session_summary_json, dict) else {}
        themes = summary.get("themes") or []
        out.append(Detected("therapy_summary", str(s.session_id), {
            "caregiver": {"themes": themes},
            "doctor": {
                "themes": themes,
                "techniques": summary.get("techniques_used") or [],
                "risk_flags": summary.get("risk_flags") or [],
            },
        }))
    return out


DETECTORS = (
    detect_crisis,
    detect_risk,
    detect_lab_out_of_range,
    detect_adherence_drop,
    detect_high_distress,
    detect_therapy_summary,
)


def detect_all(patient, now: datetime) -> list[Detected]:
    since = now - timedelta(days=LOOKBACK_DAYS)
    return [found for detect in DETECTORS for found in detect(patient, since, now)]
