"""Voice input: speech-to-text goes through the LLM gateway (Gemini 3.5 Transcribe behind the proxy); errors map to the gateway's statuses."""

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from core import llm
from core.config import settings
from core.llm_http import register_ai_error_handlers
from core.security import get_current_claims
from psychology import voice_service
from psychology.router import router


@pytest.mark.parametrize(
    "hint, expected",
    [(None, None), ("", None), ("darija", None), ("mixed", None), ("FR", "fr"), ("ar", "ar"), ("xx", None)],
)
def test_stt_language_hint(hint, expected):
    assert voice_service._stt_language(hint) == expected


def test_transcribe_audio_bytes_goes_through_the_gateway(monkeypatch):
    calls = []
    monkeypatch.setattr(llm, "transcribe", lambda audio, **kw: calls.append((audio, kw)) or "salam")
    text, lang = voice_service.transcribe_audio_bytes(b"x", filename="a.webm", language_hint="darija", user_id=7)
    assert (text, lang) == ("salam", "darija")
    assert calls == [(b"x", {"filename": "a.webm", "language": None, "user_id": 7, "feature": "psychology.voice_stt"})]


@pytest.mark.parametrize(
    "sent, forwarded",
    [
        ("dictation.mp4", "dictation.m4a"),
        ("clip.MP4", "clip.m4a"),
        ("recording.webm", "recording.webm"),
        ("mp4-notes.webm", "mp4-notes.webm"),
    ],
)
def test_mp4_uploads_are_sent_as_m4a(monkeypatch, sent, forwarded):
    seen = {}
    monkeypatch.setattr(llm, "transcribe", lambda audio, **kw: seen.update(kw) or "ok")
    voice_service.transcribe_audio_bytes(b"x", filename=sent)
    assert seen["filename"] == forwarded


@pytest.fixture
def api():
    app = FastAPI()
    register_ai_error_handlers(app)
    app.include_router(router)
    app.dependency_overrides[get_current_claims] = lambda: {"role": "patient", "user_id": 3}
    return TestClient(app)


def _post(api, data=b"abc"):
    return api.post(
        "/psychology/voice/transcribe",
        files={"audio": ("a.webm", data, "audio/webm")},
        data={"language_hint": "fr"},
    )


def test_route_returns_the_transcript_and_meters_the_caller(api, monkeypatch):
    seen = {}
    monkeypatch.setattr(llm, "transcribe", lambda audio, **kw: seen.update(kw) or "bonjour")
    r = _post(api)
    assert r.status_code == 200
    assert r.json() == {"text": "bonjour", "language_guess": "fr"}
    assert seen["user_id"] == 3


def test_route_is_503_when_the_gateway_is_not_configured(api, monkeypatch):
    monkeypatch.setattr(settings, "llm_base_url", "")
    assert _post(api).status_code == 503


def test_route_is_429_when_the_daily_cap_is_reached(api, monkeypatch):
    def over_cap(*a, **k):
        raise llm.AIQuotaExceeded()

    monkeypatch.setattr(llm, "transcribe", over_cap)
    assert _post(api).status_code == 429


def test_route_is_502_on_an_unexpected_failure(api, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("upstream exploded")

    monkeypatch.setattr(llm, "transcribe", boom)
    r = _post(api)
    assert r.status_code == 502
    assert "exploded" not in r.text


def test_route_is_422_when_no_speech_is_detected(api, monkeypatch):
    monkeypatch.setattr(llm, "transcribe", lambda *a, **k: "")
    assert _post(api).status_code == 422


def test_route_rejects_oversized_audio(api, monkeypatch):
    monkeypatch.setattr(settings, "psychology_voice_max_upload_bytes", 2)
    assert _post(api, data=b"abc").status_code == 413


def test_synthesize_route_is_gone(api):
    r = api.post("/psychology/voice/synthesize", json={"text": "hello", "language": "en"})
    assert r.status_code in (404, 405)


def test_transcribe_route_still_works(api, monkeypatch):
    monkeypatch.setattr(llm, "transcribe", lambda audio, **kw: "salam")
    assert _post(api).status_code == 200


def test_config_has_no_tts_settings():
    names = [n for n in dir(settings) if "eleven" in n.lower() or "tts" in n.lower()]
    assert names == []
