"""Fixtures for tests that need Django's schema and FastAPI's SQL together.

Safety: these tests run against a database Django has migrated. They refuse to start unless
DATABASE_URL names a throwaway database (name ends in ``_contract``), with no exception for CI
(the CI job's database is named ``sanadi_contract``), so the developer's real database is never touched.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path
from urllib.parse import urlparse

import pytest

BACKEND = Path(__file__).resolve().parents[1]
DJANGO_APP = BACKEND / "django_app"
FASTAPI_AI = BACKEND / "fastapi_ai"


def database_name(url: str) -> str:
    return urlparse(url.replace("postgresql+psycopg", "postgresql", 1)).path.lstrip("/")


def refuse_non_contract_database(url: str | None) -> None:
    """Raise unless the database name in ``url`` ends in ``_contract``. No environment can override this."""
    if not url:
        raise RuntimeError(
            "contract_tests: DATABASE_URL is not exported. Refusing to fall back to .env, "
            "which points at the development database. Use `make contract`."
        )
    name = database_name(url)
    if "dbname=" in url.lower():  # libpq lets a query parameter override the path's database
        raise RuntimeError("contract_tests: refusing a DATABASE_URL with a dbname= query parameter.")
    if not name.endswith("_contract"):
        raise RuntimeError(
            f"contract_tests: refusing to run against database {name!r}. The database name must "
            "end in '_contract'. Use `make contract`, which creates sanadi_contract."
        )


def pytest_configure(config):
    try:
        refuse_non_contract_database(os.environ.get("DATABASE_URL"))
    except RuntimeError as exc:
        pytest.exit(str(exc), returncode=3)

    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "core.settings")
    # Both services have a top-level `core` package (and monitoring, psychology, ...). Django goes
    # first and wins name clashes; FastAPI's core modules are reached through core.__path__ below.
    sys.path.insert(0, str(DJANGO_APP))
    sys.path.append(str(FASTAPI_AI))
    import django

    django.setup()
    import core

    core.__path__.append(str(FASTAPI_AI / "core"))  # core.db / core.config resolve to FastAPI's
    import psychology

    psychology.__path__.append(str(FASTAPI_AI / "psychology"))  # patient_memory etc. (no name clashes)
    from core.config import settings as fastapi_settings
    from django.db import connection

    # Both services must see the guarded database, whatever .env says.
    seen = {"django": connection.settings_dict["NAME"], "fastapi": database_name(fastapi_settings.database_url)}
    for service, name in seen.items():
        if not name.endswith("_contract"):
            pytest.exit(f"contract_tests: {service} resolved database {name!r}, not a _contract database.", returncode=3)


@pytest.fixture(scope="session")
def contract_db_url() -> str:
    return os.environ["DATABASE_URL"]


@pytest.fixture
def pg_pool(contract_db_url, monkeypatch):
    """A real pool on the contract database, also served by core.db so FastAPI code uses it."""
    from core import db as fastapi_db
    from psycopg_pool import ConnectionPool

    pool = ConnectionPool(
        conninfo=fastapi_db.normalize_postgres_conninfo(contract_db_url),
        min_size=1,
        max_size=4,
        kwargs={"prepare_threshold": None},
    )
    monkeypatch.setattr(fastapi_db, "get_connection_pool", lambda: pool)
    monkeypatch.setattr(fastapi_db, "_pool", pool)
    monkeypatch.setattr(fastapi_db, "_pool_failed", False)
    try:
        yield pool
    finally:
        pool.close()
