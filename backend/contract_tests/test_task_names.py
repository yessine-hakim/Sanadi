"""Every task name FastAPI publishes, and every task Celery beat schedules, must be registered by the Django worker.

FastAPI sends tasks by name (core.jobs.enqueue), so a rename on either side fails silently at runtime
(the worker discards an unknown task). Registration must come from Celery's own discovery, not from
a test importing task modules, so the proof runs in a clean interpreter: in-process, any earlier
import of a task module (or a re-run) would register the tasks and make the check order-dependent.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from core.jobs import PUBLISHED_TASKS

DJANGO_APP = Path(__file__).resolve().parents[1] / "django_app"
_PROBE = """
import json, sys
import django
django.setup()
from django.conf import settings
from core.celery import app
names = set(sys.argv[1:])
before = names & set(app.tasks)
app.loader.import_default_modules()  # fires the autodiscover_tasks handlers, as the worker does
print(json.dumps({
    "before": sorted(before),
    "registered": sorted(app.tasks),
    "beat": sorted({entry["task"] for entry in settings.CELERY_BEAT_SCHEDULE.values()}),
}))
"""


def _discover(names: set[str] | frozenset[str]) -> dict:
    env = {**os.environ, "DJANGO_SETTINGS_MODULE": "core.settings"}
    proc = subprocess.run(
        [sys.executable, "-c", _PROBE, *sorted(names)], cwd=DJANGO_APP, env=env,
        capture_output=True, text=True, timeout=120,
    )
    if proc.returncode != 0:
        pytest.fail(f"task discovery probe exited {proc.returncode}: ...{proc.stderr[-2000:]}")
    return json.loads(proc.stdout.strip().splitlines()[-1])


def _unregistered(names, registered) -> set[str]:
    return set(names) - set(registered)


def test_every_published_task_is_registered():
    assert PUBLISHED_TASKS, "FastAPI publishes no tasks; the contract is vacuous"
    result = _discover(PUBLISHED_TASKS)
    assert result["before"] == [], "task modules were imported before discovery ran; the proof is void"
    assert _unregistered(PUBLISHED_TASKS, result["registered"]) == set()


def test_every_beat_task_is_registered():
    result = _discover(PUBLISHED_TASKS)
    assert result["beat"], "no beat entries; the contract is vacuous"
    assert _unregistered(result["beat"], result["registered"]) == set()


def test_a_misspelled_task_name_is_reported_missing():
    fake = "monitoring.coordinate_patients"
    result = _discover(set(PUBLISHED_TASKS) | {fake})
    assert _unregistered(set(PUBLISHED_TASKS) | {fake}, result["registered"]) == {fake}


def test_a_misspelled_beat_task_is_reported_missing():
    registered = _discover(PUBLISHED_TASKS)["registered"]
    assert _unregistered({"jobs.fail_stuk", "jobs.fail_stuck"}, registered) == {"jobs.fail_stuk"}
