from __future__ import annotations

import logging

import pytest

from core.vectors import vector_literal
from psychology import patient_memory
from psychology.patient_memory import PgPatientMemoryStore, build_memory_store
from psychology.storage import InMemoryMemoryStore


class _Cursor:
    def __init__(self, calls, fail, rows=()):
        self.calls, self.fail, self.rows = calls, fail, list(rows)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, sql, params=None):
        if self.fail:
            raise RuntimeError("boom")
        self.calls.append((sql, params))

    def fetchall(self):
        return self.rows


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
    def __init__(self, calls, fail=False, rows=()):
        self.calls, self.fail, self.rows = calls, fail, rows

    def connection(self, **_):
        return _Conn(_Cursor(self.calls, self.fail, self.rows))


@pytest.fixture
def store(monkeypatch):
    s = PgPatientMemoryStore()
    monkeypatch.setattr(s, "_vector", lambda text, user_id=None: [0.5, 0.25])
    return s


def test_vector_literal():
    assert vector_literal([1.0, 2.5]) == "[1.0,2.5]"
    with pytest.raises(ValueError):
        vector_literal([])
    with pytest.raises(ValueError):
        vector_literal([1.0, float("nan")])
    with pytest.raises(ValueError):
        vector_literal([float("inf")])


def test_append_inserts_one_row_with_truncated_text(store, monkeypatch):
    calls: list = []
    monkeypatch.setattr(patient_memory, "get_connection_pool", lambda: _Pool(calls))
    store.append(7, "x" * 9000, metadata={"created_at": 1700000000.0, "clinical_flag": "true", "session_number": 3})
    assert len(calls) == 1
    sql, params = calls[0]
    assert "INSERT INTO psychology_patientmemory" in sql
    assert params[0] == 7
    assert params[1] == "x" * 8000
    assert params[2] == vector_literal([0.5, 0.25])
    assert "true" not in params and True in params  # clinical_flag string coerced to bool


def test_append_coerces_none_metadata_to_empty_strings(store, monkeypatch):
    calls: list = []
    monkeypatch.setattr(patient_memory, "get_connection_pool", lambda: _Pool(calls))
    store.append(
        7,
        "note",
        metadata={"emotion_at_time": None, "memory_type": None, "session_id": None, "session_ended_at": "not a date"},
    )
    params = calls[0][1]
    assert None not in (params[4], params[7], params[8], params[11])  # the NOT NULL text columns
    assert params[4] == params[7] == params[8] == params[11] == ""
    assert params[6] is None  # unparseable session_ended_at becomes NULL


def test_store_errors_are_logged_without_text_and_swallowed(store, monkeypatch, caplog):
    monkeypatch.setattr(patient_memory, "get_connection_pool", lambda: _Pool([], fail=True))
    secret = "patient-confidential-text"
    with caplog.at_level(logging.DEBUG):
        store.append(7, secret)
        assert store.top(7, 3) == []
        assert store.search_by_message(7, secret, 3) == []
    assert caplog.records
    assert secret not in caplog.text


def test_blank_query_falls_back_to_top(store, monkeypatch):
    calls: list = []
    rows = [("newest",), ("older",)]
    monkeypatch.setattr(patient_memory, "get_connection_pool", lambda: _Pool(calls, rows=rows))
    assert store.search_by_message(7, "   ", 1) == ["newest"]
    assert len(calls) == 1 and "ORDER BY created_at DESC" in calls[0][0]


def test_build_memory_store_without_pool_is_in_process(monkeypatch):
    monkeypatch.setattr(patient_memory, "get_connection_pool", lambda: None)
    assert isinstance(build_memory_store(), InMemoryMemoryStore)
    monkeypatch.setattr(patient_memory, "get_connection_pool", lambda: _Pool([]))
    assert isinstance(build_memory_store(), PgPatientMemoryStore)
