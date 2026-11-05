"""Avatar speech: replies are spoken through the LLM gateway (sanadi-tts); errors map to the gateway's statuses."""

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from core import llm
from core.config import settings
from core.llm_http import register_ai_error_handlers
from core.security import get_current_claims
from psychology import voice_service
from psychology.router import router


@pytest.mark.parametrize("language", ["ar", "fr", "en"])
def test_speech_style_is_neutral_outside_darija(language):
    style = voice_service.speech_style(language)
    assert style and "Tunisian" not in style


def test_speech_style_darija_asks_for_a_tunisian_accent():
    assert "Tunisian" in voice_service.speech_style("darija")


@pytest.mark.parametrize("language", ["mixed", "xx"])
def test_speech_style_is_none_for_mixed_and_unknown(language):
    assert voice_service.speech_style(language) is None


@pytest.mark.parametrize("gender, voice", [("female", "Kore"), ("male", "Puck"), ("other", "Kore")])
def test_speak_reply_picks_the_voice_by_gender(monkeypatch, gender, voice):
    seen = {}
    monkeypatch.setattr(llm, "speak", lambda text, **kw: seen.update(kw) or b"RIFF")
    assert voice_service.speak_reply("hi", language="en", voice_gender=gender, user_id=1) == b"RIFF"
    assert seen["voice"] == voice and seen["feature"] == "psychology.voice_tts"


def test_speak_reply_handles_a_crisis_reply_in_derja(monkeypatch):
    seen = {}
    text = "إذا تحس روحك في خطر، اتصل بالطبيب توا"
    monkeypatch.setattr(llm, "speak", lambda t, **kw: seen.update(kw, text=t) or b"RIFF")
    voice_service.speak_reply(text, language="darija", voice_gender="female", user_id=1)
    assert seen["text"] == text and "Tunisian" in seen["instructions"]


@pytest.fixture
def api():
    app = FastAPI()
    register_ai_error_handlers(app)
    app.include_router(router)
    app.dependency_overrides[get_current_claims] = lambda: {"role": "patient", "user_id": 3}
    return TestClient(app)


def _post(api, text="hello"):
    return api.post("/psychology/voice/speak", json={"text": text})


def test_route_returns_wav(api, monkeypatch):
    seen = {}
    monkeypatch.setattr(llm, "speak", lambda text, **kw: seen.update(kw) or b"RIFF")
    r = _post(api)
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("audio/wav")
    assert r.content == b"RIFF"
    assert seen["user_id"] == 3


def test_route_rejects_empty_text(api):
    assert _post(api, "   ").status_code == 400


def test_route_rejects_long_text(api, monkeypatch):
    monkeypatch.setattr(settings, "psychology_speech_max_chars", 3)
    assert _post(api, "abcd").status_code == 413


def _raises(exc):
    def f(*a, **k):
        raise exc

    return f


def test_route_is_503_when_speech_is_unavailable(api, monkeypatch):
    monkeypatch.setattr(llm, "speak", _raises(llm.AIUnavailable("down")))
    assert _post(api).status_code == 503


def test_route_is_429_on_the_daily_cap(api, monkeypatch):
    monkeypatch.setattr(llm, "speak", _raises(llm.AIQuotaExceeded()))
    assert _post(api).status_code == 429


def test_route_refuses_doctors(api):
    api.app.dependency_overrides[get_current_claims] = lambda: {"role": "doctor", "user_id": 3}
    assert _post(api).status_code == 403
