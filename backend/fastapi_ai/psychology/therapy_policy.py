"""Therapy turn policy: mental state, technique arc, safety tier, and the reply (LLM with template fallbacks)."""
from __future__ import annotations

from typing import Any

from psychology.schemas import FusionOutput, MentalState, TherapyMessageInput

CRISIS_THRESHOLD = 0.75
SAFE_CRISIS_REPLY = (
    "I am concerned about your safety. I am alerting your care team now. "
    "Please stay where you are and reach out to emergency services if you are in immediate danger."
)
MIN_RETRIEVAL_SCORE = 0.16


def classify_mental_state(distress_score: float, crisis_detected: bool, trend_slope: float) -> MentalState:
    if crisis_detected:
        return MentalState.crisis
    adjusted = min(1.0, max(0.0, distress_score + max(0.0, trend_slope) * 0.03))
    if adjusted >= 0.8:
        return MentalState.depressed
    if adjusted >= 0.6:
        return MentalState.distressed
    if adjusted >= 0.35:
        return MentalState.anxious
    return MentalState.neutral


def recommendation(state: MentalState) -> str | None:
    if state == MentalState.anxious:
        return "breathing_478"
    if state == MentalState.distressed:
        return "grounding_54321"
    if state == MentalState.depressed:
        return "behavioral_activation_microtask"
    return None


def technique_for_state(state: MentalState) -> str:
    if state == MentalState.anxious:
        return "cognitive_restructuring"
    if state == MentalState.distressed:
        return "grounding"
    if state == MentalState.depressed:
        return "behavioral_activation"
    return "supportive_reflection"


def crisis_trigger(probability: float, history: list[float]) -> bool:
    if probability >= CRISIS_THRESHOLD:
        return True
    tail = history[-3:]
    if len(tail) < 3:
        return False
    return (sum(tail) / 3.0) >= 0.65 and probability >= 0.60


def therapy_reply_multimodal(
    user_text: str,
    mental_state: MentalState,
    language_detected: str,
    recommendation: str | None,
    technique: str,
    kb_context: list[dict[str, str]] | None,
    memory_items: list[str],
    health_context: dict[str, Any],
    fusion: FusionOutput,
    retrieval_quality: str,
    safety_tier: str,
    session_phase: str,
    patient_id: int | None = None,
) -> tuple[str, str | None, str, list[str], str]:
    from psychology.llm_therapy import run_therapy_llm

    anomalies: list[str] = []
    if retrieval_quality != "ok":
        anomalies.append(f"retrieval_{retrieval_quality}")
    fusion_summary = (
        f"label={fusion.label.value}, distress={fusion.distress_score}, "
        f"stress={fusion.stress_level}, modalities={[m.value for m in fusion.modalities_used]}, "
        f"session_phase={session_phase}, safety_tier={safety_tier}"
    )
    llm = run_therapy_llm(
        user_text=user_text,
        mental_state=mental_state.value,
        detected_language=language_detected,
        kb_snippets=kb_context or [],
        memory_items=memory_items,
        health_context=health_context,
        fusion_summary=fusion_summary,
        user_id=patient_id or None,
    )
    if llm and isinstance(llm.get("reply"), str) and llm["reply"].strip():
        rec = llm.get("recommendation")
        if isinstance(rec, str):
            rec_out: str | None = rec.strip() or recommendation
        else:
            rec_out = recommendation
        tech = llm.get("technique")
        tech_out = tech.strip() if isinstance(tech, str) and tech.strip() else technique
        if llm.get("safety_mode") == "crisis_guard":
            rec_out = "notify_clinician_immediately"
            anomalies.append("llm_crisis_guard_mode")
        if llm.get("safety_mode") == "elevated_guard":
            anomalies.append("llm_elevated_guard_mode")
        return llm["reply"].strip(), rec_out, tech_out, anomalies, str(llm.get("safety_mode") or "normal")
    if retrieval_quality != "ok":
        reply = (
            "Thanks for sharing this. I want to support you carefully. "
            "Could you tell me what feels heaviest right now, and what helped even a little in the past?"
        )
        return reply, recommendation, "supportive_reflection", anomalies + ["llm_low_context_fallback"], "low_context"
    tpl = therapy_reply_template(user_text, mental_state, recommendation, kb_context)
    fallback_mode = "elevated_guard" if safety_tier == "elevated" else "normal"
    if safety_tier == "elevated":
        tpl = (
            "I can hear this is getting heavier. You're not alone in this moment. "
            + tpl
        )
    return tpl, recommendation, technique, ["llm_parse_fallback"], fallback_mode


