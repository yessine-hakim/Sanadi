"""A summary-raised review request stamps the request time (Django opens the case); ack and clear-gate are gone."""

from __future__ import annotations

from datetime import datetime

import pytest

import psychology.memory_consolidation as consolidation
import psychology.repositories as repositories
from psychology.session_memory import finalize_pool_session_memory
from psychology.storage import InMemoryMemoryStore


@pytest.mark.parametrize("suffix", ["/crisis/ack", "/physician/clear-gate"])
def test_removed_routes_are_gone(suffix):
    from psychology.router import router

    assert not any(r.path.endswith(suffix) for r in router.routes)


@pytest.mark.parametrize("requires_review, expected", [(True, [(7,)]), (False, [])])
def test_consolidation_requests_review_only_when_flagged(monkeypatch, requires_review, expected):
    requested = []
    monkeypatch.setattr(
        consolidation, "run_session_consolidation",
        lambda **k: ([], None, requires_review, "reason"),
    )
    monkeypatch.setattr(repositories, "get_semantic_profile_json", lambda pool, pid: None)
    monkeypatch.setattr(repositories, "count_completed_psychology_sessions", lambda pool, pid: 1)
    monkeypatch.setattr(repositories, "request_physician_review", lambda pool, pid: requested.append((pid,)))

    finalize_pool_session_memory(
        object(), InMemoryMemoryStore(),
        session_id="s1", patient_id=7, preferred_language="en", started_at=datetime(2026, 1, 1),
        summary_dict={}, messages_snapshot=[], ended_iso="2026-01-01T00:00:00",
    )

    assert requested == expected
