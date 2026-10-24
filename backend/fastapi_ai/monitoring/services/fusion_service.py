"""Monitoring service - derives the risk tier from the ADA glycemic category.

Django owns the category (`monitoring_glycemicstatus`); image-based findings (DR,
ulcer, cataract) come from screening_screeningresult and can only raise the tier.
No model is loaded here.
"""
from __future__ import annotations

import logging
from threading import Lock

from core.jobs import COORDINATION_EVALUATE, enqueue
from monitoring.services.persistence import (
    fetch_glycemic_status,
    fetch_latest_screening_scores,
    fetch_previous_tier,
    persist_health_alert,
    persist_risk_assessment,
)
from monitoring.services.tier import derive_tier, normalize_category

logger = logging.getLogger(__name__)


class MonitoringFusionService:
    def predict_for_patient(self, user_id: int) -> dict:
        """Derive the tier for a patient (no persistence).

        A patient with no status row yet is category `insufficient`, tier low.
        """
        status = fetch_glycemic_status(user_id) or {}
        category = normalize_category(status.get("category"))

        scores = fetch_latest_screening_scores(user_id)

        def _score_or_none(key: str) -> float | None:
            entry = scores.get(key)
            return float(entry["score"]) if entry else None

        features = {
            "p_dr_v51":   _score_or_none("p_dr_v51"),
            "p_thermal":  _score_or_none("p_thermal"),
            "p_ulcer":    _score_or_none("p_ulcer"),
            "p_cataract": _score_or_none("p_cataract"),
        }

        # DR V8 grade + confidence are persisted in the DR ScreeningResult metadata
        # by the DR cascade route. The fusion override rules expect ICDR (0-4 with
        # 0=No DR, 3=Severe, 4=Proliferative), but V8 returns grade_idx in 0-3
        # (Mild/Moderate/Severe/Proliferative — V8 only runs once V5.1 confirms DR).
        # We prefer clinical_grade when available (already ICDR), and fall back to
        # converting V8's grade_idx using the v51_dr_detected flag.
        dr_meta = (scores.get("p_dr_v51") or {}).get("metadata", {})
        if "clinical_grade" in dr_meta:
            dr_grade = int(dr_meta.get("clinical_grade", 0))
        else:
            v8_idx = int(dr_meta.get("dr_v8_grade", 0))
            v51_detected = bool(dr_meta.get("v51_dr_detected", False))
            dr_grade = v8_idx + 1 if v51_detected else 0
        dr_confidence = float(dr_meta.get("dr_v8_confidence", 0.0))

        cat_meta = (scores.get("p_cataract") or {}).get("metadata", {})
        cataract_grade = int(cat_meta.get("cataract_grade", 0))
        cataract_confidence = float(cat_meta.get("cataract_confidence", 0.0))

        result = derive_tier(
            category,
            base_tier=status.get("tier"),
            dr_grade=dr_grade,
            dr_confidence=dr_confidence,
            ulcer_score=features["p_ulcer"],
            cataract_grade=cataract_grade,
            cataract_confidence=cataract_confidence,
        )
        result["category"] = category
        result["evidence"] = status.get("evidence") or {}

        result["features"] = features
        result["dr_grade"] = dr_grade
        result["dr_confidence"] = dr_confidence
        result["cataract_grade"] = cataract_grade
        result["cataract_confidence"] = cataract_confidence
        result["available_modalities"] = sorted(scores.keys())
        return result

    def refresh_tier_for_patient(self, user_id: int) -> dict:
        """Run fusion + persist RiskAssessment (+ HealthAlert if tier crossed a threshold)."""
        result = self.predict_for_patient(user_id)
        if result.get("error"):
            return result
        # Capture the previous tier BEFORE inserting the new RiskAssessment, so
        # the alert can decide whether the new tier represents a threshold change.
        previous_tier = fetch_previous_tier(user_id)
        result["previous_tier"] = previous_tier
        assessment_id = persist_risk_assessment(user_id, result)
        result["risk_assessment_id"] = assessment_id
        if assessment_id is not None:
            enqueue(COORDINATION_EVALUATE, user_id, "event")
            alert_id = persist_health_alert(
                user_id, assessment_id, result, previous_tier=previous_tier
            )
            if alert_id is not None:
                result["health_alert_id"] = alert_id
        return result


_service: MonitoringFusionService | None = None
_singleton_lock = Lock()


def get_fusion_service() -> MonitoringFusionService:
    global _service
    if _service is not None:
        return _service
    with _singleton_lock:
        if _service is None:
            _service = MonitoringFusionService()
    return _service
