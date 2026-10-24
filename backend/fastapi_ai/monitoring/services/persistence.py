"""DB I/O for the monitoring axis (Supabase via shared psycopg pool).

Reads the glycemic status + latest screening scores; writes RiskAssessment +
HealthAlert. All functions return None / empty on DB failures (graceful).
"""
from __future__ import annotations

import json
import logging
from datetime import datetime, timezone

from core.db import get_connection_pool

logger = logging.getLogger(__name__)

# Guardrail for JSONField / payload size (base64 image blobs).
_MAX_METADATA_BLOB_CHARS = 4_000_000
_METADATA_BLOB_KEYS = frozenset({"heatmap_base64", "shap_plot_base64"})


def _trim_screening_metadata_blobs(metadata: dict) -> dict:
    """Drop oversized base64 blobs so INSERT/UPDATE does not explode row size."""
    if not metadata:
        return {}
    out = dict(metadata)
    for key in _METADATA_BLOB_KEYS:
        val = out.get(key)
        if isinstance(val, str) and len(val) > _MAX_METADATA_BLOB_CHARS:
            logger.warning(
                "Omitting oversized screening metadata key %r (%d chars)",
                key,
                len(val),
            )
            out.pop(key, None)
    return out


# ─── Modality ↔ fusion-feature key mapping ───────────────────────────────────
# Maps screening_screeningresult.modality (Django enum) to the dict key
# used by the tier derivation and the alert text.
MODALITY_TO_FEATURE = {
    "retinopathy": "p_dr_v51",
    "infrared":    "p_thermal",
    "tongue":      "p_tongue",
    "foot_ulcer":  "p_ulcer",
    "cataract":    "p_cataract",
}


def fetch_latest_screening_scores(user_id: int) -> dict[str, dict]:
    """Read latest ScreeningResult per modality for this patient.

    Returns dict mapping fusion feature key (e.g. 'p_dr_v51') to:
        {'score': float, 'metadata': dict, 'captured_at': datetime}
    Modalities not yet captured for this patient are simply absent.
    """
    pool = get_connection_pool()
    if pool is None:
        return {}

    out: dict[str, dict] = {}
    with pool.connection() as conn, conn.cursor() as cur:
        # DISTINCT ON (modality) keeps only the most recent row per modality.
        cur.execute(
            """
            SELECT DISTINCT ON (modality)
                   modality, score, metadata, captured_at
              FROM screening_screeningresult
             WHERE patient_id = %s
             ORDER BY modality, captured_at DESC
            """,
            (user_id,),
        )
        for modality, score, metadata, captured_at in cur.fetchall():
            feature_key = MODALITY_TO_FEATURE.get(modality)
            if feature_key is None:
                continue
            out[feature_key] = {
                "score": float(score),
                "metadata": metadata if isinstance(metadata, dict) else {},
                "captured_at": captured_at,
            }
    return out


