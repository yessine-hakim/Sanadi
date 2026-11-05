"""Tests for the LLM gateway (core/llm.py): tiers, retry, errors, embeddings."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest.mock import MagicMock

import httpx
import openai
import pytest

from core import llm
from core.config import settings


def _completion(text="ok", pt=11, ct=7, finish_reason="stop"):
    return SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content=text), finish_reason=finish_reason)],
        usage=SimpleNamespace(prompt_tokens=pt, completion_tokens=ct),
    )


def _embedding(n, pt=5):
    # Returned out of order on purpose: the gateway must order vectors by `index`.
    return SimpleNamespace(
        data=[SimpleNamespace(index=i, embedding=[float(i)]) for i in reversed(range(n))],
        usage=SimpleNamespace(prompt_tokens=pt),
    )


def _timeout():
    return openai.APITimeoutError(request=httpx.Request("POST", "https://x.test"))


def _status_error(cls, code):
    resp = httpx.Response(code, request=httpx.Request("POST", "https://x.test"))
    return cls("boom", response=resp, body=None)


@pytest.fixture(autouse=True)
def configured(monkeypatch):
    monkeypatch.setattr(settings, "llm_base_url", "https://x.test")
    monkeypatch.setattr(settings, "llm_api_key", "k")
    monkeypatch.setattr(settings, "llm_model_small", "dep-small")
    monkeypatch.setattr(settings, "llm_model_large", "dep-large")
    monkeypatch.setattr(settings, "llm_model_embedding", "dep-embed")


@pytest.fixture(autouse=True)
def usage(monkeypatch):
    """Metering helpers are mocked so no test touches the database."""
    m = SimpleNamespace(today=MagicMock(return_value=0), record=MagicMock())
    monkeypatch.setattr(llm, "_tokens_today", m.today)
    monkeypatch.setattr(llm, "_record_usage", m.record)
    monkeypatch.setattr(settings, "ai_daily_token_cap_per_user", 100)
    return m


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


def test_proxy_unreachable_raises_ai_unavailable(client):
    client.chat.completions.create.side_effect = openai.APIConnectionError(
        request=httpx.Request("POST", "http://litellm:4000")
    )
    with pytest.raises(llm.AIUnavailable):
        _chat()
    assert client.chat.completions.create.call_count == 1


def test_unknown_alias_raises_ai_unavailable(client):
    client.chat.completions.create.side_effect = _status_error(openai.NotFoundError, 404)
    with pytest.raises(llm.AIUnavailable):
        _chat()


def test_client_is_a_plain_openai_client_on_the_proxy(monkeypatch):
    monkeypatch.setattr(llm, "_c", None)
    monkeypatch.setattr(settings, "llm_base_url", "http://litellm:4000/v1")
    monkeypatch.setattr(settings, "llm_api_key", "mk")
    try:
        assert type(llm._client()) is openai.OpenAI
        assert str(llm._client().base_url).rstrip("/") == "http://litellm:4000/v1"
    finally:
        llm._c = None


@pytest.mark.parametrize("field", ["llm_base_url", "llm_api_key",
                                   "llm_model_small", "llm_model_large"])
def test_unconfigured_raises_ai_unavailable_without_calling_client(monkeypatch, client, field):
    monkeypatch.setattr(settings, field, "")
    assert not llm.is_configured()
    with pytest.raises(llm.AIUnavailable):
        _chat()
    client.chat.completions.create.assert_not_called()


def test_achat_matches_chat(client):
    client.chat.completions.create.side_effect = [_timeout(), _completion("hola")]
    r = asyncio.run(llm.achat("large", MSGS, user_id=1, feature="t", temperature=0.2, max_tokens=9,
                              response_format={"type": "json_object"}))
    assert r == llm.ChatResult(text="hola", prompt_tokens=11, completion_tokens=7, deployment="dep-large")
    assert client.chat.completions.create.call_count == 2
    kw = client.chat.completions.create.call_args.kwargs
    assert kw["model"] == "dep-large" and kw["temperature"] == 0.2 and kw["max_tokens"] == 9
    assert kw["response_format"] == {"type": "json_object"}


def test_achat_two_failures_raise_ai_unavailable(client):
    client.chat.completions.create.side_effect = [_timeout(), _timeout()]
    with pytest.raises(llm.AIUnavailable):
        asyncio.run(llm.achat("small", MSGS, user_id=1, feature="t"))


def test_achat_works_across_event_loops(client, usage):
    """Each asyncio.run gets a fresh loop; every call must still work."""
    for text in ("one", "two"):
        client.chat.completions.create.return_value = _completion(text)
        assert asyncio.run(llm.achat("small", MSGS, user_id=1, feature="t")).text == text
    assert client.chat.completions.create.call_count == 2
    assert usage.record.call_count == 2


def test_embed_returns_vectors_in_order(monkeypatch, client):
    monkeypatch.setattr(settings, "embedding_dimensions", 1536)
    assert llm.embed(["a", "b", "c"], user_id=1, feature="t") == [[0.0], [1.0], [2.0]]
    kw = client.embeddings.create.call_args.kwargs
    assert kw["model"] == "dep-embed" and kw["dimensions"] == 1536


def test_embed_empty_list_makes_no_call(client):
    assert llm.embed([], user_id=1, feature="t") == []
    client.embeddings.create.assert_not_called()


def test_embed_batches_at_64_inputs(client):
    out = llm.embed([str(i) for i in range(130)], user_id=1, feature="t")
    assert len(out) == 130
    sizes = [len(c.kwargs["input"]) for c in client.embeddings.create.call_args_list]
    assert sizes == [64, 64, 2]


def test_embed_requires_embedding_deployment(monkeypatch, client):
    monkeypatch.setattr(settings, "llm_model_embedding", "")
    with pytest.raises(llm.AIUnavailable):
        llm.embed(["a"], user_id=1, feature="t")
    client.embeddings.create.assert_not_called()


def test_each_call_records_one_usage_row(monkeypatch, client, usage):
    _chat("large")
    usage.record.assert_called_once_with(
        user_id=1, feature="t", tier="large", deployment="dep-large", prompt_tokens=11, completion_tokens=7
    )
    usage.record.reset_mock()
    llm.embed(["a", "b"], user_id=1, feature="e")
    usage.record.assert_called_once_with(
        user_id=1, feature="e", tier="embedding", deployment="dep-embed", prompt_tokens=5, completion_tokens=0
    )
    usage.record.reset_mock()
    asyncio.run(llm.achat("small", MSGS, user_id=2, feature="a"))
    usage.record.assert_called_once_with(
        user_id=2, feature="a", tier="small", deployment="dep-small", prompt_tokens=11, completion_tokens=7
    )


def test_embed_records_one_row_per_batch(client, usage):
    llm.embed([str(i) for i in range(130)], user_id=1, feature="t")
    assert usage.record.call_count == 3


def test_over_cap_raises_quota_exceeded_before_calling_client(monkeypatch, client, usage):
    usage.today.return_value = 100
    with pytest.raises(llm.AIQuotaExceeded):
        _chat()
    with pytest.raises(llm.AIQuotaExceeded):
        llm.embed(["a"], user_id=1, feature="t")
    with pytest.raises(llm.AIQuotaExceeded):
        asyncio.run(llm.achat("small", MSGS, user_id=1, feature="t"))
    client.chat.completions.create.assert_not_called()
    client.embeddings.create.assert_not_called()
    usage.record.assert_not_called()


def test_enforce_cap_false_over_cap_calls_provider_and_meters(client, usage):
    usage.today.return_value = 100  # cap is 100 in the usage fixture
    _chat(enforce_cap=False)
    assert client.chat.completions.create.call_count == 1
    assert usage.record.call_count == 1


def test_timeout_s_makes_one_attempt_with_that_timeout(client):
    client.with_options.return_value = client
    client.chat.completions.create.side_effect = _timeout()
    with pytest.raises(llm.AIUnavailable):
        _chat(timeout_s=5.0)
    client.with_options.assert_called_once_with(timeout=5.0)
    assert client.chat.completions.create.call_count == 1


def test_reasoning_effort_sent_only_when_set(client):
    _chat()
    assert "reasoning_effort" not in client.chat.completions.create.call_args.kwargs
    _chat(reasoning_effort="low")
    assert client.chat.completions.create.call_args.kwargs["reasoning_effort"] == "low"


def test_achat_forwards_new_parameters(client, usage):
    usage.today.return_value = 100
    client.with_options.return_value = client
    asyncio.run(llm.achat("small", MSGS, user_id=1, feature="t", enforce_cap=False, timeout_s=3.0, reasoning_effort="low"))
    client.with_options.assert_called_once_with(timeout=3.0)
    assert client.chat.completions.create.call_args.kwargs["reasoning_effort"] == "low"


def test_under_cap_proceeds(client, usage):
    usage.today.return_value = 99
    assert _chat().text == "ok"
    usage.today.assert_called_once_with(1)


def test_system_calls_are_never_capped(client, usage):
    llm.chat("small", MSGS, user_id=None, feature="sys")
    usage.today.assert_not_called()
    assert usage.record.call_args.kwargs["user_id"] is None


def test_cap_zero_disables_cap(monkeypatch, client, usage):
    monkeypatch.setattr(settings, "ai_daily_token_cap_per_user", 0)
    usage.today.return_value = 10**9
    assert _chat().text == "ok"
    usage.today.assert_not_called()


def test_record_failure_does_not_fail_the_call(client, usage, caplog):
    usage.record.side_effect = RuntimeError("db down")
    assert _chat().text == "ok"
    assert "usage" in caplog.text.lower()


def test_tokens_today_failure_fails_open(client, usage, caplog):
    usage.today.side_effect = RuntimeError("db down")
    assert _chat().text == "ok"
    client.chat.completions.create.assert_called_once()
    assert "cap" in caplog.text.lower()


def test_tokens_today_and_record_usage_return_cleanly_when_pool_is_none(monkeypatch):
    monkeypatch.undo()  # drop the autouse mocks to exercise the real helpers
    monkeypatch.setattr(llm, "get_connection_pool", lambda: None)
    assert llm._tokens_today(1) == 0
    llm._record_usage(user_id=None, feature="f", tier="small", deployment="d", prompt_tokens=1, completion_tokens=2)


def test_usage_queries_wait_at_most_two_seconds_for_a_connection(monkeypatch):
    monkeypatch.undo()  # drop the autouse mocks to exercise the real helpers
    pool = MagicMock()
    pool.connection.return_value.__enter__.return_value.cursor.return_value.__enter__.return_value.fetchone.return_value = (3,)
    monkeypatch.setattr(llm, "get_connection_pool", lambda: pool)
    assert llm._tokens_today(1) == 3
    llm._record_usage(user_id=None, feature="f", tier="small", deployment="d", prompt_tokens=1, completion_tokens=2)
    assert [c.kwargs for c in pool.connection.call_args_list] == [{"timeout": 2}, {"timeout": 2}]


@pytest.mark.parametrize("exc", [openai.OpenAIError("no key"), ValueError("bad endpoint")])
def test_client_construction_error_raises_ai_unavailable(monkeypatch, exc):
    def boom(**_):
        raise exc

    monkeypatch.setattr(llm, "_c", None)
    monkeypatch.setattr(llm.openai, "OpenAI", boom)
    with pytest.raises(llm.AIUnavailable):
        _chat()
    with pytest.raises(llm.AIUnavailable):
        asyncio.run(llm.achat("small", MSGS, user_id=1, feature="t"))


def test_none_content_logs_finish_reason_and_returns_empty(client, caplog):
    client.chat.completions.create.return_value = _completion(None, finish_reason="content_filter")
    assert _chat().text == ""
    assert "content_filter" in caplog.text


def _transcription(text="salam", usage=None):
    return SimpleNamespace(text=text, usage=usage)


@pytest.fixture
def stt(monkeypatch, client):
    monkeypatch.setattr(settings, "llm_model_transcribe", "dep-stt")
    client.audio.transcriptions.create.return_value = _transcription()
    return client.audio.transcriptions.create


def test_transcribe_uses_the_transcribe_deployment_and_language(stt, usage):
    out = llm.transcribe(b"RIFF", filename="a.webm", language="ar", user_id=1, feature="stt")
    assert out == "salam"
    kw = stt.call_args.kwargs
    assert kw["model"] == "dep-stt" and kw["language"] == "ar" and kw["temperature"] == 0
    assert kw["file"] == ("a.webm", b"RIFF")
    usage.record.assert_called_once_with(
        user_id=1, feature="stt", tier="transcribe", deployment="dep-stt", prompt_tokens=0, completion_tokens=0
    )


def test_transcribe_without_a_language_omits_the_parameter(stt):
    llm.transcribe(b"x", filename="a.wav", language=None, user_id=1, feature="stt")
    assert "language" not in stt.call_args.kwargs


def test_transcribe_strips_whitespace(stt):
    stt.return_value = _transcription("  bonjour \n")
    assert llm.transcribe(b"x", filename="a.wav", language=None, user_id=1, feature="stt") == "bonjour"


def test_transcribe_records_tokens_when_the_model_reports_them(stt, usage):
    stt.return_value = _transcription(usage=SimpleNamespace(input_tokens=30, output_tokens=4))
    llm.transcribe(b"x", filename="a.wav", language=None, user_id=1, feature="stt")
    assert usage.record.call_args.kwargs["prompt_tokens"] == 30
    assert usage.record.call_args.kwargs["completion_tokens"] == 4


def test_transcribe_requires_a_transcribe_deployment(monkeypatch, client):
    monkeypatch.setattr(settings, "llm_model_transcribe", "")
    with pytest.raises(llm.AIUnavailable):
        llm.transcribe(b"x", filename="a.wav", language=None, user_id=1, feature="stt")
    client.audio.transcriptions.create.assert_not_called()


def test_transcribe_over_cap_raises_before_calling_azure(stt, usage):
    usage.today.return_value = 100
    with pytest.raises(llm.AIQuotaExceeded):
        llm.transcribe(b"x", filename="a.wav", language=None, user_id=1, feature="stt")
    stt.assert_not_called()


def test_transcribe_retries_once_on_a_timeout(stt):
    stt.side_effect = [_timeout(), _transcription("ok")]
    assert llm.transcribe(b"x", filename="a.wav", language=None, user_id=1, feature="stt") == "ok"
    assert stt.call_count == 2


@pytest.fixture
def tts(monkeypatch, client):
    monkeypatch.setattr(settings, "llm_model_speech", "dep-tts")
    client.audio.speech.create.return_value = SimpleNamespace(content=b"RIFF", usage=None)
    return client.audio.speech.create


def test_speak_uses_the_speech_deployment_voice_and_instructions(tts, usage):
    assert llm.speak("salam", voice="Kore", instructions="calm", user_id=1, feature="tts") == b"RIFF"
    assert tts.call_args.kwargs == {
        "model": "dep-tts", "voice": "Kore", "input": "salam", "response_format": "wav",
        "extra_body": {"instructions": "calm"},
    }
    usage.record.assert_called_once_with(
        user_id=1, feature="tts", tier="speech", deployment="dep-tts", prompt_tokens=1, completion_tokens=0
    )


def test_speak_without_instructions_sends_no_extra_body(tts):
    llm.speak("salam", voice="Kore", instructions=None, user_id=1, feature="tts")
    assert "extra_body" not in tts.call_args.kwargs


def test_speak_requires_a_speech_deployment(monkeypatch, client):
    monkeypatch.setattr(settings, "llm_model_speech", "")
    with pytest.raises(llm.AIUnavailable):
        llm.speak("x", voice="Kore", instructions=None, user_id=1, feature="tts")
    client.audio.speech.create.assert_not_called()


def test_speak_over_cap_raises_before_calling(tts, usage):
    usage.today.return_value = 100
    with pytest.raises(llm.AIQuotaExceeded):
        llm.speak("x", voice="Kore", instructions=None, user_id=1, feature="tts")
    tts.assert_not_called()


def test_speak_retries_once_on_a_timeout(tts):
    tts.side_effect = [_timeout(), SimpleNamespace(content=b"ok", usage=None)]
    assert llm.speak("x", voice="Kore", instructions=None, user_id=1, feature="tts") == b"ok"
    assert tts.call_count == 2


def test_speak_never_logs_the_text(tts, caplog):
    tts.side_effect = _status_error(openai.APIStatusError, 500)
    with pytest.raises(llm.AIUnavailable):
        llm.speak("secret reply", voice="Kore", instructions=None, user_id=1, feature="tts")
    assert "secret reply" not in caplog.text
