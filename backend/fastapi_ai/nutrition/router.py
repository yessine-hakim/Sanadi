import json
import logging
import os
import shutil
import threading
import uuid
from typing import Optional
from fastapi import APIRouter, Depends, File, UploadFile, Form, HTTPException
from core.llm import AIQuotaExceeded, AIUnavailable
from core.patient_access import claim_user_id
from core.rbac import require_roles
from .pipeline_nutrition import PipelineNutrition
from .profil_schema import ProfilUtilisateur

router = APIRouter(prefix="/nutrition", tags=["nutrition"])
logger = logging.getLogger(__name__)
_IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp"}

# Pipeline instance to be initialized at startup
pipeline: Optional[PipelineNutrition] = None
_pipeline_lock = threading.Lock()

def get_pipeline():
    global pipeline
    if pipeline is None:
        # Fallback if lifespan didn't run (e.g. testing). Sync deps run in the threadpool, so
        # concurrent first calls must not each load the models.
        with _pipeline_lock:
            if pipeline is None:
                try:
                    pipeline = PipelineNutrition()
                except EnvironmentError as e:
                    raise AIUnavailable(str(e)) from e
    return pipeline

@router.post("/analyse")
def analyse_meal(
    image: UploadFile = File(...),
    profil: str = Form(...),
    claims: dict = Depends(require_roles("patient", "doctor")),
    _pipeline: PipelineNutrition = Depends(get_pipeline),
):
    """
    Analyzes a food photo and returns a personalized diabetes nutrition report.
    """
    # 1. Validate Profile
    try:
        profil_dict = json.loads(profil)
        profil_obj = ProfilUtilisateur(**profil_dict)
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Invalid profile data: {str(e)}")

    # 2. Save temporary image
    temp_dir = "tmp"
    os.makedirs(temp_dir, exist_ok=True)
    # Never trust the client filename: it could escape tmp/ or collide with another user's upload.
    ext = os.path.splitext(image.filename or "")[1].lower()
    temp_path = os.path.join(temp_dir, f"{uuid.uuid4().hex}{ext if ext in _IMAGE_EXTS else '.jpg'}")
    
    with open(temp_path, "wb") as buffer:
        shutil.copyfileobj(image.file, buffer)

    try:
        # 3. Run Pipeline
        rapport = _pipeline.analyser(temp_path, profil_obj.model_dump(), user_id=claim_user_id(claims) or None)
        return rapport
    except (AIQuotaExceeded, AIUnavailable):
        raise
    except Exception:
        logger.exception("Meal analysis failed")
        raise HTTPException(status_code=500, detail="Meal analysis failed.")
    finally:
        # 4. Cleanup
        if os.path.exists(temp_path):
            os.remove(temp_path)


@router.get("/health")
def health_check():
    return {
        "status": "ok",
        "pipeline_ready": pipeline is not None
    }