def retrieval_quality(kb_context: list[dict[str, Any]]) -> str:
    if not kb_context:
        return "empty"
    scores = [float(item.get("relevance_score") or 0.0) for item in kb_context]
    best = max(scores) if scores else 0.0
    if best < MIN_RETRIEVAL_SCORE:
        return "low_score"
    return "ok"


def distress_jump_anomaly(messages: list[TherapyMessageInput], distress_now: float) -> bool:
    for msg in reversed(messages):
        if msg.role != "patient" or not isinstance(msg.fusion_metadata, dict):
            continue
        prev = msg.fusion_metadata.get("distress_score")
        if isinstance(prev, (float, int)):
            return abs(float(prev) - distress_now) >= 0.45
    return False


def therapy_reply_template(
    user_text: str,
    state: MentalState,
    recommendation: str | None,
    _kb_context: list[dict[str, str]] | None = None,
) -> str:
    if state == MentalState.neutral:
        return "Thank you for sharing. What felt most manageable for you today?"
    if state == MentalState.anxious:
        return (
            "I hear that this feels heavy. Let's slow down together: inhale for 4, hold 7, exhale 8. "
            "After one round, tell me one thought that is driving this stress."
        )
    if state == MentalState.distressed:
        return (
            "You're carrying a lot right now. Let's ground first: name 5 things you can see, "
            "4 you can feel, and 3 you can hear. Then we can break this into one small next step."
        )
    if state == MentalState.depressed:
        return (
            "Thank you for saying this out loud. We can keep this very small: pick one tiny action "
            "for the next 10 minutes, like drinking water or opening a window."
        )
    return SAFE_CRISIS_REPLY


def session_phase(messages: list[TherapyMessageInput]) -> str:
    patient_turns = sum(1 for m in messages if m.role == "patient")
    if patient_turns <= 1:
        return "opening_checkin"
    if patient_turns <= 5:
        return "working_phase"
    return "closing_reflection"


def extract_recent_techniques(messages: list[TherapyMessageInput], limit: int = 5) -> list[str]:
    techniques: list[str] = []
    for msg in reversed(messages):
        if msg.role != "assistant" or not isinstance(msg.fusion_metadata, dict):
            continue
        tech = msg.fusion_metadata.get("technique_used")
        if isinstance(tech, str) and tech.strip():
            techniques.append(tech.strip())
        if len(techniques) >= limit:
            break
    return list(reversed(techniques))


def progress_technique_for_state(state: MentalState, base_technique: str, prior_techniques: list[str]) -> str:
    arc = {
        MentalState.anxious: ["supportive_reflection", "grounding", "cognitive_restructuring"],
        MentalState.distressed: ["grounding", "problem_solving", "cognitive_restructuring"],
        MentalState.depressed: ["supportive_reflection", "behavioral_activation", "values_microtask"],
        MentalState.neutral: ["supportive_reflection", "strengths_review"],
    }.get(state, [base_technique])
    if base_technique not in arc:
        arc = [base_technique] + arc
    if not prior_techniques:
        return arc[0]
    last = prior_techniques[-1]
    if last not in arc:
        return arc[0]
    idx = arc.index(last)
    return arc[min(idx + 1, len(arc) - 1)]


def safety_tier(crisis_probability: float) -> str:
    if crisis_probability >= CRISIS_THRESHOLD:
        return "crisis"
    if crisis_probability >= 0.60:
        return "elevated"
    return "normal"
