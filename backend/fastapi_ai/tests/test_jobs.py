import logging
import socket
import threading
import time
from contextlib import contextmanager
from datetime import datetime
from unittest.mock import MagicMock

import pytest

from core import jobs
from psychology import repositories
from psychology.schemas import CrisisEvent


def test_enqueue_sends_by_name(monkeypatch):
    client = MagicMock()
    monkeypatch.setattr(jobs, "_client", lambda: client)
    jobs.enqueue(jobs.COORDINATE_PATIENT, 7, "crisis")
    client.send_task.assert_called_once_with("monitoring.coordinate_patient", args=[7, "crisis"])


def test_enqueue_swallows_broker_errors(monkeypatch, caplog):
    client = MagicMock()
    client.send_task.side_effect = ConnectionError("redis down")
    monkeypatch.setattr(jobs, "_client", lambda: client)
    with caplog.at_level(logging.WARNING, logger=jobs.logger.name):
        jobs.enqueue(jobs.COORDINATE_PATIENT, 7, "crisis")
    assert any(r.levelno == logging.WARNING for r in caplog.records)


def test_enqueue_rejects_unpublished_task_name():
    with pytest.raises(ValueError):
        jobs.enqueue("not.a.published.task", 1)


def test_enqueue_fails_fast_when_broker_is_down(monkeypatch, caplog):
    with socket.socket() as sock:  # bind then close: a free port with nothing listening
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    monkeypatch.setattr(jobs.settings, "redis_url", f"redis://127.0.0.1:{port}/0")
    jobs._client.cache_clear()
    try:
        with caplog.at_level(logging.WARNING, logger=jobs.logger.name):
            started = time.monotonic()
            jobs.enqueue(jobs.COORDINATE_PATIENT, 7, "crisis")
            elapsed = time.monotonic() - started
    finally:
        jobs._client.cache_clear()
    assert elapsed < 4
    assert any(r.levelno == logging.WARNING for r in caplog.records)


class _Cursor:
    def execute(self, *a, **k): ...
    def __enter__(self): return self
    def __exit__(self, *a): return False


class _Conn:
    def cursor(self, *a, **k): return _Cursor()
    def commit(self): ...
    def __enter__(self): return self
    def __exit__(self, *a): return False


class _Pool:
    @contextmanager
    def connection(self):
        yield _Conn()


def test_crisis_store_enqueues_instead_of_thread(monkeypatch):
    def no_thread(*a, **k):
        raise AssertionError("threading.Thread must not be used")

    monkeypatch.setattr(threading, "Thread", no_thread)
    enqueue = MagicMock()
    monkeypatch.setattr(repositories, "enqueue", enqueue)
    event = CrisisEvent(
        id="11111111-1111-1111-1111-111111111111", patient_id=9, session_id="s",
        probability=0.9, action_taken="alert", created_at=datetime(2026, 1, 1),
    )
    repositories.PsqlCrisisStore(_Pool()).add(event)
    enqueue.assert_called_once_with(jobs.COORDINATE_PATIENT, 9, "crisis")


def test_therapy_session_coordination_enqueues(monkeypatch):
    enqueue = MagicMock()
    monkeypatch.setattr(repositories, "enqueue", enqueue)
    repositories.spawn_therapy_session_coordination("5")
    enqueue.assert_called_once_with(jobs.COORDINATE_PATIENT, 5, "therapy_session")
