"""Sanadi voice: speech-to-text via the LLM gateway."""

from __future__ import annotations

from core import llm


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
