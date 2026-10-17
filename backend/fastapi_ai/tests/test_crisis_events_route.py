"""/psychology/crisis/events returns one patient's events even when other patients have many newer ones."""

from datetime import datetime, timedelta, timezone

from fastapi import FastAPI
from fastapi.testclient import TestClient

from core.security import get_current_claims
from psychology import router as psychology_router
from psychology.schemas import CrisisEvent


class _CappedStore:
    """Mirrors PsqlCrisisStore.list: newest first, LIMIT 200, filtered by patient only when one is given."""

    def __init__(self, events):
        self._events = sorted(events, key=lambda e: e.created_at, reverse=True)

    def list(self, patient_id=None):
        rows = [e for e in self._events if patient_id is None or e.patient_id == patient_id]
        return rows[:200]


def _event(i, patient_id, created_at):
    return CrisisEvent(
        id=str(i), patient_id=patient_id, session_id="", probability=0.9, action_taken="escalated", created_at=created_at
    )


def test_patient_events_survive_more_than_200_newer_events_of_other_patients(monkeypatch):
    t0 = datetime(2026, 1, 1, tzinfo=timezone.utc)
    events = [_event(0, 5, t0)] + [_event(i, 9, t0 + timedelta(minutes=i)) for i in range(1, 202)]
    monkeypatch.setattr(psychology_router.service, "_crisis_events", _CappedStore(events))
    monkeypatch.setattr(psychology_router, "assert_patient_access", lambda claims, patient_id: None)

    app = FastAPI()
    app.include_router(psychology_router.router)
    app.dependency_overrides[get_current_claims] = lambda: {"role": "doctor", "user_id": 2}

    r = TestClient(app).get("/psychology/crisis/events", params={"patient_id": 5})

    assert r.status_code == 200
    assert [item["id"] for item in r.json()["items"]] == ["0"]
