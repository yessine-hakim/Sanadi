import pytest
from pydantic import ValidationError

from core import patient_access
from core.internal_auth import require_internal_key
from psychology.schemas import CrisisAckRequest


class _Cursor:
    def __init__(self, row):
        self.row, self.sql = row, ""

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, sql, params=None):
        self.sql = sql

    def fetchone(self):
        return self.row


class _Conn:
    def __init__(self, cursor):
        self._cursor = cursor

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def cursor(self):
        return self._cursor


class _Pool:
    def __init__(self, cursor):
        self._cursor = cursor

    def connection(self, **_):
        return _Conn(self._cursor)


def test_doctor_link_query_requires_a_verified_profile(monkeypatch):
    cursor = _Cursor(row=None)
    monkeypatch.setattr(patient_access, "get_connection_pool", lambda: _Pool(cursor))
    assert patient_access._doctor_linked_to_patient(7, 3) is False
    sql = " ".join(cursor.sql.split())
    assert "JOIN users_doctorprofile" in sql
    assert "is_verified" in sql


def test_crisis_ack_requires_patient_id():
    with pytest.raises(ValidationError):
        CrisisAckRequest(event_id="evt-1")
    assert CrisisAckRequest(event_id="evt-1", patient_id=3).patient_id == 3


def test_kb_reindex_is_internal_only():
    from psychology.router import router

    route = next(r for r in router.routes if getattr(r, "path", "") == "/psychology/knowledge/reindex")
    assert require_internal_key in [d.call for d in route.dependant.dependencies]
