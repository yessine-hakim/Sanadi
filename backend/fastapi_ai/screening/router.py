import logging

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status

from core.consent import assert_consent
from core.rbac import require_roles
from core.uploads import read_upload
from monitoring.services.triggers import (
    merge_screening_metadata_only,
    record_screening_and_refresh,
)
from screening.schemas import (
    TongueGradcamResponse,
    TongueInferenceResponse,
    TongueModelHealthResponse,
    CataractGradcamResponse,
    CataractInferenceResponse,
    CataractModelHealthResponse,
)
from screening.services.tongue_pt_service import TonguePtService
from screening.services.cataract_pt_service import CataractPtService

log = logging.getLogger(__name__)
router = APIRouter(prefix="/screening", tags=["screening"])
_tongue_service = TonguePtService()
_cataract_service = CataractPtService()


def _patient_id_from_claims(claims: dict) -> int:
    raw = claims.get("user_id")
    if raw is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token missing user identity",
        )
    try:
        patient_id = int(raw)
    except (TypeError, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid user identity in token",
        ) from exc
    if patient_id <= 0:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid user identity in token",
        )
    return patient_id


@router.post(
    "/tongue/infer",
    response_model=TongueInferenceResponse,
    summary="Tongue diabetes PyTorch inference",
)
def infer_tongue_diabetes(
    image: UploadFile = File(...),
    claims: dict = Depends(require_roles("patient")),
) -> TongueInferenceResponse:
    patient_id = _patient_id_from_claims(claims)
    assert_consent(claims)
    if not image.content_type or not image.content_type.startswith("image/"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Uploaded file must be an image.",
        )

    raw_bytes = read_upload(image)
    if not raw_bytes:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Uploaded image is empty.",
        )

    try:
        prediction = _tongue_service.predict(raw_bytes)
    except FileNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc
    except Exception as exc:
        log.exception("Screening inference failed")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Tongue inference failed unexpectedly.",
        ) from exc

    record_screening_and_refresh(
        user_id=patient_id,
        modality="tongue",
        score=float(prediction.probability),
        risk_label=prediction.prediction_label,
        model_version=f"{prediction.model_name}@{prediction.model_version}",
        metadata={
            "logit": float(prediction.logit),
            "prediction_index": int(prediction.prediction_index),
            "threshold_used": float(prediction.threshold_used),
        },
    )

    return TongueInferenceResponse(
        patient_id=patient_id,
        model_name=prediction.model_name,
        model_version=prediction.model_version,
        threshold_used=prediction.threshold_used,
        logit=prediction.logit,
        probability=prediction.probability,
        prediction_index=prediction.prediction_index,
        prediction_label=prediction.prediction_label,
    )


@router.get("/tongue/health", response_model=TongueModelHealthResponse)
def tongue_model_health(
    _claims: dict = Depends(require_roles("patient")),
) -> TongueModelHealthResponse:
    model_exists = _tongue_service.model_path.exists()
    return TongueModelHealthResponse(
        status="ok" if model_exists else "missing_model",
        model_file_exists=model_exists,
        model_loaded=_tongue_service.is_loaded,
        model_path=_tongue_service.model_path.as_posix(),
    )


@router.post(
    "/tongue/gradcam",
    response_model=TongueGradcamResponse,
    summary="Generate tongue Grad-CAM heatmap",
)
def tongue_gradcam(
    image: UploadFile = File(...),
    claims: dict = Depends(require_roles("patient")),
) -> TongueGradcamResponse:
    patient_id = _patient_id_from_claims(claims)
    assert_consent(claims)
    if not image.content_type or not image.content_type.startswith("image/"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Uploaded file must be an image.",
        )
    raw_bytes = read_upload(image)
    if not raw_bytes:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Uploaded image is empty.",
        )

    try:
        data = _tongue_service.generate_gradcam(raw_bytes)
    except FileNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc
    except Exception as exc:
        log.exception("Screening inference failed")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Grad-CAM generation failed unexpectedly.",
        ) from exc

    merge_screening_metadata_only(
        patient_id,
        "tongue",
        {"heatmap_base64": data["heatmap_base64"]},
    )

    return TongueGradcamResponse(
        patient_id=patient_id,
        heatmap_base64=data["heatmap_base64"],
        prediction_label=data["prediction_label"],
        probability=data["probability"],
    )


