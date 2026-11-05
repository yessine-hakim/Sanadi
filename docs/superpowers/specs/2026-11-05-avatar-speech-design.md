# Avatar speech (text-to-speech) design

Date: 2026-11-05. Status: draft for review. Sub-project of the psychology module.

## Goal

In voice mode the Sanadi avatar says its reply aloud, in the language of the reply, including Tunisian Derja with a Tunisian accent. The reply text still appears on screen. Typed chat is unchanged and silent.

## What was decided and why

- **Provider: Gemini TTS through the LiteLLM proxy**, as a new alias `sanadi-tts`. In a listening test with synthetic Derja replies, Gemini voices were judged clearly more Tunisian than Edge/Azure `ar-TN` voices (rejected: unofficial service, MSA-like accent). A self-hosted open Derja model (Silma, F5-TTS) was dropped: licence is CC BY-NC 4.0 (non-commercial), it needs a reference recording per call, and CPU-only production would be slow.
- **Model ID is not fixed.** `gemini-2.5-flash-preview-tts` and a newer Gemini 3.x TTS model were compared; the newer one sounded better. The final ID is one line in the live and example proxy config and does not change any code.
- **Style travels in a separate field.** Putting the accent instruction inside the spoken text made one voice (Kore) read the instruction aloud (13 s clip for a 4 s sentence). Sending it as the OpenAI-style `instructions` field gave a normal 4.7 s clip. `drop_params: true` in the proxy could silently drop that field, so Task 1 verifies it reaches Gemini.
- **Reuse the `voice` consent kind.** The reply text goes to the same provider that already hears the patient's audio, so no new processor. The consent label is reworded to mention spoken replies (see Open questions on the version bump).
- **Failure is silent text-only.** If speech fails or is rate-limited, the reply is already on screen; the patient is not blocked.

## Out of scope

Streaming audio, lip sync, per-sentence chunking, caching generated audio, speech for typed chat or doctors, changing the transcription model.

## Design

### FastAPI

- `core/config.py`: `llm_model_speech: str = "sanadi-tts"` (empty = speech off, like the other aliases); `psychology_tts_voice: str` and `psychology_tts_max_chars: int = 1200`.
- `core/llm.py`: `speak(text: str, *, voice: str, instructions: str | None, user_id: int | None, feature: str) -> bytes`. Same shape as `transcribe`: `_require_configured`, empty alias raises `AIUnavailable`, `_check_cap`, `_with_retry`, `_meter` with tier `"speech"` (tokens estimated as `len(text) // 4` when the response reports none). Returns WAV bytes.
- `psychology/voice_service.py`: `speech_style(language: str) -> str | None`. `darija` returns the Tunisian Derja instruction (warm, calm, not MSA, not Egyptian); `ar`, `fr`, `en`, `mixed` return a short neutral instruction or None. `speak_reply(text, language, user_id) -> bytes` calls `llm.speak`.
- `psychology/router.py`: `POST /psychology/voice/speak`, JSON `{text, language}`, returns `audio/wav`. Roles: patient only (therapy is patient-only). Calls `assert_consent(claims, None, ("voice",))` through `asyncio.to_thread`, then runs the blocking call behind `asyncio.to_thread`. 413 above `psychology_tts_max_chars`, 400 on empty text, 503 when unconfigured or the provider fails, 429 when the daily cap is reached.
- `backend/litellm_config.yaml.example`: add `sanadi-tts` (Gemini TTS model, `os.environ/GEMINI_API_KEY`). `test_litellm_config.py`: the alias set test includes `settings.llm_model_speech`, plus a routing assertion like the transcribe one.
- `test_consent_coverage.py`: raise `ROUTE_FLOOR` by one; the new route passes because it calls `assert_consent`.

### Frontend

- `lib/psychology-api.ts`: `speakPsychologyReply(text, language): Promise<Blob>`; regenerate types with `make api-schema` if the FastAPI schema is covered.
- `components/psychology/use-reply-speech.ts` (new): given a reply and detected language, fetches the audio and plays it with an `<audio>` element, exposes `speaking` and `stop()`. Starting a recording or leaving voice mode calls `stop()`. Any error is swallowed after a console warning and a non-blocking notice.
- `AvatarPhase` gains `'speaking'` (sanadi-avatar.tsx); `use-therapy-exchange.ts` sets it while audio plays and returns to `'idle'` afterwards. Message strings added to `messages/{en,fr,ar}.json` (`voicePhaseSpeaking`, consent label).
- Flow: reply text appears first, audio follows when ready (about 5-10 s generation seen in tests).

### Data flow

patient audio -> `/voice/transcribe` -> `/message` -> reply text on screen -> `/voice/speak` (text + detected language) -> WAV -> played, avatar phase `speaking`.

## Testing

- `core/llm.py`: unit tests in the style of `test_llm_gateway.py` (uses speech alias and voice, passes instructions, retries once on timeout, over-cap raises before calling, empty alias raises `AIUnavailable`, metering row written).
- Route: 200 returns WAV bytes; 403 `consent_required` without voice consent; 413, 400, 503 cases; a patient-only role check.
- `speech_style`: `darija` includes the Tunisian instruction; other languages do not mention Tunisian.
- Frontend (Vitest): hook plays on success, swallows a failure, `stop()` cancels, phase returns to idle.
- Manual live check on the dev stack with fake data only: one Derja reply heard end to end.

## Review focus (inputs the tests above do not cover by themselves)

- A reply longer than `psychology_tts_max_chars`: speak the first sentences or skip speech, never fail the reply.
- Free-tier 429 while the patient keeps talking: no error banner, text only.
- Patient starts recording while audio is playing: audio stops, microphone does not capture it.
- Reply that mixes Derja and French: instruction must not force a single language.

## Open questions

1. **Final model ID** for `sanadi-tts` (the better-sounding Gemini 3.x TTS model; copy the exact ID from Google's models page).
2. **Voices:** Kore and Puck were compared; pick one default, or let the patient choose in the session settings sheet.
3. **Consent version bump.** Rewording the `voice` label without bumping `CURRENT_VERSION` keeps current consent valid; bumping forces every patient to re-consent (and needs the Django and FastAPI copies changed together). Recommendation: reword only, since the processor is unchanged.
4. **Billing.** The Gemini key must be on a billing-enabled project before real patients use this. The free tier may use content to improve Google products, and its quota ran out after about 13 speech calls in testing.
