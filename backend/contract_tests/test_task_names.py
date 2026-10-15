"""Every task name FastAPI publishes must be registered by the Django Celery worker.

FastAPI sends tasks by name (core.jobs.enqueue), so a rename on either side fails silently at runtime
(the worker discards an unknown task). Registration must come from Celery's own discovery, not from
this test importing the task modules.
"""
from __future__ import annotations

import sys

from core.celery import app
from core.jobs import PUBLISHED_TASKS


def _missing(published: set[str] | frozenset[str]) -> set[str]:
    app.loader.import_default_modules()  # fires the autodiscover_tasks handlers, as the worker does
    return set(published) - set(app.tasks)


def test_every_published_task_is_registered():
    assert PUBLISHED_TASKS, "FastAPI publishes no tasks; the contract is vacuous"
    # Nothing imported the task module yet, so only Celery's discovery can register it below.
    assert "monitoring.tasks" not in sys.modules
    assert _missing(PUBLISHED_TASKS) == set()


def test_a_misspelled_task_name_is_reported_missing():
    assert _missing(PUBLISHED_TASKS | {"monitoring.coordinate_patients"}) == {"monitoring.coordinate_patients"}
