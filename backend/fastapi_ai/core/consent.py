from __future__ import annotations

import logging

from fastapi import HTTPException, status

from core.db import get_connection_pool
from core.patient_access import claim_user_id

logger = logging.getLogger(__name__)

CURRENT_VERSION = "2026-10-v1"  # keep identical to Django consent/policy.py (a contract test checks)
REQUIRED_KINDS = frozenset({"ai_processing", "professional_terms"})


def _latest(user_id: int, kind: str) -> tuple[bool, str] | None:
    pool = get_connection_pool()
    if pool is None:
        raise RuntimeError("DB pool unavailable")
    with pool.connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT granted, version FROM consent_consentrecord"
                " WHERE user_id = %s AND kind = %s ORDER BY created_at DESC, id DESC LIMIT 1",
                (user_id, kind),
            )
            row = cur.fetchone()
    return None if row is None else (bool(row[0]), str(row[1]))


def consent_granted(user_id: int, kind: str) -> bool:
    """Same rule as Django consent/policy.py: a required kind must be at the current version. Fails closed."""
    try:
        row = _latest(user_id, kind)
    except Exception as exc:
        logger.warning("consent: lookup failed for kind=%s (%s), denying", kind, type(exc).__name__)
        return False
    if row is None or not row[0]:
        return False
    return row[1] == CURRENT_VERSION or kind not in REQUIRED_KINDS


def _require(checks: list[tuple[int, str]]) -> None:
    missing = [kind for user_id, kind in checks if not consent_granted(user_id, kind)]
    if missing:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail={"code": "consent_required", "missing": missing}
        )


def assert_consent(claims: dict, patient_id: int | None = None, extra: tuple[str, ...] = ()) -> None:
    role = str(claims.get("role") or "")
    actor = claim_user_id(claims)
    checks: list[tuple[int, str]] = []
    if role in ("doctor", "caregiver"):
        checks.append((actor, "professional_terms"))
        target = patient_id
    else:  # patient and service act on the token user unless a patient is named
        target = patient_id or actor
    if target is not None:  # a token with no user id checks user 0, which has no row, so it denies
        checks += [(target, "ai_processing"), *((target, kind) for kind in extra)]
    _require(checks)


def assert_patient_consent(patient_id: int) -> None:
    _require([(patient_id, "ai_processing")])
