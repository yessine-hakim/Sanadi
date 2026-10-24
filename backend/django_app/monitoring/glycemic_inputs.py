"""Database facts the ADA glycemic classifier and its callers need: dated tests, the meter nudge, the screening line.

Meter and CGM readings are never tests: only lab results and the patient's profile values are."""
from datetime import date, datetime, time, timedelta
from statistics import median

from django.utils import timezone

from users.models import GlucoseContext, PatientProfile

from .glycemic import Kind, Source, Test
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


def is_ogtt_name(test_name: str) -> bool:
    return bool(set(_tokens(test_name)) & {"ogtt", "hgpo", "75g"})


def _lab_tests(patient_id: int) -> list[Test]:
    tests = []
    for lab in PatientLabResult.objects.filter(patient_id=patient_id):
        canonical = canonicalize(lab.test_name, lab.numeric_value, lab.unit)
        if canonical is None:
            continue
        analyte, value = canonical
        # 2 decimals only clears float noise: coarser rounding pushes 47 mmol/mol (6.45 %) or 6.99 mmol/L
        # (125.93 mg/dL) up into the diabetes band
        value = round(value, 2)
        if analyte == "hba1c":
            kind = Kind.HBA1C
        elif analyte == "glucose" and is_fasting_name(lab.test_name):
            kind = Kind.FPG
        elif analyte == "glucose" and is_ogtt_name(lab.test_name):
            kind = Kind.OGTT2H
        else:
            continue  # a random glucose, or an analyte the classifier does not use
        on = timezone.localtime(lab.observed_at or lab.created_at).date()
        tests.append(Test(kind, value, on, Source.LAB))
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
