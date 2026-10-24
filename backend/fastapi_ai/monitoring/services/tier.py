"""Risk tier from the ADA glycemic category plus image-based overrides.

The category is decided by Django (`monitoring_glycemicstatus`); this module only
maps it to a tier and applies the severe-finding overrides (the rules of the retired
late-fusion predictor). No model is involved.
"""
from __future__ import annotations

OVERRIDE_CONFIDENCE_THRESHOLD = 0.75  # DR grade 3/4, cataract grade 2/3
DFU_OVERRIDE_THRESHOLD = 0.50  # the ulcer model encodes score >= 0.50 as "ulcer detected"

BASE_TIER = {
    "insufficient": "low",
    "normal": "low",
    "prediabetes": "low",
    "diabetes_unconfirmed": "high",
    "diabetes_confirmed": "high",
    "known_diabetes": "high",
}

CATEGORY_REASON = {
    "insufficient": "ADA category: not enough data to classify",
    "normal": "ADA category: normal range",
    "prediabetes": "ADA category: prediabetes range",
    "diabetes_unconfirmed": "ADA category: diabetes range, needs confirmation",
    "diabetes_confirmed": "ADA category: diabetes confirmed by two tests",
    "known_diabetes": "ADA category: known diabetes",
}

CATEGORY_RECOMMENDATION = {
    "insufficient": "Add your latest HbA1c and a fasting glucose, or upload a lab report.",
    "normal": "Retest at least every 3 years, sooner if risk factors apply.",
    "prediabetes": "Retest yearly. Ask your clinician about lifestyle and risk reduction.",
    "diabetes_unconfirmed": "Repeat the test above the cut-off (a repeat or a different test) soon, and see your clinician.",
    "diabetes_confirmed": "See your clinician for diagnosis and care planning.",
    "known_diabetes": "Keep up your care plan with your clinician and monitor HbA1c and glucose as advised.",
}

_OVERRIDE_RECOMMENDATION = {
    "dr4": "OPHTHALMIC EMERGENCY — Urgent retinal specialist referral within 24-48 hours; candidate for pan-retinal photocoagulation (PRP) or anti-VEGF therapy.",
    "dr3": "Refer to a retinal specialist within 2-4 weeks; close monitoring every 1-3 months with assessment for PRP or anti-VEGF treatment.",
    "cataract3": "OPHTHALMIC EMERGENCY (cataract) — Urgent referral to cataract surgeon for evaluation; mature cataract significantly impairs vision and increases fall/autonomy risk.",
    "ulcer": "PODIATRIC EMERGENCY — Interdisciplinary evaluation required (sharp debridement, offloading, vascular assessment); hospitalize if severe or systemic infection is present.",
}


def normalize_category(category: str | None) -> str:
    return category if category in BASE_TIER else "insufficient"


def derive_tier(
    category: str,
    *,
    base_tier: str | None = None,
    dr_grade: int = 0,
    dr_confidence: float = 0.0,
    ulcer_score: float | None = None,
    cataract_grade: int = 0,
    cataract_confidence: float = 0.0,
) -> dict:
    """Return tier (low|high|critical), reasons, override_reason and the next-step text.

    `base_tier` is the tier Django stored with the category; BASE_TIER is only the fallback when it is
    missing or unknown (a contract test keeps the two mappings equal)."""
    category = normalize_category(category)
    reasons = [CATEGORY_REASON[category]]
    sure_dr = dr_confidence >= OVERRIDE_CONFIDENCE_THRESHOLD
    sure_cataract = cataract_confidence >= OVERRIDE_CONFIDENCE_THRESHOLD

    critical = None  # (key, override_reason, reason)
    if dr_grade == 4 and sure_dr:
        critical = ("dr4", f"Proliferative DR with confidence {dr_confidence:.2f}",
                    "Proliferative DR detected, vision-threatening")
    elif dr_grade == 3 and sure_dr:
        critical = ("dr3", f"Severe DR with confidence {dr_confidence:.2f}", "Severe DR detected")
    elif cataract_grade == 3 and sure_cataract:
        critical = ("cataract3", f"Severe cataract with confidence {cataract_confidence:.2f}",
                    "Severe cataract detected, urgent surgical evaluation")
    elif ulcer_score is not None and ulcer_score >= DFU_OVERRIDE_THRESHOLD:
        critical = ("ulcer", f"Active diabetic foot ulcer (DFU score {ulcer_score:.2f})",
                    "Active diabetic foot ulcer detected")
    if critical:
        key, override_reason, reason = critical
        return {"tier": "critical", "reasons": [*reasons, reason], "override_reason": override_reason,
                "recommendation": _OVERRIDE_RECOMMENDATION[key]}

    if dr_grade >= 3:  # not sure enough to override (that branch returned above)
        reasons.append(
            f"Severe DR (grade {dr_grade}) predicted at low confidence ({dr_confidence:.2f}): "
            "ophthalmologic examination recommended"
        )
    tier = base_tier if base_tier in ("low", "high") else BASE_TIER[category]
    if tier == "low":
        if dr_grade == 2 and sure_dr:
            tier = "high"
            reasons.append(f"Moderate DR confirmed (confidence {dr_confidence:.2f}), raised to high")
        elif cataract_grade == 2 and sure_cataract:
            tier = "high"
            reasons.append(f"Moderate cataract confirmed (confidence {cataract_confidence:.2f}), raised to high")
    return {"tier": tier, "reasons": reasons, "override_reason": None,
            "recommendation": CATEGORY_RECOMMENDATION[category]}