def persist_screening_result(
    user_id: int,
    modality: str,
    score: float,
    risk_label: str,
    model_version: str,
    metadata: dict | None = None,
    captured_at: datetime | None = None,
) -> int | None:
    """Insert a ScreeningResult row. Used by inference routes (DR, Thermal, Tongue)."""
    pool = get_connection_pool()
    if pool is None:
        return None

    captured_at = captured_at or datetime.now(timezone.utc)
    metadata = _trim_screening_metadata_blobs(metadata or {})
    now = datetime.now(timezone.utc)

    with pool.connection() as conn, conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO screening_screeningresult
                (patient_id, modality, score, risk_label, model_version, metadata,
                 captured_at, created_at)
            VALUES (%s, %s, %s, %s, %s, %s::jsonb, %s, %s)
            RETURNING id
            """,
            (user_id, modality, score, risk_label, model_version,
             json.dumps(metadata), captured_at, now),
        )
        new_id = cur.fetchone()[0]
        conn.commit()
    return int(new_id)


def merge_latest_screening_metadata(
    user_id: int,
    modality: str,
    patch: dict,
) -> bool:
    """Merge ``patch`` into the newest ScreeningResult row for this patient + modality.

    Uses PostgreSQL jsonb ``||`` (shallow merge at top-level keys). Returns True if a
    row was updated. No-op when the DB pool is unavailable, ``patch`` is empty, or
    JSON serialization fails.
    """
    pool = get_connection_pool()
    if pool is None or not patch:
        return False

    patch = _trim_screening_metadata_blobs(patch)
    if not patch:
        return False

    try:
        dumped = json.dumps(patch)
    except (TypeError, ValueError):
        logger.warning("merge_latest_screening_metadata: patch not JSON-serializable")
        return False

    with pool.connection() as conn, conn.cursor() as cur:
        cur.execute(
            """
            UPDATE screening_screeningresult AS s
               SET metadata = COALESCE(s.metadata, '{}'::jsonb) || %s::jsonb
             WHERE s.id = (
               SELECT id FROM screening_screeningresult
                WHERE patient_id = %s AND modality = %s
                ORDER BY captured_at DESC, created_at DESC
                LIMIT 1
             )
            """,
            (dumped, user_id, modality),
        )
        updated = cur.rowcount > 0
        conn.commit()
    return updated


def fetch_glycemic_status(user_id: int) -> dict | None:
    """Django-owned ADA status row (category, tier, evidence); None when the patient has none yet."""
    pool = get_connection_pool()
    if pool is None:
        return None
    with pool.connection() as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT category, tier, evidence FROM monitoring_glycemicstatus WHERE patient_id = %s",
            (user_id,),
        )
        row = cur.fetchone()
    if not row:
        return None
    return {"category": row[0], "tier": row[1], "evidence": row[2] if isinstance(row[2], dict) else {}}


_TIER_SCORE = {"low": 0.1, "high": 0.6, "critical": 0.95}


def _risk_assessment_values(fusion_result: dict) -> tuple[str, float, float, dict]:
    """Row values for monitoring_riskassessment: (tier, score, confidence, drivers)."""
    # Django RiskAssessment.Tier choices use lowercase values.
    tier = (fusion_result.get("tier") or "low").lower()
    category = fusion_result.get("category") or "insufficient"
    score = _TIER_SCORE.get(tier, 0.1)
    confidence = 0.0 if category == "insufficient" else 1.0

    drivers = {
        "category": category,
        "reasons": fusion_result.get("reasons", []),
        "recommendation": fusion_result.get("recommendation"),
        "override_reason": fusion_result.get("override_reason"),
        "evidence": fusion_result.get("evidence", {}),
        "n_models_used": 0,  # no model is involved any more; kept for older readers
    }
    return tier, score, confidence, drivers


def persist_risk_assessment(user_id: int, fusion_result: dict) -> int | None:
    """Insert a RiskAssessment row. Returns the new id or None on failure/error."""
    if fusion_result.get("error"):
        logger.warning("Skipping persist: fusion error %s", fusion_result.get("error"))
        return None

    pool = get_connection_pool()
    if pool is None:
        logger.warning("Cannot persist RiskAssessment for patient %s: pool unavailable", user_id)
        return None

    tier, score, confidence, drivers = _risk_assessment_values(fusion_result)

    now = datetime.now(timezone.utc)
    with pool.connection() as conn, conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO monitoring_riskassessment
                (patient_id, tier, score, confidence, drivers, assessed_at, created_at)
            VALUES (%s, %s, %s, %s, %s::jsonb, %s, %s)
            RETURNING id
            """,
            (user_id, tier, score, confidence, json.dumps(drivers), now, now),
        )
        new_id = cur.fetchone()[0]
        conn.commit()
    return int(new_id)


_TIER_RANK = {"low": 0, "moderate": 1, "high": 2, "critical": 3}
_GRADE_NAMES = ("No DR", "Mild NPDR", "Moderate NPDR", "Severe NPDR", "Proliferative DR")


def fetch_previous_tier(user_id: int, exclude_assessment_id: int | None = None) -> str | None:
    """Return the tier of the second-most-recent RiskAssessment (= the one before
    the current one). Used to decide whether a tier threshold was crossed.
    """
    pool = get_connection_pool()
    if pool is None:
        return None
    with pool.connection() as conn, conn.cursor() as cur:
        if exclude_assessment_id is not None:
            cur.execute(
                """
                SELECT tier FROM monitoring_riskassessment
                 WHERE patient_id = %s AND id <> %s
                 ORDER BY assessed_at DESC, created_at DESC
                 LIMIT 1
                """,
                (user_id, exclude_assessment_id),
            )
        else:
            cur.execute(
                """
                SELECT tier FROM monitoring_riskassessment
                 WHERE patient_id = %s
                 ORDER BY assessed_at DESC, created_at DESC
                 LIMIT 1
                """,
                (user_id,),
            )
        row = cur.fetchone()
    return str(row[0]).lower() if row else None


def _category_label(category: str | None) -> str:
    return (category or "insufficient").replace("_", " ")


