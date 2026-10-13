"""Sanadi voice: speech-to-text via the LLM gateway."""

from __future__ import annotations

from core import llm


def _whisper_language(hint: str | None) -> str | None:
    if not hint or not hint.strip():
        return None
    raw = hint.strip().lower()
    if raw == "darija":
        return "ar"
    if raw == "mixed":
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
    Return (transcript, language_echo). Whisper language is hinted when possible (darija→ar).

    Raises:
        AIUnavailable: The LLM gateway or its transcription alias is not configured, or the call failed.
        AIQuotaExceeded: The caller's daily AI cap is reached.
    """
    lang = _whisper_language(language_hint)
    text = llm.transcribe(data, filename=filename, language=lang, user_id=user_id, feature="psychology.voice_stt")
    guessed = lang or (language_hint.strip().lower() if language_hint and language_hint.strip() else None)
    return text, guessed
