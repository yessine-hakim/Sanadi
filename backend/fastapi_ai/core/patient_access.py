from __future__ import annotations

import logging

from fastapi import HTTPException, status

from core.audit import record_access
from core.db import get_connection_pool

logger = logging.getLogger(__name__)


def _doctor_linked_to_patient(doctor_id: int, patient_id: int) -> bool:
    pool = get_connection_pool()
    if pool is None:
        logger.warning(
            "patient_access: DB pool unavailable, denying doctor=%s patient=%s", doctor_id, patient_id
        )
        return False
    with pool.connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT 1 FROM users_patientdoctorlink l
                JOIN users_doctorprofile d ON d.user_id = l.doctor_id AND d.is_verified
                WHERE l.doctor_id = %s AND l.patient_id = %s
                LIMIT 1
                """,
                (doctor_id, patient_id),
            )
            return cur.fetchone() is not None


def _caregiver_linked_to_patient(caregiver_id: int, patient_id: int) -> bool:
    pool = get_connection_pool()
    if pool is None:
        logger.warning(
            "patient_access: DB pool unavailable, denying caregiver=%s patient=%s", caregiver_id, patient_id
        )
        return False
    with pool.connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT 1 FROM documents_patientcaregiverlink
                WHERE caregiver_id = %s AND patient_id = %s AND status = 'accepted'
                LIMIT 1
                """,
                (caregiver_id, patient_id),
            )
            return cur.fetchone() is not None


def claim_user_id(claims: dict) -> int:
    try:
        return int(claims.get("user_id") or claims.get("sub") or 0)
    except (TypeError, ValueError):
        return 0


def assert_patient_access(claims: dict, patient_id: int) -> None:
    """Verify the authenticated actor may act on/read this patient's data.

    Mirrors django_app/users/access.py's relationship check (pinned by
    backend/contract_tests/test_patient_access_parity.py): patients may
    only touch their own id, and doctors/caregivers need a real (accepted, for
    caregivers) link row -- the JWT role alone is not sufficient, since any
    doctor/caregiver account could otherwise reach any patient's data by id.

    Third-party access and every denial are written to the audit log (core/audit.py).
    """
    try:
        _check_access(claims, patient_id)
    except HTTPException:
        record_access(claims, patient_id, "denied")
        raise
    if str(claims.get("role") or "") != "patient":  # a patient's own access is not logged
        record_access(claims, patient_id, "allowed")


def _check_access(claims: dict, patient_id: int) -> None:
    role = str(claims.get("role") or "")
    actor_id = claim_user_id(claims)

    if role == "patient":
        if actor_id != patient_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN, detail="Patients may only access their own data"
            )
        return
    if role == "doctor":
        if not _doctor_linked_to_patient(actor_id, patient_id):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Doctor is not linked to this patient")
        return
    if role == "caregiver":
        if not _caregiver_linked_to_patient(actor_id, patient_id):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN, detail="Caregiver is not linked to this patient"
            )
        return
    raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Insufficient permissions")
