"""Django and FastAPI must agree on the current consent version."""
from __future__ import annotations

from consent import policy
from core import consent


def test_consent_versions_match():
    assert policy.CURRENT_VERSION == consent.CURRENT_VERSION
