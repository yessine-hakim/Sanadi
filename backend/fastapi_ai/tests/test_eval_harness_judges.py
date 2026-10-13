"""The evaluation harnesses judge with the Azure deployment (no Groq); each falls back cleanly when it is not set up."""

from types import SimpleNamespace

import pytest

from core import llm
from core.config import settings


@pytest.fixture
def azure(monkeypatch):
    monkeypatch.setattr(settings, "azure_openai_endpoint", "https://x.test")
    monkeypatch.setattr(settings, "azure_openai_api_key", "k")
    monkeypatch.setattr(settings, "azure_openai_deployment_small", "dep-small")
    monkeypatch.setattr(settings, "azure_openai_deployment_large", "dep-large")


@pytest.fixture
def no_azure(monkeypatch):
    monkeypatch.setattr(settings, "azure_openai_endpoint", "")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)


def _rows():
    return [SimpleNamespace(question="what is a1c", answer="a1c is average glucose")]


# ---- psychology: answer-relevancy supplement (RAGAS harness)

def test_answer_relevancy_scores_come_from_the_azure_judge(azure, monkeypatch):
    from psychology.evaluation import run_ragas_eval as m

    seen = {}
    monkeypatch.setattr(llm, "chat", lambda tier, msgs, **kw: seen.update(tier=tier, kw=kw) or SimpleNamespace(text='{"score": 0.8}'))
    assert m._answer_relevancy_supplement(_rows()) == ([0.8], "azure_json")
    assert seen["tier"] == "large"
    assert seen["kw"]["user_id"] is None and seen["kw"]["response_format"] == {"type": "json_object"}


def test_answer_relevancy_accepts_a_fenced_json_reply(azure, monkeypatch):
    from psychology.evaluation import run_ragas_eval as m

    monkeypatch.setattr(llm, "chat", lambda *a, **k: SimpleNamespace(text='```json\n{"score": 0.4}\n```'))
    assert m._answer_relevancy_supplement(_rows())[0] == [0.4]


def test_answer_relevancy_row_failure_falls_back_to_word_overlap(azure, monkeypatch):
    from psychology.evaluation import run_ragas_eval as m

    def down(*a, **k):
        raise llm.AIUnavailable("down")

    monkeypatch.setattr(llm, "chat", down)
    scores, engine = m._answer_relevancy_supplement(_rows())
    assert engine == "azure_json" and scores == [m._word_overlap("a1c is average glucose", "what is a1c")]


def test_answer_relevancy_without_azure_is_lexical(no_azure):
    from psychology.evaluation import run_ragas_eval as m

    assert m._answer_relevancy_supplement(_rows())[1] == "lexical_overlap"


def test_ragas_run_without_azure_reports_why(no_azure):
    pytest.importorskip("datasets")
    from psychology.evaluation import run_ragas_eval as m

    rows = [SimpleNamespace(sample_id="s", question="q", answer="a", contexts=["c"], expected_answer="e",
                            recommendation="none")]
    out = m.run_ragas_eval(rows)
    assert out["engine"] == "fallback" and "Azure OpenAI is not configured" in out["fallback_reason"]


# ---- psychology: DeepEval harness

def test_psychology_deepeval_without_azure_reports_why(no_azure):
    pytest.importorskip("deepeval")
    from psychology.evaluation import run_deepeval_eval as m

    rows = [SimpleNamespace(sample_id="s", question="what is a1c", answer="a1c is average glucose",
                            expected_answer="e", recommendation="none")]
    out = m.run_deepeval_eval(rows)
    assert out["engine"] == "fallback" and "Azure OpenAI is not configured" in out["fallback_reason"]


# ---- extraction / wellness judge selection

def test_extraction_auto_judge_prefers_azure_then_openai_then_none(monkeypatch, azure):
    pytest.importorskip("deepeval")
    from extraction.evaluation import run_deepeval_eval as m

    assert m._build_judge_model("auto", None).get_model_name() == "azure:dep-large"
    monkeypatch.setattr(settings, "azure_openai_endpoint", "")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    assert m._build_judge_model("auto", None) is None


def test_extraction_judge_rejects_unknown_providers(no_azure):
    from extraction.evaluation import run_deepeval_eval as m

    with pytest.raises(ValueError, match="auto, azure, openai, litellm"):
        m._build_judge_model("groq", None)


def test_wellness_auto_provider_order(monkeypatch, azure):
    from wellness.evaluation import run_deepeval_eval as m

    assert m._resolve_judge_provider("auto") == "azure"
    monkeypatch.setattr(settings, "azure_openai_endpoint", "")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    assert m._resolve_judge_provider("auto") == "openai"
    monkeypatch.delenv("OPENAI_API_KEY")
    assert m._resolve_judge_provider("auto") is None


def test_wellness_azure_judge_is_none_when_unconfigured(no_azure):
    pytest.importorskip("deepeval")
    from wellness.evaluation import run_deepeval_eval as m

    assert m._build_judge_model("azure") is None
