"""Tier from the ADA category + image overrides (no tabular model)."""

from __future__ import annotations

import pytest

from monitoring.services import fusion_service, tier
from monitoring.services.alert_generator import _build_prompt
from monitoring.services.persistence import fetch_glycemic_status


@pytest.mark.parametrize(
    "category,expected",
    [
        ("insufficient", "low"),
        ("normal", "low"),
        ("prediabetes", "low"),
        ("diabetes_unconfirmed", "high"),
        ("diabetes_confirmed", "high"),
        ("known_diabetes", "high"),
        ("something_new", "low"),
    ],
)
def test_derive_tier_from_category(category, expected):
    out = tier.derive_tier(category)
    assert out["tier"] == expected
    assert out["override_reason"] is None
    assert out["reasons"] and out["recommendation"]


@pytest.mark.parametrize(
    "kwargs",
    [
        {"dr_grade": 4, "dr_confidence": 0.75},
        {"dr_grade": 3, "dr_confidence": 0.75},
        {"ulcer_score": 0.50},
        {"cataract_grade": 3, "cataract_confidence": 0.75},
    ],
)
@pytest.mark.parametrize("category", ["normal", "known_diabetes"])
def test_image_overrides_still_critical(category, kwargs):
    out = tier.derive_tier(category, **kwargs)
    assert out["tier"] == "critical"
    assert out["override_reason"]


@pytest.mark.parametrize(
    "kwargs",
    [
        {"dr_grade": 4, "dr_confidence": 0.74},
        {"dr_grade": 3, "dr_confidence": 0.74},
        {"ulcer_score": 0.49},
        {"cataract_grade": 3, "cataract_confidence": 0.74},
    ],
)
def test_below_threshold_is_not_critical(kwargs):
    assert tier.derive_tier("normal", **kwargs)["tier"] == "low"


@pytest.mark.parametrize(
    "kwargs",
    [
        {"dr_grade": 2, "dr_confidence": 0.75},
        {"cataract_grade": 2, "cataract_confidence": 0.75},
    ],
)
def test_moderate_dr_or_cataract_lifts_low_to_high(kwargs):
    assert tier.derive_tier("normal", **kwargs)["tier"] == "high"
    assert tier.derive_tier("known_diabetes", **kwargs)["tier"] == "high"
    weak = {k: (0.74 if k.endswith("confidence") else v) for k, v in kwargs.items()}
    assert tier.derive_tier("normal", **weak)["tier"] == "low"


def _patch_db(monkeypatch, status, scores=None):
    monkeypatch.setattr(fusion_service, "fetch_glycemic_status", lambda uid: status)
    monkeypatch.setattr(fusion_service, "fetch_latest_screening_scores", lambda uid: scores or {})


def test_insufficient_category_with_no_status_row_is_low(monkeypatch):
    _patch_db(monkeypatch, None)
    out = fusion_service.MonitoringFusionService().predict_for_patient(5)
    assert out["tier"] == "low" and out["category"] == "insufficient"
    assert "error" not in out


def test_high_category_plus_severe_cataract_is_critical(monkeypatch):
    scores = {"p_cataract": {"score": 0.9, "metadata": {"cataract_grade": 3, "cataract_confidence": 0.9}}}
    _patch_db(monkeypatch, {"category": "known_diabetes", "tier": "high", "evidence": {}}, scores)
    out = fusion_service.MonitoringFusionService().predict_for_patient(5)
    assert out["tier"] == "critical" and out["category"] == "known_diabetes"
    assert out["cataract_grade"] == 3 and "cataract" in out["override_reason"]


@pytest.mark.parametrize(
    "row_tier,expected",
    [("high", "high"), ("low", "low"), (None, "low"), ("critical", "low"), ("weird", "low")],
)
def test_stored_row_tier_is_the_base_tier(monkeypatch, row_tier, expected):
    # Django's tier column wins; only a missing or unknown one falls back to the category mapping (normal: low)
    status = {"category": "normal", "evidence": {}} | ({"tier": row_tier} if row_tier else {})
    _patch_db(monkeypatch, status)
    assert fusion_service.MonitoringFusionService().predict_for_patient(5)["tier"] == expected
    assert tier.derive_tier("diabetes_confirmed", base_tier="low")["tier"] == "low"


def test_refresh_persists_and_skips_when_error_free(monkeypatch):
    _patch_db(monkeypatch, {"category": "prediabetes", "tier": "low", "evidence": {"counted": []}})
    saved = {}
    monkeypatch.setattr(fusion_service, "fetch_previous_tier", lambda uid: "high")
    monkeypatch.setattr(fusion_service, "persist_risk_assessment", lambda uid, r: saved.update(r) or 9)
    monkeypatch.setattr(fusion_service, "persist_health_alert", lambda *a, **k: None)
    monkeypatch.setattr(fusion_service, "enqueue", lambda *a, **k: None)
    out = fusion_service.MonitoringFusionService().refresh_tier_for_patient(5)
    assert out["previous_tier"] == "high" and out["risk_assessment_id"] == 9
    assert saved["category"] == "prediabetes" and saved["evidence"] == {"counted": []}


def test_fetch_glycemic_status_returns_none_without_row_or_pool(monkeypatch):
    from monitoring.services import persistence

    monkeypatch.setattr(persistence, "get_connection_pool", lambda: None)
    assert fetch_glycemic_status(1) is None


def test_alert_prompt_has_no_probability():
    result = {
        "category": "diabetes_unconfirmed",
        "evidence": {"counted": [{"test": "hba1c", "value": 6.6}]},
        "features": {"p_dr_v51": 0.3},
        "dr_grade": 0,
    }
    prompt = _build_prompt("HIGH", "LOW", result)
    assert "ADA glycemic category: diabetes unconfirmed" in prompt
    assert "P(diabetes)" not in prompt and "probability" not in prompt.lower()
    assert "%" not in prompt
    assert "Tier just changed from LOW to HIGH" in prompt


def test_low_confidence_severe_dr_warns_but_does_not_override():
    out = tier.derive_tier("normal", dr_grade=3, dr_confidence=0.74)
    assert out["tier"] == "low"
    assert out["override_reason"] is None
    assert (
        "Severe DR (grade 3) predicted at low confidence (0.74): ophthalmologic examination recommended"
        in out["reasons"]
    )
    assert tier.derive_tier("known_diabetes", dr_grade=4, dr_confidence=0.5)["tier"] == "high"


def test_confident_severe_dr_is_critical_without_the_warning():
    out = tier.derive_tier("normal", dr_grade=3, dr_confidence=0.75)
    assert out["tier"] == "critical"
    assert not any("low confidence" in r for r in out["reasons"])
