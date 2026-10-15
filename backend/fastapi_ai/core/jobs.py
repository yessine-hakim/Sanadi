"""Publish background jobs to the Django Celery worker by task name (no task code is imported here)."""
from __future__ import annotations

import logging
from functools import lru_cache

from celery import Celery

from core.config import settings

logger = logging.getLogger(__name__)

COORDINATE_PATIENT = "monitoring.coordinate_patient"
# Every name FastAPI sends; contract_tests/test_task_names.py proves the worker registers each one.
PUBLISHED_TASKS = frozenset({COORDINATE_PATIENT})


@lru_cache(maxsize=1)
def _client() -> Celery:
    app = Celery("sanadi-fastapi-publisher", broker=settings.redis_url)
    app.conf.update(
        # A down Redis must not hold a request: fail on the first connect error (2 s). task_publish_retry
        # stops publish-level retries; max_retries=0 stops kombu's ensure_connection retries on top of
        # the socket timeout (measured 6.3 s without it, 2 s with it). enqueue() logs it and carries on.
        task_publish_retry=False,
        broker_transport_options={"socket_connect_timeout": 2, "socket_timeout": 2, "max_retries": 0},
    )
    return app


def enqueue(name: str, *args) -> None:
    """Send task ``name`` to the worker. Blocking (one Redis round trip): call it from sync code only."""
    if name not in PUBLISHED_TASKS:  # a programming error: raised outside the try, and survives python -O
        raise ValueError(f"{name!r} is not a published task; add it to PUBLISHED_TASKS")
    try:
        _client().send_task(name, args=list(args))
    except Exception as exc:  # the broker being down must not fail the caller's request
        logger.warning("[jobs] could not enqueue %s%r: %s", name, args, exc)
