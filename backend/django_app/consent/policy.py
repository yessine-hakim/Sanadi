from django.db import transaction

from .models import ConsentRecord

Kind = ConsentRecord.Kind

CURRENT_VERSION = "2026-10-v1"  # keep identical to FastAPI core/consent.py (a contract test checks)

REQUIRED: dict[str, tuple[str, ...]] = {
    "patient": (Kind.AI_PROCESSING,),
    "doctor": (Kind.PROFESSIONAL_TERMS,),
    "caregiver": (Kind.PROFESSIONAL_TERMS,),
}
OPTIONAL: dict[str, tuple[str, ...]] = {
    "patient": (Kind.CAMERA, Kind.VOICE),
}


class ConsentError(Exception):
    def __init__(self, kinds):
        super().__init__(", ".join(kinds))
        self.kinds = list(kinds)


def allowed_kinds(role):
    return tuple(REQUIRED.get(role, ())) + tuple(OPTIONAL.get(role, ()))


def latest(user_id, kind):
    return ConsentRecord.objects.filter(user_id=user_id, kind=kind).first()


def _counts(row, kind):
    if row is None or not row.granted:
        return False
    # A required kind must be re-granted after a version bump; an optional one carries over.
    required = any(kind in kinds for kinds in REQUIRED.values())
    return row.version == CURRENT_VERSION or not required


def has(user_id, kind):
    return _counts(latest(user_id, kind), kind)


def missing_required(user):
    return [k for k in REQUIRED.get(user.role, ()) if not has(user.id, k)]


def required_ok(user):
    return user.is_superuser or not missing_required(user)  # role defaults to "patient", so admins need the bypass


def apply_grants(user, grants):
    allowed = allowed_kinds(user.role)
    bad = [k for k in grants if k not in allowed]
    if bad:
        raise ConsentError(bad)
    with transaction.atomic():
        grants = dict(grants)
        ai_on = grants.get(Kind.AI_PROCESSING, has(user.id, Kind.AI_PROCESSING))
        if grants.get(Kind.AI_PROCESSING) is False:
            for k in (Kind.CAMERA, Kind.VOICE):
                if k in allowed and grants.get(k) is not True and has(user.id, k):
                    grants[k] = False
        bad = [k for k in (Kind.CAMERA, Kind.VOICE) if grants.get(k) and not ai_on]
        if bad:
            raise ConsentError(bad)
        for kind, value in grants.items():
            row = latest(user.id, kind)
            if row is None and not value:
                continue  # no prior row already means not granted
            if row is None or (row.granted, row.version) != (value, CURRENT_VERSION):
                ConsentRecord.objects.create(user=user, kind=kind, granted=value, version=CURRENT_VERSION)
