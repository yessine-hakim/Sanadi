"""LLM-backed alert content generator (AI gateway, small tier).

Turns a fusion result + tier transition into a patient-facing alert (title +
plain-language explanation + next steps).

Falls back gracefully (returns None) on any failure so the caller can use
deterministic templates instead.
"""
from __future__ import annotations

import json
import logging

from core import llm

logger = logging.getLogger(__name__)


_TIER_LABELS = {"low": "LOW", "high": "HIGH", "critical": "CRITICAL"}
_GRADE_NAMES = ("No DR", "Mild NPDR", "Moderate NPDR", "Severe NPDR", "Proliferative DR")


def _build_signals_summary(fusion_result: dict) -> str:
    """Category, its evidence, and any severe scan findings. No scores or percentages."""
    category = str(fusion_result.get("category") or "insufficient").replace("_", " ")
    parts = [f"- ADA glycemic category: {category}"]
    evidence = fusion_result.get("evidence") or {}
    if evidence:
        parts.append(f"- Evidence behind the category: {json.dumps(evidence, default=str)}")
    features = fusion_result.get("features", {}) or {}
    dr_grade = int(fusion_result.get("dr_grade", 0))
    if features.get("p_dr_v51") is not None:
        if 0 < dr_grade < len(_GRADE_NAMES):
            parts.append(f"- Fundus scan: detected {_GRADE_NAMES[dr_grade]}")
        else:
            parts.append("- Fundus scan: no diabetic retinopathy detected")
    if features.get("p_ulcer") is not None and float(features["p_ulcer"]) >= 0.5:
        parts.append("- Foot scan: possible ulcer detected")
    if int(fusion_result.get("cataract_grade", 0)) > 0:
        parts.append(f"- Cataract scan: grade {int(fusion_result['cataract_grade'])}")
    return "\n".join(parts)


def _build_prompt(new_tier: str, previous_tier: str | None, fusion_result: dict) -> str:
    override_reason = fusion_result.get("override_reason")

    if previous_tier is None:
        transition = "First risk assessment ever for this patient."
    else:
        prev_up = previous_tier.upper()
        if prev_up == new_tier:
            transition = f"Re-assessed; tier is still {new_tier}."
        else:
            transition = f"Tier just changed from {prev_up} to {new_tier}."

    signals = _build_signals_summary(fusion_result)

    extra = ""
    if override_reason:
        extra = f"\n- Clinical override triggered: {override_reason}"

    return f"""You are a clinical AI assistant generating a patient-facing health alert about diabetes risk. The tier comes from the patient's ADA glycemic category (rule-based). Do not quote any chance, odds or percentage of having diabetes.

Generate ONE alert in English, plain-language, empathetic but factual. Address the patient directly using "you".

CONTEXT:
- New risk tier: {new_tier}
- {transition}
- Contributing signals:
{signals}{extra}

OUTPUT (return ONLY this JSON, no markdown, no extra text):
{{
  "title": "Short headline (max 80 chars). For tier change, mention the change. For first assessment, mention current tier.",
  "explanation": "60-120 word paragraph explaining why this tier was assigned. Reference the most influential signals. No medical jargon (or define them). Use 'you'.",
  "next_steps": ["First concrete action", "Second concrete action", "Third concrete action"]
}}

RULES:
- title: plain English, no emoji
- explanation: empathetic, factual, second-person ("you"); decode acronyms like HbA1c
- next_steps: 2-4 concrete, time-framed actions the patient can act on this week
- For CRITICAL: emphasize urgency, use "as soon as possible"
- For HIGH: emphasize follow-up within 3-6 months
- For LOW: positive reinforcement + maintain healthy habits
- For tier improvement (e.g. CRITICAL -> HIGH): acknowledge the improvement explicitly
- For tier escalation (e.g. HIGH -> CRITICAL): explain what NEW signal triggered the change
"""


def generate_alert_with_llm(
    new_tier: str,
    previous_tier: str | None,
    fusion_result: dict,
    *,
    user_id: int | None = None,
) -> tuple[str, str] | None:
    """Generate (title, message) for a HealthAlert via the AI gateway.

    Returns None on any failure (gateway unconfigured/unavailable, quota,
    malformed JSON, missing fields). The caller falls back to deterministic
    templates.
    """
    if not llm.is_configured():
        return None

    prompt = _build_prompt(new_tier, previous_tier, fusion_result)

    try:
        result = llm.chat(
            "small",
            [{"role": "user", "content": prompt}],
            user_id=user_id,
            feature="alert",
            temperature=0.3,
            max_tokens=600,
            response_format={"type": "json_object"},
        )
        if not result.text:
            logger.warning("alert_generator: gateway returned empty content")
            return None
        data = json.loads(result.text)
    except (llm.AIUnavailable, llm.AIQuotaExceeded) as exc:
        logger.warning("alert_generator: AI gateway unavailable: %s", exc)
        return None
    except Exception:
        logger.exception("alert_generator: LLM call failed")
        return None

    title = str(data.get("title", "")).strip()
    explanation = str(data.get("explanation", "")).strip()
    next_steps = data.get("next_steps", [])

    if not title or not explanation or not isinstance(next_steps, list) or len(next_steps) == 0:
        logger.warning("alert_generator: gateway returned incomplete data: %s", data)
        return None

    # Cap title length defensively (DB column is varchar; keep readable).
    if len(title) > 200:
        title = title[:197].rstrip() + "…"

    next_steps_lines = "\n".join(
        f"{idx + 1}. {str(step).strip()}" for idx, step in enumerate(next_steps) if str(step).strip()
    )
    message = f"{explanation}\n\nNext steps:\n{next_steps_lines}"
    return title, message