def _build_alert_content(
    new_tier: str, previous_tier: str | None, fusion_result: dict
) -> tuple[str, str]:
    """Build (title, message) using plain-language templates.

    Title encodes the threshold transition (escalated / improved / first time).
    Message bundles a brief explanation of contributing factors + next steps.
    """
    new_rank = _TIER_RANK.get(new_tier.lower(), 0)
    prev_rank = _TIER_RANK.get(previous_tier.lower(), -1) if previous_tier else -1

    # ── Title ──────────────────────────────────────────────────────────────
    if previous_tier is None:
        if new_tier == "CRITICAL":
            title = "Diabetes risk classified as CRITICAL"
        elif new_tier == "HIGH":
            title = "Diabetes risk classified as HIGH"
        else:
            title = f"Initial risk assessment: {new_tier}"
    elif new_rank > prev_rank:
        title = f"Risk escalated from {previous_tier.upper()} to {new_tier} - new signals confirmed risk"
    elif new_rank < prev_rank:
        title = f"Risk improved from {previous_tier.upper()} to {new_tier}"
    else:
        title = f"Risk reassessed: still {new_tier}"

    # ── Body : explanation + next steps ────────────────────────────────────
    features = fusion_result.get("features", {}) or {}
    dr_grade = int(fusion_result.get("dr_grade", 0))

    lines = [
        f"Your ADA glycemic category is {_category_label(fusion_result.get('category'))}.",
        "",
        "Why:",
    ]
    lines += [f"- {r}." for r in fusion_result.get("reasons", [])]

    if features.get("p_dr_v51") is not None:
        if dr_grade > 0:
            grade_label = _GRADE_NAMES[dr_grade] if dr_grade < len(_GRADE_NAMES) else f"grade {dr_grade}"
            lines.append(f"- Fundus scan detected {grade_label}.")
        else:
            lines.append("- Fundus scan analysed; no diabetic retinopathy detected.")
    if features.get("p_ulcer") is not None and float(features["p_ulcer"]) >= 0.5:
        lines.append("- Foot scan detected a possible ulcer.")
    if int(fusion_result.get("cataract_grade", 0)) > 0:
        lines.append(f"- Cataract scan detected grade {int(fusion_result['cataract_grade'])}.")

    lines.append("")
    lines.append("Next steps:")
    if new_tier == "CRITICAL":
        lines += [
            "1. Schedule an immediate consultation with your endocrinologist or specialist.",
            "2. Continue daily blood glucose monitoring and log every reading.",
            "3. Review medication compliance and lifestyle (diet, activity) with your doctor.",
        ]
    elif new_tier == "HIGH":
        lines += [
            "1. Book a consultation with a specialist within the next 3-6 months.",
            "2. Maintain regular blood glucose monitoring at home.",
            "3. Bring your latest fundus / foot / tongue scans to your next visit.",
        ]
    else:
        lines += [
            "1. Continue annual diabetes screening.",
            "2. Maintain a healthy diet and regular physical activity.",
        ]

    message = "\n".join(lines)
    return title, message


def persist_health_alert(
    user_id: int,
    assessment_id: int,
    fusion_result: dict,
    previous_tier: str | None = None,
) -> int | None:
    """Threshold-crossed alerts only.

    Skips the insert when the tier did not change vs the previous assessment.
    On a new tier (or the very first assessment when tier >= HIGH), inserts a
    plain-language alert with explanation + next steps.
    """
    tier = (fusion_result.get("tier") or "").upper()
    if tier not in ("HIGH", "CRITICAL"):
        return None

    new_tier_lower = tier.lower()
    if previous_tier is not None and previous_tier == new_tier_lower:
        # Not a threshold transition; don't spam the alerts feed.
        return None

    pool = get_connection_pool()
    if pool is None:
        return None

    severity = "warning" if tier == "HIGH" else "critical"
    # Try LLM first (AI gateway); fall back to deterministic templates.
    from monitoring.services.alert_generator import generate_alert_with_llm

    llm_output = generate_alert_with_llm(tier, previous_tier, fusion_result, user_id=user_id)
    if llm_output is not None:
        title, message = llm_output
    else:
        title, message = _build_alert_content(tier, previous_tier, fusion_result)

    now = datetime.now(timezone.utc)
    with pool.connection() as conn, conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO monitoring_healthalert
                (patient_id, risk_assessment_id, title, message, severity, status,
                 triggered_at, created_at)
            VALUES (%s, %s, %s, %s, %s, 'active', %s, %s)
            RETURNING id
            """,
            (user_id, assessment_id, title, message, severity, now, now),
        )
        new_id = cur.fetchone()[0]
        conn.commit()
    return int(new_id)
