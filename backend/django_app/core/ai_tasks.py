"""Retry policy shared by every Celery task that calls FastAPI."""

from __future__ import annotations

import logging
import random
from typing import Callable

import httpx
from django.db import transaction

from core.ai_errors import AI_PASSTHROUGH_STATUSES, ai_error_detail

logger = logging.getLogger(__name__)

AI_TASK_OPTIONS = {"bind": True, "max_retries": 3}


def is_transient(exc: BaseException) -> bool:
    """Worth retrying: a timeout, a refused connection, or FastAPI answering 502/503."""
    if isinstance(exc, httpx.HTTPStatusError):
        return exc.response.status_code in (502, 503)
    return isinstance(exc, (httpx.TimeoutException, httpx.ConnectError))


def _reason(exc: BaseException) -> str:
    """User-facing failure text: never `str(exc)`, which can carry the internal FastAPI URL."""
    if isinstance(exc, httpx.HTTPStatusError):
        code = exc.response.status_code
        if code in AI_PASSTHROUGH_STATUSES:  # ai_error_detail only knows these
            return ai_error_detail(exc.response)
        if not is_transient(exc):
            return f"AI service error: HTTP {code}"
    if is_transient(exc):
        return "AI service temporarily unavailable."
    logger.warning("job failed with %s", type(exc).__name__, exc_info=exc)
    return "Processing failed."


def retry_or_fail(task, exc: BaseException, fail: Callable[[str], None]) -> None:
    """Re-queue `task` with backoff while `exc` is transient and retries remain (raises Retry); else call `fail(reason)`."""
    if is_transient(exc) and task.request.retries < task.max_retries:
        task.retry(exc=exc, countdown=30 * 2**task.request.retries + random.uniform(0, 10))
    fail(_reason(exc))


def enqueue_after_commit(task, *args, **kwargs) -> None:
    """Queue `task` once the surrounding transaction commits; a broker outage is logged, never raised into the request."""

    def _enqueue() -> None:
        try:
            task.delay(*args, **kwargs)
        except Exception:
            logger.exception("could not enqueue %s", task.name)

    transaction.on_commit(_enqueue)
