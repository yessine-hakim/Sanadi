"""Sanadi voice: speech-to-text via the LLM gateway."""

from __future__ import annotations

from core import llm
from core.config import settings


def _stt_language(hint: str | None) -> str | None:
    if not hint or not hint.strip():
        return None
    raw = hint.strip().lower()
    # darija and mixed send no hint: the proxy would turn "ar" into "ar-SA", so Gemini auto-detects Darija and code-switching.
    if raw in {"darija", "mixed"}:
        return None
    if raw in {"en", "fr", "ar"}:
        return raw
    return None


def transcribe_audio_bytes(
    data: bytes,
    *,
    filename: str,
    language_hint: str | None = None,
    user_id: int | None = None,
) -> tuple[str, str | None]:
    """
    Return (transcript, language_echo). The language hint is passed to the gateway when it helps (en, fr, ar); darija and mixed are auto-detected.

    Raises:
        AIUnavailable: The LLM gateway or its transcription alias is not configured, or the call failed.
        AIQuotaExceeded: The caller's daily AI cap is reached.
    """
    lang = _stt_language(language_hint)
    # Gemini accepts audio/m4a but not audio/mp4, and the proxy picks the MIME type from the extension.
    if filename.lower().endswith(".mp4"):
        filename = filename[:-4] + ".m4a"
    text = llm.transcribe(data, filename=filename, language=lang, user_id=user_id, feature="psychology.voice_stt")
    guessed = lang or (language_hint.strip().lower() if language_hint and language_hint.strip() else None)
    return text, guessed


_STYLES = {
    "darija": (
        "Speak in a warm, calm Tunisian Derja accent, like a Tunisian friend. "
        "Not Modern Standard Arabic, not Egyptian. Keep French words French."
    ),
    **dict.fromkeys(("ar", "fr", "en"), "Speak warmly and calmly, at a gentle pace."),
}


def speech_style(language: str) -> str | None:
    """Accent/pace instruction for the speech model; None for mixed or unknown languages."""
    return _STYLES.get(language)


def speak_reply(text: str, *, language: str, voice_gender: str, user_id: int | None) -> bytes:
    """
    Return WAV audio of `text` in the avatar's voice.

    Raises:
        AIUnavailable: The LLM gateway or its speech alias is not configured, or the call failed.
        AIQuotaExceeded: The caller's daily AI cap is reached.
    """
    voice = settings.psychology_speech_voice_male if voice_gender == "male" else settings.psychology_speech_voice_female
    return llm.speak(text, voice=voice, instructions=speech_style(language), user_id=user_id, feature="psychology.voice_tts")
