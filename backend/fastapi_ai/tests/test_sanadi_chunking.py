"""Sanadi markdown KB chunking / topic tagging."""

from __future__ import annotations

from pathlib import Path

import pytest

from psychology.chunking import (
    chunk_sanadi_kb_markdown,
    pack_markdown_kb_body,
    sanadi_section_content_type,
    sanadi_section_instrument,
    sanadi_section_topic,
)


def test_sanadi_section_topic_buckets() -> None:
    assert sanadi_section_topic(0) == "meta"
    assert sanadi_section_topic(1) == "concept"
    assert sanadi_section_topic(2) == "assessment"
    assert sanadi_section_topic(12) == "assessment"
    assert sanadi_section_topic(13) == "intervention"
    assert sanadi_section_topic(21) == "referral"
    assert sanadi_section_topic(22) == "care_system"
    assert sanadi_section_topic(26) == "lifestyle_communication"
    assert sanadi_section_topic(27) == "disordered_eating"
    assert sanadi_section_topic(28) == "assistant_routing"


def test_sanadi_section_instrument_from_title() -> None:
    assert sanadi_section_instrument("Diabetes Distress Scale DDS-17: Screening Questions") == "DDS17"
    assert sanadi_section_instrument("CBT Responses to Emotional Burden (DDS-A High)") == "DDS17"
    assert sanadi_section_instrument("Type 1 Diabetes Distress Scale T1-DDS: Clinical Overview") == "T1DDS"
    assert sanadi_section_instrument("Problem Areas in Diabetes Scale PAID-20: Screening Questions") == "PAID20"
    assert sanadi_section_instrument("PHQ-9 Scoring and Clinical Response") == "PHQ9"
    assert sanadi_section_instrument("CBT Techniques for Depression in Diabetes") == "PHQ9"
    assert sanadi_section_instrument("GAD-7 Scoring and Clinical Interpretation") == "GAD7"
    assert sanadi_section_instrument("CBT Techniques for Anxiety in Diabetes") == "GAD7"
    assert sanadi_section_instrument("Hypoglycemia Fear Survey HFS-II: Clinical Overview") == "HFSII"
    assert sanadi_section_instrument("Insulin Treatment Appraisal Scale ITAS: Clinical Overview") == "ITAS"
    assert sanadi_section_instrument("Motivational Interviewing Principles for Diabetes Self-Management") is None
    assert sanadi_section_instrument("When to Refer to a Behavioral Health Professional") is None
    assert sanadi_section_instrument("Sanadi Distress State Mapping to Clinical Domains") is None


def test_sanadi_section_content_type_from_title() -> None:
    assert sanadi_section_content_type("DDS-17 Scoring and Clinical Interpretation") == "scoring_rules"
    assert sanadi_section_content_type("Diabetes Distress Scale DDS-17: Screening Questions") == "items"
    assert sanadi_section_content_type("Hypoglycemia Fear Survey HFS-II: Clinical Overview") == "clinical_guidance"
    assert sanadi_section_content_type("CBT Responses to Emotional Burden (DDS-A High)") == "clinical_response"
    assert sanadi_section_content_type("When to Refer to a Behavioral Health Professional") == "referral_criteria"
    assert sanadi_section_content_type("Sanadi Distress State Mapping to Clinical Domains") == "state_mapping"
    assert sanadi_section_content_type("ADA Standards: Psychosocial Screening Recommendations") == "guideline_recommendation"
    assert sanadi_section_content_type("Disordered Eating in Diabetes: Screening and Response") == "clinical_guidance"
    assert sanadi_section_content_type("What Is Diabetes Distress") == "concept"


def test_pack_markdown_kb_body_multi_paragraph_pack() -> None:
    """Markdown packer splits long prose without invoking PDF cleaners."""
    body = (
        "Introduction paragraph carries substantive clinical wording for retrieval quality checks. "
        "* 42\n\n"
        "Follow-on paragraph repeats wording for packing tests sufficiently. " * 18
    )
    parts = pack_markdown_kb_body(body, chunk_size=320)
    assert len(parts) >= 2
    merged = "\n".join(parts)
    assert "Introduction paragraph" in merged
    assert "Follow-on paragraph" in merged


def test_chunk_sanadi_kb_real_file_sections() -> None:
    root = Path(__file__).resolve().parents[3] / "psychology data" / "sanadi_knowledge_base.md"
    if not root.is_file():
        pytest.skip(f"private KB fixture not present: {root}")
    raw = root.read_text(encoding="utf-8")
    chunks = chunk_sanadi_kb_markdown(raw)
    by_id = {str(c["chunk_id"]): c for c in chunks}
    assert len(chunks) == 29
    assert by_id["SANADI_PREAMBLE"]["sanadi_topic"] == "meta"
    assert by_id["SANADI_PREAMBLE"]["section_index"] == 0
    assert by_id["SANADI_S01"]["sanadi_topic"] == "concept"
    assert by_id["SANADI_S01"]["section_index"] == 1
    assert by_id["SANADI_S02"]["sanadi_topic"] == "assessment"
    assert by_id["SANADI_S21"]["sanadi_topic"] == "referral"
    assert by_id["SANADI_S28"]["sanadi_topic"] == "assistant_routing"
    assert by_id["SANADI_PREAMBLE"]["instrument"] is None
    assert by_id["SANADI_PREAMBLE"]["content_type"] == "meta"
    assert by_id["SANADI_S01"]["instrument"] is None
    assert by_id["SANADI_S01"]["content_type"] == "concept"
    assert by_id["SANADI_S02"]["instrument"] == "DDS17"
    assert by_id["SANADI_S02"]["content_type"] == "items"
    assert by_id["SANADI_S07"]["instrument"] == "PHQ9"
    assert by_id["SANADI_S07"]["content_type"] == "scoring_rules"
    assert by_id["SANADI_S14"]["instrument"] == "DDS17"
    assert by_id["SANADI_S14"]["content_type"] == "clinical_response"
    assert by_id["SANADI_S21"]["instrument"] is None
    assert by_id["SANADI_S21"]["content_type"] == "referral_criteria"
    assert by_id["SANADI_S28"]["instrument"] is None
    assert by_id["SANADI_S28"]["content_type"] == "state_mapping"


def test_chunk_sanadi_minimal_fixture() -> None:
    raw = (
        "# Title line\n\nPreamble prose with enough letters for quality threshold validation here.\n\n"
        "---\n\n"
        "## SECTION 1 — Test Section\n\n"
        "First paragraph in section one with adequate length.\n\n"
        "Second paragraph continues the clinical content meaningfully.\n"
    )
    chunks = chunk_sanadi_kb_markdown(raw)
    ids = [c["chunk_id"] for c in chunks]
    assert "SANADI_PREAMBLE" in ids
    assert any(i.startswith("SANADI_S01") for i in ids)
    sec = next(c for c in chunks if c["chunk_id"].startswith("SANADI_S01"))
    assert sec["sanadi_topic"] == "concept"
    assert sec["section_index"] == 1
