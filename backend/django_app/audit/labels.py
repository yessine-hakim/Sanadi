"""Friendly names for the `resource` values in the log: Django url_names and FastAPI endpoint function names."""

_LABELS = {
    # Django url_names
    "documents-list-create": "Medical documents",
    "documents-detail": "Medical document",
    "documents-download": "Document download",
    "documents-preview": "Document preview",
    "medications-list": "Medications",
    "monitoring-medications": "Medications",
    "monitoring-lab-results": "Lab results",
    "clinical-summary": "Clinical summary",
    "clinical-priorities": "Clinical priorities",
    "clinical-imaging-queue": "Imaging queue",
    "clinical-preconsultation": "Pre-consultation summary",
    "monitoring-alerts": "Health alerts",
    "monitoring-timeline": "Health timeline",
    "monitoring-progression": "Progression summary",
    "monitoring-risk-stratification": "Risk stratification",
    "monitoring-screening-history": "Screening history",
    "monitoring-disease-progression": "Disease progression",
    "nutrition-exercise": "Exercise plan",
    "nutrition-exercise-status": "Exercise plan",
    "nutrition-meal-status": "Meal plan",
    "wellness-plan-current": "Wellness plan",
    "wellness-plan-detail": "Wellness plan",
    "wellness-plan-generate": "Wellness plan",
    "wellness-plan-regenerate-day": "Wellness plan",
    "care-circle-updates": "Care circle updates",
    "care-circle-appointments": "Appointments",
    # FastAPI endpoint function names
    "priority_review": "Clinical priority review",
    "infer_dfu_segmentation": "Foot ulcer analysis",
    "dfu_segmentation_xai": "Foot ulcer analysis",
    "infer_thermal_foot_diabetes": "Thermal foot analysis",
    "thermal_foot_gradcam": "Thermal foot analysis",
    "infer_retinopathy": "Retinopathy analysis",
    "retinopathy_gradcam": "Retinopathy analysis",
    "start_session": "Wellbeing session",
    "message": "Wellbeing session",
    "get_session": "Wellbeing session",
    "end_session": "Wellbeing session",
    "session_history": "Wellbeing session history",
    "trends": "Wellbeing trends",
    "crisis_events": "Wellbeing alerts",
    "crisis_acknowledge": "Wellbeing alerts",
    "emotion_frame": "Wellbeing emotion check",
    "emotion_stream": "Wellbeing emotion check",
    "physician_clear_gate": "Wellbeing clearance",
}


def resource_label(resource: str) -> str:
    return _LABELS.get(resource) or resource.replace("-", " ").replace("_", " ").capitalize()
