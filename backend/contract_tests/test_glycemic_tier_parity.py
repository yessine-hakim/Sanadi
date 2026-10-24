"""Django and FastAPI must map the six ADA glycemic categories to the same base tier.

Django decides the tier and stores it; FastAPI keeps BASE_TIER only as a fallback for a missing or
unknown stored tier. FastAPI's ``monitoring`` package clashes with Django's, so tier.py (stdlib only)
is loaded from its file.
"""
from __future__ import annotations

import importlib.util

from monitoring.glycemic import Category, tier_for

from .conftest import FASTAPI_AI


def _fastapi_tier_module():
    spec = importlib.util.spec_from_file_location("fastapi_monitoring_tier", FASTAPI_AI / "monitoring/services/tier.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_category_to_tier_maps_match():
    django_map = {c.value: tier_for(c) for c in Category}
    assert len(django_map) == 6
    assert _fastapi_tier_module().BASE_TIER == django_map
