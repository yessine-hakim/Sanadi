"""Every task name FastAPI publishes must be registered by the Django Celery worker.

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

from core.jobs import PUBLISHED_TASKS

DJANGO_APP = Path(__file__).resolve().parents[1] / "django_app"
_PROBE = """
import json, sys
import django
django.setup()
from core.celery import app
names = set(sys.argv[1:])
before = names & set(app.tasks)
app.loader.import_default_modules()  # fires the autodiscover_tasks handlers, as the worker does
print(json.dumps({"before": sorted(before), "after": sorted(names & set(app.tasks))}))
"""


def _discover(names: set[str] | frozenset[str]) -> dict[str, set[str]]:
    env = {**os.environ, "DJANGO_SETTINGS_MODULE": "core.settings"}
    out = subprocess.run(
        [sys.executable, "-c", _PROBE, *sorted(names)], cwd=DJANGO_APP, env=env,
        capture_output=True, text=True, check=True, timeout=120,
    ).stdout
    return {k: set(v) for k, v in json.loads(out.strip().splitlines()[-1]).items()}


def test_every_published_task_is_registered():
    assert PUBLISHED_TASKS, "FastAPI publishes no tasks; the contract is vacuous"
    result = _discover(PUBLISHED_TASKS)
    assert result["before"] == set(), "task modules were imported before discovery ran; the proof is void"
    assert result["after"] == set(PUBLISHED_TASKS)


def test_a_misspelled_task_name_is_reported_missing():
    fake = "monitoring.coordinate_patients"
    result = _discover(set(PUBLISHED_TASKS) | {fake})
    assert (set(PUBLISHED_TASKS) | {fake}) - result["after"] == {fake}
