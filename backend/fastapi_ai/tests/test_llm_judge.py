"""Judges for the offline evaluation harnesses are served by the Azure gateway."""

import asyncio
from types import SimpleNamespace

import pytest

from core import llm, llm_judge
from core.config import settings


@pytest.fixture(autouse=True)
def configured(monkeypatch):
    monkeypatch.setattr(settings, "azure_openai_endpoint", "https://x.test")
    monkeypatch.setattr(settings, "azure_openai_api_key", "k")
    monkeypatch.setattr(settings, "azure_openai_deployment_small", "dep-small")
    monkeypatch.setattr(settings, "azure_openai_deployment_large", "dep-large")


def test_judge_configured_follows_the_gateway(monkeypatch):
    assert llm_judge.judge_configured() is True
    monkeypatch.setattr(settings, "azure_openai_endpoint", "")
    assert llm_judge.judge_configured() is False


def test_deepeval_judge_generates_on_the_large_tier(monkeypatch):
    pytest.importorskip("deepeval")
    calls = []
    monkeypatch.setattr(llm, "chat", lambda tier, msgs, **kw: calls.append((tier, msgs, kw)) or SimpleNamespace(text="verdict"))
    judge = llm_judge.deepeval_judge()
    assert judge.generate("rate this") == "verdict"
    assert calls == [("large", [{"role": "user", "content": "rate this"}], {"user_id": None, "feature": "eval.judge", "temperature": 0})]
    assert judge.get_model_name() == "azure:dep-large"


def test_deepeval_judge_async_path(monkeypatch):
    pytest.importorskip("deepeval")

    async def fake_achat(tier, msgs, **kw):
        return SimpleNamespace(text=f"{tier}:{msgs[0]['content']}")

    monkeypatch.setattr(llm, "achat", fake_achat)
    assert asyncio.run(llm_judge.deepeval_judge().a_generate("q")) == "large:q"


def test_deepeval_judge_takes_no_schema_argument():
    # On purpose: DeepEval then retries without `schema` and parses JSON out of the text reply.
    pytest.importorskip("deepeval")
    judge = llm_judge.deepeval_judge()
    with pytest.raises(TypeError):
        judge.generate("p", schema=object)


def test_langchain_judge_targets_the_large_deployment():
    pytest.importorskip("langchain_openai")
    judge = llm_judge.langchain_judge()
    assert judge.deployment_name == "dep-large"
    assert judge.temperature == 0.0