# ─────────────────────────────────────────────────────────────
# CATARACT ENDPOINTS
# ─────────────────────────────────────────────────────────────


@router.post(
    "/cataract/infer",
    response_model=CataractInferenceResponse,
    summary="Cataract severity PyTorch inference",
)
def infer_cataract_severity(
    image: UploadFile = File(...),
    claims: dict = Depends(require_roles("patient")),
) -> CataractInferenceResponse:
    patient_id = _patient_id_from_claims(claims)
    assert_consent(claims)
    if not image.content_type or not image.content_type.startswith("image/"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Uploaded file must be an image.",
        )

    raw_bytes = read_upload(image)
    if not raw_bytes:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Uploaded image is empty.",
        )

    try:
        prediction = _cataract_service.predict(raw_bytes)
    except FileNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc
    except Exception as exc:
        log.exception("Screening inference failed")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Cataract inference failed unexpectedly.",
        ) from exc

    record_screening_and_refresh(
        user_id=patient_id,
        modality="cataract",
        score=float(prediction.p_cataract),
        risk_label=prediction.prediction_label,
        model_version=f"{prediction.model_name}@{prediction.model_version}",
        metadata={
            "prediction_index": int(prediction.prediction_index),
            "cataract_grade": int(prediction.prediction_index),
            "cataract_confidence": float(prediction.confidence),
            "p_cataract": float(prediction.p_cataract),
            "probabilities": prediction.probabilities,
        },
    )

    return CataractInferenceResponse(
        patient_id=patient_id,
        model_name=prediction.model_name,
        model_version=prediction.model_version,
        prediction_index=prediction.prediction_index,
        prediction_label=prediction.prediction_label,
        confidence=prediction.confidence,
        p_cataract=prediction.p_cataract,
        probabilities=prediction.probabilities,
    )


@router.get("/cataract/health", response_model=CataractModelHealthResponse)
def cataract_model_health(
    _claims: dict = Depends(require_roles("patient")),
) -> CataractModelHealthResponse:
    model_exists = _cataract_service.model_path.exists()
    return CataractModelHealthResponse(
        status="ok" if model_exists else "missing_model",
        model_file_exists=model_exists,
        model_loaded=_cataract_service.is_loaded,
        model_path=_cataract_service.model_path.as_posix(),
    )


@router.post(
    "/cataract/gradcam",
    response_model=CataractGradcamResponse,
    summary="Generate cataract Grad-CAM heatmap",
)
def cataract_gradcam(
    image: UploadFile = File(...),
    claims: dict = Depends(require_roles("patient")),
) -> CataractGradcamResponse:
    patient_id = _patient_id_from_claims(claims)
    assert_consent(claims)
    if not image.content_type or not image.content_type.startswith("image/"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Uploaded file must be an image.",
        )
    raw_bytes = read_upload(image)
    if not raw_bytes:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Uploaded image is empty.",
        )

    try:
        data = _cataract_service.generate_gradcam(raw_bytes)
    except FileNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc
    except Exception as exc:
        log.exception("Screening inference failed")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Grad-CAM generation failed unexpectedly.",
        ) from exc

    merge_screening_metadata_only(
        patient_id,
        "cataract",
        {"heatmap_base64": data["heatmap_base64"]},
    )

    return CataractGradcamResponse(
        patient_id=patient_id,
        heatmap_base64=data["heatmap_base64"],
        prediction_label=data["prediction_label"],
        confidence=data["confidence"],
        p_cataract=data["p_cataract"],
        probabilities=data["probabilities"],
    )
