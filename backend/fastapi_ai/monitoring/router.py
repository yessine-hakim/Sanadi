"""Monitoring router — internal endpoint that triggers v11 fusion + persistence.

NOT user-facing. Called by:
- Django register view after a patient signup (tabular-only fusion)
- FastAPI inference routes after persisting a new screening score (full fusion)

Protected by a shared X-Internal-Key header (see core.internal_auth) since these
calls carry no user JWT. Do not expose this prefix through the public reverse
proxy (Caddy) -- Django reaches FastAPI over the private Docker network.
"""
from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException, status

from core.consent import assert_patient_consent
from core.internal_auth import require_internal_key
from monitoring.services.fusion_service import get_fusion_service

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/monitoring", tags=["monitoring"], dependencies=[Depends(require_internal_key)])


@router.post(
    "/internal/refresh-tier/{patient_id}",
    summary="Run fusion v11 + persist RiskAssessment + HealthAlert (internal)",
)
def refresh_tier_for_patient(patient_id: int) -> dict:
    assert_patient_consent(patient_id)
    if patient_id <= 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="patient_id must be a positive integer",
        )
    service = get_fusion_service()
    try:
        result = service.refresh_tier_for_patient(patient_id)
    except FileNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    except Exception as exc:
        logger.exception("Fusion refresh failed for patient %s", patient_id)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Fusion refresh failed: {exc}",
        ) from exc

    return result


@router.get(
    "/internal/preview-tier/{patient_id}",
    summary="Run fusion v11 WITHOUT persisting (for debugging)",
)
def preview_tier_for_patient(patient_id: int) -> dict:
    if patient_id <= 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="patient_id must be a positive integer",
        )
    service = get_fusion_service()
    try:
        result = service.predict_for_patient(patient_id)
    except FileNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    except Exception as exc:
        logger.exception("Fusion preview failed for patient %s", patient_id)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Fusion preview failed: {exc}",
        ) from exc
    return result
