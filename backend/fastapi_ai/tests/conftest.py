import pytest


@pytest.fixture(autouse=True)
def _no_retry_sleep(monkeypatch):
    """The gateway pauses before its one retry; tests must not wait for it."""
    monkeypatch.setattr("core.llm._sleep", lambda _s: None)
