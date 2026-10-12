"""Tests for the Azure OpenAI gateway (core/llm.py): tiers, retry, errors, embeddings."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import httpx
import openai
import pytest

from core import llm
from core.config import settings


def _completion(text="ok", pt=11, ct=7):
    return SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content=text))],
        usage=SimpleNamespace(prompt_tokens=pt, completion_tokens=ct),
    )


def _embedding(n, pt=5):
    return SimpleNamespace(
        data=[SimpleNamespace(embedding=[float(i)]) for i in range(n)],
        usage=SimpleNamespace(prompt_tokens=pt),
    )


def _timeout():
    return openai.APITimeoutError(request=httpx.Request("POST", "https://x.test"))


def _status_error(cls, code):
    resp = httpx.Response(code, request=httpx.Request("POST", "https://x.test"))
    return cls("boom", response=resp, body=None)


@pytest.fixture(autouse=True)
def configured(monkeypatch):
    monkeypatch.setattr(settings, "azure_openai_endpoint", "https://x.test")
    monkeypatch.setattr(settings, "azure_openai_api_key", "k")
    monkeypatch.setattr(settings, "azure_openai_deployment_small", "dep-small")
    monkeypatch.setattr(settings, "azure_openai_deployment_large", "dep-large")
    monkeypatch.setattr(settings, "azure_openai_deployment_embedding", "dep-embed")


@pytest.fixture
def client(monkeypatch):
    c = MagicMock()
    c.chat.completions.create.return_value = _completion()
    c.embeddings.create.side_effect = lambda **kw: _embedding(len(kw["input"]))
    monkeypatch.setattr(llm, "_client", lambda: c)
    return c


MSGS = [{"role": "user", "content": "hi"}]


def _chat(tier="small", messages=MSGS, **kw):
    return llm.chat(tier, messages, user_id=1, feature="t", **kw)


def test_small_and_large_map_to_configured_deployments(client):
    _chat("small")
    assert client.chat.completions.create.call_args.kwargs["model"] == "dep-small"
    r = _chat("large")
    assert client.chat.completions.create.call_args.kwargs["model"] == "dep-large"
    assert r == llm.ChatResult(text="ok", prompt_tokens=11, completion_tokens=7, deployment="dep-large")


def test_images_become_image_url_parts_on_last_user_message(client):
    msgs = [{"role": "user", "content": "first"}, {"role": "user", "content": "look"}]
    _chat("large", msgs, images=["data:image/png;base64,AAA", "https://x.test/a.png"])
    sent = client.chat.completions.create.call_args.kwargs["messages"]
    assert sent[0] == {"role": "user", "content": "first"}
    assert sent[1]["content"] == [
        {"type": "text", "text": "look"},
        {"type": "image_url", "image_url": {"url": "data:image/png;base64,AAA"}},
        {"type": "image_url", "image_url": {"url": "https://x.test/a.png"}},
    ]
    assert msgs[1]["content"] == "look"  # caller's list is not mutated


def test_response_format_temperature_max_tokens_passed_through_only_when_given(client):
    _chat()
    kw = client.chat.completions.create.call_args.kwargs
    assert not {"response_format", "temperature", "max_tokens"} & kw.keys()
    _chat(response_format={"type": "json_object"}, temperature=0.0, max_tokens=50)
    kw = client.chat.completions.create.call_args.kwargs
    assert kw["response_format"] == {"type": "json_object"}
    assert kw["temperature"] == 0.0
    assert kw["max_tokens"] == 50


def test_arabic_text_is_passed_unescaped(client):
    text = "مرحبا 3aslema"
    client.chat.completions.create.return_value = _completion(text)
    r = _chat(messages=[{"role": "user", "content": text}])
    assert client.chat.completions.create.call_args.kwargs["messages"][0]["content"] == text
    assert r.text == text


@pytest.mark.parametrize(
    "err",
    [_timeout(), _status_error(openai.RateLimitError, 429)],
    ids=["timeout", "rate_limit"],
)
def test_retries_once_then_succeeds(client, err):
    client.chat.completions.create.side_effect = [err, _completion()]
    assert _chat().text == "ok"
    assert client.chat.completions.create.call_count == 2


def test_two_failures_raise_ai_unavailable(client):
    client.chat.completions.create.side_effect = [_timeout(), _timeout()]
    with pytest.raises(llm.AIUnavailable):
        _chat()
    assert client.chat.completions.create.call_count == 2


def test_non_retryable_error_raises_ai_unavailable_without_retry(client):
    client.chat.completions.create.side_effect = _status_error(openai.BadRequestError, 400)
    with pytest.raises(llm.AIUnavailable):
        _chat()
    assert client.chat.completions.create.call_count == 1


@pytest.mark.parametrize("field", ["azure_openai_endpoint", "azure_openai_api_key",
                                   "azure_openai_deployment_small", "azure_openai_deployment_large"])
def test_unconfigured_raises_ai_unavailable_without_calling_client(monkeypatch, client, field):
    monkeypatch.setattr(settings, field, "")
    assert not llm.is_configured()
    with pytest.raises(llm.AIUnavailable):
        _chat()
    client.chat.completions.create.assert_not_called()


def test_achat_matches_chat(monkeypatch, client):
    ac = MagicMock()
    ac.chat.completions.create = AsyncMock(side_effect=[_timeout(), _completion("hola")])
    monkeypatch.setattr(llm, "_aclient", lambda: ac)
    r = asyncio.run(llm.achat("large", MSGS, user_id=1, feature="t"))
    assert r == llm.ChatResult(text="hola", prompt_tokens=11, completion_tokens=7, deployment="dep-large")
    assert ac.chat.completions.create.await_count == 2
    assert ac.chat.completions.create.await_args.kwargs["model"] == "dep-large"


def test_embed_returns_vectors_in_order(client):
    assert llm.embed(["a", "b", "c"], user_id=1, feature="t") == [[0.0], [1.0], [2.0]]
    assert client.embeddings.create.call_args.kwargs["model"] == "dep-embed"


def test_embed_empty_list_makes_no_call(client):
    assert llm.embed([], user_id=1, feature="t") == []
    client.embeddings.create.assert_not_called()


def test_embed_batches_at_64_inputs(client):
    out = llm.embed([str(i) for i in range(130)], user_id=1, feature="t")
    assert len(out) == 130
    sizes = [len(c.kwargs["input"]) for c in client.embeddings.create.call_args_list]
    assert sizes == [64, 64, 2]


def test_embed_requires_embedding_deployment(monkeypatch, client):
    monkeypatch.setattr(settings, "azure_openai_deployment_embedding", "")
    with pytest.raises(llm.AIUnavailable):
        llm.embed(["a"], user_id=1, feature="t")
    client.embeddings.create.assert_not_called()
