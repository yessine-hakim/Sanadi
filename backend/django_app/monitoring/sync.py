"""Keep the profile's HbA1c and fasting glucose current: the FastAPI risk fusion reads those two fields."""
from decimal import Decimal

from users.models import PatientProfile

from .labs import canonicalize
from .models import GlucoseReading, PatientLabResult


def _latest_hba1c(patient_id: int) -> Decimal | None:
    """Newest plausible HbA1c by observation date (not upload order), so a late-uploaded old report cannot win."""
    best = None
    rows = PatientLabResult.objects.filter(patient_id=patient_id, numeric_value__isnull=False).values_list(
        "test_name", "numeric_value", "unit", "observed_at", "created_at"
    )
    for name, value, unit, observed_at, created_at in rows:
        canon = canonicalize(name, value, unit)
        if canon is None or canon[0] != "hba1c":
            continue
        when = observed_at or created_at
        if best is None or when > best[0]:
            best = (when, canon[1])
    return None if best is None else Decimal(str(round(best[1], 2)))


def sync_profile(patient_id: int, *, hba1c: bool = True, glucose: bool = True, deleted_mg_dl: int | None = None) -> None:
    """Each flag gates its own field, so a trigger touches only the value it just changed (the patient may have typed the other).

    deleted_mg_dl: the fasting reading just deleted. When none is left and the profile still holds that value, it is unset."""
    profile = PatientProfile.objects.filter(user_id=patient_id).first()
    if profile is None:
        return  # never create a profile here
    changed = []

    latest_hba1c = _latest_hba1c(patient_id) if hba1c else None
    if latest_hba1c is not None and profile.hba1c_level != latest_hba1c:
        profile.hba1c_level = latest_hba1c
        changed.append("hba1c_level")

    fasting = (
        GlucoseReading.objects.filter(patient_id=patient_id, context=GlucoseReading.Context.FASTING)
        .order_by("-measured_at")
        .values_list("mg_dl", flat=True)
        .first()
        if glucose
        else None
    )
    if glucose and fasting is None and deleted_mg_dl is not None and profile.blood_glucose_level == deleted_mg_dl:
        profile.blood_glucose_level = None
        changed.append("blood_glucose_level")
    elif fasting is not None and profile.blood_glucose_level != fasting:
        profile.blood_glucose_level = fasting
        changed.append("blood_glucose_level")

    if changed:
        profile.save(update_fields=changed)
