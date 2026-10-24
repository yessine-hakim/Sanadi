"""The patient's ADA glycemic status: computed from dated tests, stored for FastAPI, refreshed on events."""
from datetime import date

from django.db import transaction
from django.utils import timezone

from users.models import GlucoseContext, PatientProfile

from .glycemic import band, classify, near_cutoff
from .glycemic_inputs import gather_tests, meter_nudge, screening_line
from .models import GlycemicStatus
from .risk_refresh import trigger_fusion_refresh


def _entries(tests) -> list[dict]:
    return [
        {"kind": t.kind.value, "value": t.value, "on": t.on.isoformat(), "source": t.source.value, "band": band(t),
         "dated": t.dated}
        for t in tests
    ]


def current_status(patient_id: int, today: date | None = None) -> dict:
    today = today or timezone.localdate()
    tests, diagnosed = gather_tests(patient_id, today)
    profile = PatientProfile.objects.filter(user_id=patient_id).first()
    result = classify(tests, diagnosed=diagnosed, today=today)
    return {
        "category": result.category.value,
        "tier": result.tier,
        "discordant": result.discordant,
        "counted": _entries(result.counted),
        "ignored_profile": _entries(result.ignored_profile),
        "meter_nudge": meter_nudge(patient_id, today),
        "screening": screening_line(patient_id),
        "diagnosed": diagnosed,
        "near_cutoff": any(near_cutoff(t) for t in result.counted),
        "undated": any(not t.dated for t in result.counted),
        # Saved before profile values were dated: gather_tests ignores them until the patient saves them again.
        "undated_profile_values": bool(
            profile
            and profile.glycemic_values_updated_at is None
            and (
                profile.hba1c_level is not None
                or (
                    profile.blood_glucose_level is not None
                    and profile.blood_glucose_context in (GlucoseContext.FASTING, GlucoseContext.TWO_HOUR_OGTT)
                )
            )
        ),
    }


def update_glycemic_status(patient_id: int) -> GlycemicStatus:
    """Upsert the stored row (what FastAPI reads) without pinging FastAPI."""
    status = current_status(patient_id)
    evidence = {k: status[k] for k in ("counted", "ignored_profile", "discordant", "meter_nudge")}
    row, _ = GlycemicStatus.objects.update_or_create(
        patient_id=patient_id,
        defaults={
            "category": status["category"],
            "tier": status["tier"],
            "evidence": evidence,
            "computed_at": timezone.now(),
        },
    )
    return row


def refresh_glycemic_status(patient_id: int) -> GlycemicStatus:
    """Recompute and store the status, then ask FastAPI to recompute the tier. Never raises on FastAPI errors."""
    # shortcut: the stored tier changes only on a refresh event, so a test aging out of the 365-day window is
    # not reflected in the row until the next event; the live API computes fresh, so upgrade only if a reader
    # of the row needs expiry without an event (a daily Celery beat refresh).
    row = update_glycemic_status(patient_id)
    # on commit: inside the lab pipeline's transaction FastAPI must see the committed rows, and the HTTP call must
    # not hold that transaction open; in autocommit it runs immediately
    transaction.on_commit(lambda: trigger_fusion_refresh(patient_id))
    return row
