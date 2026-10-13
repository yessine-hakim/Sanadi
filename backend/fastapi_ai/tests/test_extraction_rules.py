from extraction.services.extraction_rules import run_rule_validation


def test_document_type_lab():
    out = run_rule_validation("Laboratory report — reference range for HbA1c.")
    assert out["document_type"] == "lab_report"
