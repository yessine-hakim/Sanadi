import importlib.util

import psycopg_pool

from core import db
from core.config import settings


class _FakePool:
    instances: list = []

    def __init__(self, **kwargs):
        self.kwargs = kwargs
        self.closed = 0
        _FakePool.instances.append(self)

    def close(self):
        self.closed += 1


def _fresh_pool_state(monkeypatch):
    _FakePool.instances = []
    monkeypatch.setattr(psycopg_pool, "ConnectionPool", _FakePool)
    monkeypatch.setattr(db, "_pool", None)
    monkeypatch.setattr(db, "_pool_failed", False)


def test_psychology_has_no_second_pool():
    assert importlib.util.find_spec("psychology.db") is None


def test_pool_size_comes_from_settings(monkeypatch):
    _fresh_pool_state(monkeypatch)
    monkeypatch.setattr(settings, "db_pool_max_size", 3)

    pool = db.get_connection_pool()

    assert pool is _FakePool.instances[0]
    assert pool.kwargs["max_size"] == 3
    assert db.get_connection_pool() is pool  # lazy singleton


def test_pool_failure_returns_none(monkeypatch):
    _fresh_pool_state(monkeypatch)

    def boom(**_kwargs):
        raise RuntimeError("no database")

    monkeypatch.setattr(psycopg_pool, "ConnectionPool", boom)

    assert db.get_connection_pool() is None
    assert db.get_connection_pool() is None  # failure is remembered


def test_close_pool_is_idempotent(monkeypatch):
    _fresh_pool_state(monkeypatch)
    pool = db.get_connection_pool()

    db.close_pool()
    db.close_pool()

    assert pool.closed == 1
    assert db._pool is None
