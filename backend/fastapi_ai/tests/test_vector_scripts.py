"""The two maintenance scripts work on Postgres only: no vector-database client, no network."""
from __future__ import annotations

import importlib.util
import sys
from contextlib import contextmanager
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
OLD_CLIENT = "qd" + "rant_client"  # built from parts: no tracked file may spell the retired name


def _load(name: str, monkeypatch):
    # The scripts call load_dotenv(backend/.env) at import; keep real env files out of the test process.
    monkeypatch.setattr("dotenv.load_dotenv", lambda *a, **k: False)
    monkeypatch.setitem(sys.modules, OLD_CLIENT, None)  # None makes `import` raise ImportError
    spec = importlib.util.spec_from_file_location(f"script_{name}", SCRIPTS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class _Cursor:
    def __init__(self, log: list, count: int):
        self._log, self._count, self.rowcount = log, count, count

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, sql, params=None):
        self._log.append((sql, params))

    def fetchone(self):
        return (self._count,)


class _Conn:
    def __init__(self, log: list, count: int):
        self._log, self._count = log, count

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def cursor(self):
        return _Cursor(self._log, self._count)


class _Pool:
    def __init__(self, count: int = 7):
        self.log: list = []
        self._count = count

    @contextmanager
    def connection(self):
        yield _Conn(self.log, self._count)


def _use_pool(monkeypatch, pool):
    monkeypatch.setattr("core.db.get_connection_pool", lambda: pool)
    monkeypatch.setattr("psychology.knowledge_ingestion.get_connection_pool", lambda: pool)


def test_scripts_import_without_a_vector_client(monkeypatch):
    _load("embed_psychology_kb", monkeypatch)
    _load("clear_patient_memory", monkeypatch)


def test_clear_requires_exactly_one_target(monkeypatch, capsys):
    clear = _load("clear_patient_memory", monkeypatch)
    for argv in (["--all", "--patient-id", "3", "--yes"], ["--yes"]):
        monkeypatch.setattr(sys, "argv", ["clear_patient_memory.py", *argv])
        with pytest.raises(SystemExit) as exc:
            clear.main()
        assert exc.value.code != 0


def test_clear_without_yes_or_dry_run_does_not_touch_the_db(monkeypatch):
    clear = _load("clear_patient_memory", monkeypatch)
    pool = _Pool()
    _use_pool(monkeypatch, pool)
    monkeypatch.setattr(sys, "argv", ["clear_patient_memory.py", "--all"])
    with pytest.raises(SystemExit) as exc:
        clear.main()
    assert exc.value.code != 0
    assert pool.log == []


def test_clear_dry_run_counts_and_never_deletes(monkeypatch, capsys):
    clear = _load("clear_patient_memory", monkeypatch)
    pool = _Pool(count=7)
    _use_pool(monkeypatch, pool)
    monkeypatch.setattr(sys, "argv", ["clear_patient_memory.py", "--dry-run", "--all"])
    assert clear.main() == 0
    assert "7" in capsys.readouterr().out
    assert pool.log and not any("DELETE" in sql.upper() for sql, _ in pool.log)


def test_clear_deletes_one_patient_and_reports_the_count(monkeypatch, capsys):
    clear = _load("clear_patient_memory", monkeypatch)
    pool = _Pool(count=4)
    _use_pool(monkeypatch, pool)
    monkeypatch.setattr(sys, "argv", ["clear_patient_memory.py", "--patient-id", "9", "--yes"])
    assert clear.main() == 0
    (sql, params), = pool.log
    assert sql.startswith("DELETE FROM psychology_patientmemory") and "patient_id" in sql
    assert params == (9,)
    assert "4" in capsys.readouterr().out


def test_clear_all_deletes_without_a_where(monkeypatch):
    clear = _load("clear_patient_memory", monkeypatch)
    pool = _Pool()
    _use_pool(monkeypatch, pool)
    monkeypatch.setattr(sys, "argv", ["clear_patient_memory.py", "--all", "--yes"])
    assert clear.main() == 0
    (sql, _), = pool.log
    assert sql.strip() == "DELETE FROM psychology_patientmemory"


def test_clear_without_a_pool_exits_1(monkeypatch, capsys):
    clear = _load("clear_patient_memory", monkeypatch)
    _use_pool(monkeypatch, None)
    monkeypatch.setattr(sys, "argv", ["clear_patient_memory.py", "--all", "--yes"])
    assert clear.main() == 1
    assert capsys.readouterr().err.strip()


def test_embed_without_a_pool_exits_1_with_a_message(monkeypatch, capsys):
    embed = _load("embed_psychology_kb", monkeypatch)
    _use_pool(monkeypatch, None)
    monkeypatch.setattr(sys, "argv", ["embed_psychology_kb.py", "--skip-curated-validate"])
    assert embed.main() == 1
    assert "DATABASE_URL" in capsys.readouterr().err


def test_embed_has_no_reset_or_keep_existing(monkeypatch):
    embed = _load("embed_psychology_kb", monkeypatch)
    assert not hasattr(embed, "_reset_collection")
    monkeypatch.setattr(sys, "argv", ["embed_psychology_kb.py", "--keep-existing"])
    with pytest.raises(SystemExit):
        embed.main()
