"""Database facts the ADA glycemic classifier and its callers need: dated tests, the meter nudge, the screening line.

Meter and CGM readings are never tests: only lab results and the patient's profile values are."""
from datetime import date, datetime, time, timedelta
from statistics import median

from django.utils import timezone

from users.models import GlucoseContext, PatientProfile

from .glycemic import WINDOW_DAYS, Kind, Source, Test
from .labs import _tokens, canonicalize
from .models import GlucoseReading, PatientLabResult

NUDGE_DAYS = 14
NUDGE_MEDIAN_MG_DL = 126
SCREENING_AGE = 35
SCREENING_BMI = 25


FASTING_WORDS = {"fasting", "fpg", "fbg", "jeun"}
NOT_FASTING_WORDS = {"non", "not", "random", "postprandial", "pp", "post"}


def is_fasting_name(test_name: str) -> bool:
    words = set(_tokens(test_name))
    return bool(words & FASTING_WORDS) and not words & NOT_FASTING_WORDS


OGTT_WORDS = {"ogtt", "hgpo", "75g"}
OGTT_PAIRS = {("75", "g")}
TWO_HOUR_WORDS = {"2h", "120", "t120", "120min", "2hpg", "2hr"}
TWO_HOUR_PAIRS = {("2", "h"), ("2", "heures"), ("2", "hour"), ("2", "hours"), ("2", "hr")}
TWO_HOUR_TRIPLES = {("2", "0", "h")}  # "2,0 h"
# never a bare "0": "0,5 h" (the 30-minute point) tokenizes as 0, 5, h
BASELINE_WORDS = {"t0", "0min"}
BASELINE_PAIRS = {("t", "0"), ("0", "min")}


def glucose_kind(test_name: str) -> Kind | None:
    """The ADA test a lab glucose name stands for; None for a random glucose or an OGTT point ADA does not use."""
    t = _tokens(test_name)
    words = set(t)
    pairs = set(zip(t, t[1:]))
    if not words & OGTT_WORDS and not OGTT_PAIRS & pairs:
        return Kind.FPG if is_fasting_name(test_name) else None
    if words & TWO_HOUR_WORDS or TWO_HOUR_PAIRS & pairs or TWO_HOUR_TRIPLES & set(zip(t, t[1:], t[2:])):
        return Kind.OGTT2H
    # the OGTT baseline is a fasting sample; T30, T60, 1 h or 90 min are not ADA criteria
    return Kind.FPG if words & BASELINE_WORDS or BASELINE_PAIRS & pairs or is_fasting_name(test_name) else None


def _lab_tests(patient_id: int) -> list[Test]:
    tests = []
    for lab in PatientLabResult.objects.filter(patient_id=patient_id).select_related("source_document"):
        canonical = canonicalize(lab.test_name, lab.numeric_value, lab.unit)
        if canonical is None:
            continue
        analyte, value = canonical
        # HbA1c to 2 decimals, so 47 mmol/mol (6.45 %) stays below 6.5; glucose to 1 decimal of mg/dL, so ADA's
        # mmol/L cut-offs land in their band (11.1 mmol/L is 199.98, read as 200.0) and 6.99 mmol/L stays 125.9
        value = round(value, 2 if analyte == "hba1c" else 1)
        if analyte == "hba1c":
            kind = Kind.HBA1C
        else:
            kind = glucose_kind(lab.test_name) if analyte == "glucose" else None
        if kind is None:
            continue  # a random glucose, an unused OGTT point, or an analyte the classifier does not use
        on = timezone.localtime(lab.observed_at or lab.created_at).date()
        # The pipeline stores an undated report's upload time as observed_at and flags the row; rows written before
        # the flag existed are recognised by observed_at equal to their document's upload time.
        dated = (
            lab.observed_at is not None
            and not (lab.raw_payload or {}).get("date_inferred")
            and lab.observed_at != lab.source_document.created_at
        )
        tests.append(Test(kind, value, on, Source.LAB, dated))
    return tests


def _profile_tests(profile: PatientProfile) -> list[Test]:
    if profile.glycemic_values_updated_at is None:
        return []
    on = timezone.localtime(profile.glycemic_values_updated_at).date()
    tests = []
    if profile.hba1c_level is not None:
        tests.append(Test(Kind.HBA1C, float(profile.hba1c_level), on, Source.PROFILE))
    kind = {GlucoseContext.FASTING: Kind.FPG, GlucoseContext.TWO_HOUR_OGTT: Kind.OGTT2H}.get(
        profile.blood_glucose_context
    )
    if profile.blood_glucose_level is not None and kind is not None:
        tests.append(Test(kind, float(profile.blood_glucose_level), on, Source.PROFILE))
    return tests


def gather_tests(patient_id: int, today: date) -> tuple[list[Test], bool]:
    """The patient's dated tests (none after `today`) and whether diabetes is already diagnosed."""
    profile = PatientProfile.objects.filter(user_id=patient_id).first()
    tests = _lab_tests(patient_id) + (_profile_tests(profile) if profile else [])
    return [t for t in tests if t.on <= today], bool(profile and profile.diabetes_diagnosed)


def latest_lab_test(patient_id: int, kind: Kind) -> Test | None:
    """The newest lab result of this kind inside the classifier's window. Undated rows count: for planning, any lab value beats none."""
    today = timezone.localdate()
    found = [
        t for t in _lab_tests(patient_id)
        if t.kind == kind and today - timedelta(days=WINDOW_DAYS) <= t.on <= today
    ]
    return max(found, key=lambda t: (t.on, t.dated), default=None)


def latest_lab_value(patient_id: int, kind: Kind) -> float | None:
    test = latest_lab_test(patient_id, kind)
    return test.value if test else None


def meter_nudge(patient_id: int, today: date) -> bool:
    """True when the median fasting meter reading of the last 14 days (today included) is 126 mg/dL or more."""
    start = timezone.make_aware(datetime.combine(today - timedelta(days=NUDGE_DAYS - 1), time.min))
    end = timezone.make_aware(datetime.combine(today + timedelta(days=1), time.min))
    values = list(
        GlucoseReading.objects.filter(
            patient_id=patient_id,
            context=GlucoseReading.Context.FASTING,
            measured_at__gte=start,
            measured_at__lt=end,
        ).values_list("mg_dl", flat=True)
    )
    return bool(values) and median(values) >= NUDGE_MEDIAN_MG_DL


def screening_line(patient_id: int) -> dict:
    """Why a patient with no diabetes test could be told that screening is worth asking about."""
    profile = PatientProfile.objects.filter(user_id=patient_id).first()
    reasons = []
    if profile:
        if profile.age is not None and profile.age >= SCREENING_AGE:
            reasons.append("age_35_plus")
        if profile.bmi is not None and profile.bmi >= SCREENING_BMI and (profile.hypertension or profile.heart_disease):
            reasons.append("bmi_25_plus_with_risk_factor")
    return {"suggested": bool(reasons), "reasons": reasons}
