"""Pure parts of monitoring persistence: the risk-assessment row and the fallback alert text."""

from __future__ import annotations

import pytest

from monitoring.services.persistence import _build_alert_content, _risk_assessment_values


@pytest.mark.parametrize("tier,score", [("low", 0.1), ("high", 0.6), ("critical", 0.95), ("LOW", 0.1)])
def test_score_is_a_fixed_mapping_of_the_tier(tier, score):
    assert _risk_assessment_values({"tier": tier, "category": "normal"})[1] == score


def test_confidence_is_zero_only_for_insufficient():
    assert _risk_assessment_values({"tier": "low", "category": "insufficient"})[2] == 0.0
    assert _risk_assessment_values({"tier": "low"})[2] == 0.0  # missing category = insufficient
    assert _risk_assessment_values({"tier": "high", "category": "known_diabetes"})[2] == 1.0


def test_drivers_shape():
    result = {
        "tier": "critical",
        "category": "normal",
        "reasons": ["a", "b"],
        "recommendation": "see a doctor",
        "override_reason": "Severe DR with confidence 0.80",
        "evidence": {"hba1c": 5.2},
    }
    tier, _, _, drivers = _risk_assessment_values(result)
    assert tier == "critical"
    assert drivers == {
        "category": "normal",
        "reasons": ["a", "b"],
        "recommendation": "see a doctor",
        "override_reason": "Severe DR with confidence 0.80",
        "evidence": {"hba1c": 5.2},
        "n_models_used": 0,
    }


@pytest.mark.parametrize("tier", ["LOW", "HIGH", "CRITICAL"])
@pytest.mark.parametrize("previous", [None, "low", "high"])
def test_fallback_alert_has_no_percentage_of_diabetes(tier, previous):
    title, message = _build_alert_content(
        tier, previous, {"category": "diabetes_unconfirmed", "reasons": ["ADA category: x"], "features": {"p_dr_v51": 0.9}}
    )
    for text in (title, message):
        assert "%" not in text
        assert "P(diabetes)" not in text


@pytest.mark.parametrize(
    "tier,title",
    [("CRITICAL", "Urgent: risk level CRITICAL"), ("HIGH", "Risk level changed to HIGH"), ("LOW", "Risk level changed to LOW")],
)
def test_first_alert_title_is_neutral_urgency_wording(tier, title):
    assert _build_alert_content(tier, None, {"category": "normal", "features": {}})[0] == title
