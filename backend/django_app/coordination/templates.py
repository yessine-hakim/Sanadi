"""Fixed wording used when the model cannot be reached. Lines never use values from facts."""
from __future__ import annotations

TEXT: dict[tuple[str, str], str] = {
    ("crisis", "patient"): "You are not alone. Please reach out to your care team or someone you trust right now, and contact emergency services if you are in immediate danger.",
    ("crisis", "caregiver"): "A crisis signal was detected in your family member's therapy session. Please check in with them now and help them contact their care team or emergency services if needed.",
    ("crisis", "doctor"): "A crisis was detected in the patient's AI therapy session. Please review and contact the patient promptly.",
    ("review_requested", "patient"): "A member of your care team will look at your recent sessions before your next one.",
    ("review_requested", "doctor"): "The session summary asked for a clinician review before this patient's next AI session.",
    ("no_doctor", "patient"): "You don't have a doctor linked yet. Link one in Care Circle so someone can follow up.",
    ("risk_critical", "patient"): "Your health risk level is now critical, so please contact your care team today.",
    ("risk_critical", "caregiver"): "Your family member's health risk level is now critical, so please check in with them and their care team today.",
    ("risk_critical", "doctor"): "This patient's health risk level is now critical and needs prompt review.",
    ("risk_up", "patient"): "Your health risk level has increased recently, so it is worth reviewing your care plan.",
    ("risk_up", "doctor"): "This patient's health risk level has increased and may need a review.",
    ("lab_out_of_range", "patient"): "A recent lab result is outside the expected range, so please talk to your care team about it.",
    ("lab_out_of_range", "doctor"): "A recent lab result for this patient is outside the expected range.",
    ("adherence_drop", "patient"): "You have missed some of your planned meals or exercise lately, so try to get back on track.",
    ("adherence_drop", "caregiver"): "Your family member has missed some planned meals or exercise lately, so a gentle check-in may help.",
    ("adherence_drop", "doctor"): "This patient has been skipping planned meals or exercise recently.",
    ("high_distress", "patient"): "Your latest check-in showed high emotional distress, so please consider reaching out to your care team or someone you trust.",
    ("high_distress", "caregiver"): "Your family member's latest check-in showed high emotional distress, so please check in with them.",
    ("high_distress", "doctor"): "This patient's latest assessment showed high emotional distress.",
    ("therapy_summary", "caregiver"): "Your family member had therapy sessions recently, and a summary is available to review.",
    ("therapy_summary", "doctor"): "This patient had therapy sessions recently, and a summary is available to review.",
}


def render(urgency: str, roles: dict[str, list[dict] | None]) -> dict[str, str | None]:
    opening = ["Daily care summary:"] if urgency == "digest" else []
    return {
        role: " ".join(opening + [TEXT[(i["kind"], role)] for i in items]) if items else None
        for role, items in roles.items()
    }
