import pytest
from fastapi import HTTPException

from core import consent

pytestmark = pytest.mark.real_consent

CUR = consent.CURRENT_VERSION


def _rows(monkeypatch, rows):
    """Replace the query layer: rows maps (user_id, kind) -> (granted, version)."""
    monkeypatch.setattr(consent, "_latest", lambda user_id, kind: rows.get((user_id, kind)))


def _missing(fn, *args, **kwargs):
    with pytest.raises(HTTPException) as exc:
        fn(*args, **kwargs)
    assert exc.value.status_code == 403
    assert exc.value.detail["code"] == "consent_required"
    return exc.value.detail["missing"]


def test_patient_needs_own_ai_consent(monkeypatch):
    patient = {"role": "patient", "user_id": 7}
    _rows(monkeypatch, {})
    assert _missing(consent.assert_consent, patient) == ["ai_processing"]
    _rows(monkeypatch, {(7, "ai_processing"): (True, CUR)})
    consent.assert_consent(patient)


def test_old_version_required_fails(monkeypatch):
    _rows(monkeypatch, {(7, "ai_processing"): (True, "2025-01-v0")})
    assert _missing(consent.assert_consent, {"role": "patient", "user_id": 7}) == ["ai_processing"]


def test_camera_extra(monkeypatch):
    _rows(monkeypatch, {(7, "ai_processing"): (True, CUR)})
    assert _missing(consent.assert_consent, {"role": "patient", "user_id": 7}, extra=("camera",)) == ["camera"]
    _rows(monkeypatch, {(7, "ai_processing"): (True, CUR), (7, "camera"): (True, "2025-01-v0")})
    consent.assert_consent({"role": "patient", "user_id": 7}, extra=("camera",))  # optional kind carries over


def test_doctor_needs_terms_and_patient_consent(monkeypatch):
    doctor = {"role": "doctor", "user_id": 3}
    _rows(monkeypatch, {(3, "professional_terms"): (True, CUR), (7, "ai_processing"): (False, CUR)})
    assert _missing(consent.assert_consent, doctor, patient_id=7) == ["ai_processing"]
    _rows(monkeypatch, {(7, "ai_processing"): (True, CUR)})
    assert _missing(consent.assert_consent, doctor) == ["professional_terms"]
    _rows(monkeypatch, {(3, "professional_terms"): (True, CUR), (7, "ai_processing"): (True, CUR)})
    consent.assert_consent(doctor, patient_id=7)


def test_service_uses_token_user_as_patient(monkeypatch):
    _rows(monkeypatch, {})
    assert _missing(consent.assert_consent, {"role": "service", "user_id": 7}) == ["ai_processing"]


def test_patient_consent_internal(monkeypatch):
    _rows(monkeypatch, {})
    assert _missing(consent.assert_patient_consent, 7) == ["ai_processing"]
    _rows(monkeypatch, {(7, "ai_processing"): (True, CUR)})
    consent.assert_patient_consent(7)


def test_fails_closed(monkeypatch):
    monkeypatch.setattr(consent, "get_connection_pool", lambda: None)
    assert consent.consent_granted(7, "ai_processing") is False

    class Boom:
        def connection(self):
            raise RuntimeError("db down")

    monkeypatch.setattr(consent, "get_connection_pool", lambda: Boom())
    assert consent.consent_granted(7, "ai_processing") is False
