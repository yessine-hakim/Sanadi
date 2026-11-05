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

## In scope (added after review)

- **Fast start by sentence chunks.** The reply is split into sentences and spoken in order; the first chunk plays while later chunks are still being generated. This is the practical form of "streaming" (not provider-side audio streaming, which is unconfirmed for Gemini through LiteLLM).
- **Lip sync.** The 3D avatar already has ARKit morph targets (`jawOpen`, mouth shapes) in `sanadi-r3f-avatar.tsx`. While audio plays, an `AnalyserNode` on the playing audio drives the jaw and mouth openness. This is amplitude-based, so it works for every language, including Derja; true per-sound visemes are out.
- **Replay cache, in the browser only.** Generated audio for a message is kept in memory for the session so "Listen again" costs nothing. No server-side or on-disk audio cache: it would store audio of health-related text at rest.
- **Typed chat.** Assistant messages in typed chat get a "Listen" button. Typed chat never auto-plays; speech is always the patient's choice there. Voice mode auto-plays.
- **Voice follows the avatar.** Female avatars use a female voice, male avatars a male voice (defaults below). The default "Sanadi" avatar uses the female voice unless you say otherwise.

## Also in scope (found while checking this spec against the code)

- **Playback controls:** a visible Stop/Mute control while the avatar speaks, and a remembered mute choice in the session settings sheet (stored in the browser only). Patients in public places or with a screen reader need a way to turn voice output off.
- **Consent can be withdrawn mid-session:** `/voice/speak` checks consent on every call (it does), so withdrawing `voice` stops speech on the next chunk without extra code; a test pins this.
- **Safety replies are spoken like any other reply.** No special casing, but the crisis reply text must be covered by the same language instruction logic; a test sends a crisis-style reply through `speak_reply`.
- **No reply text in logs:** the route and `llm.speak` log lengths and outcomes, never the text.
- **Docs and rules:** update `backend/README.md` (new alias and `LLM_MODEL_SPEECH`), `backend/Psychology Architecture.md` (voice endpoints table), `backend/.env.example` (`# LLM_MODEL_SPEECH=sanadi-tts`) and the AGENTS.md alias list; add the new route to `frontend/lib/backend-routes.json` only if it needs a new prefix (it does not: `/psychology` already exists).

## Out of scope

Doctor-facing speech, provider-side audio streaming, per-sound visemes, server-side audio storage, changing the transcription model.

## Design

### FastAPI

- `core/config.py`: `llm_model_speech: str = "sanadi-tts"` (empty = speech off, like the other aliases); `psychology_tts_voice_female: str = "Kore"`, `psychology_tts_voice_male: str = "Puck"`, `psychology_tts_max_chars: int = 400` (per chunk).
- `core/llm.py`: `speak(text: str, *, voice: str, instructions: str | None, user_id: int | None, feature: str) -> bytes`. Same shape as `transcribe`: `_require_configured`, empty alias raises `AIUnavailable`, `_check_cap`, `_with_retry`, `_meter` with tier `"speech"` (tokens estimated as `len(text) // 4` when the response reports none). Returns WAV bytes.
- `psychology/voice_service.py`: `speech_style(language: str) -> str | None`. `darija` returns the Tunisian Derja instruction (warm, calm, not MSA, not Egyptian); `ar`, `fr`, `en`, `mixed` return a short neutral instruction or None. `speak_reply(text, language, user_id) -> bytes` calls `llm.speak`.
- `psychology/router.py`: `POST /psychology/voice/speak`, JSON `{text, language}`, returns `audio/wav`. Roles: patient only (therapy is patient-only). Calls `assert_consent(claims, None, ("voice",))` through `asyncio.to_thread`, then runs the blocking call behind `asyncio.to_thread`. 413 above `psychology_tts_max_chars`, 400 on empty text, 503 when unconfigured or the provider fails, 429 when the daily cap is reached.
- `backend/litellm_config.yaml.example`: add `sanadi-tts` (Gemini TTS model, `os.environ/GEMINI_API_KEY`). `test_litellm_config.py`: the alias set test includes `settings.llm_model_speech`, plus a routing assertion like the transcribe one.
- `test_consent_coverage.py`: raise `ROUTE_FLOOR` by one; the new route passes because it calls `assert_consent`.

### Frontend

- `lib/psychology-api.ts`: `speakPsychologyReply(text, language): Promise<Blob>`; regenerate types with `make api-schema` if the FastAPI schema is covered.
- `lib/sanadi-avatars.ts`: each choice gets `gender: 'female' | 'male'` (from the existing file-name groups; the default avatar is `'female'`). The request carries `voice_gender`, and FastAPI maps it to the configured voice, so voice names live only in settings.
- `components/psychology/use-reply-speech.ts` (new): splits the reply into sentence chunks (about 400 characters at most), requests them in order, and plays them back to back through an `AudioContext`, exposing `speaking`, `play(messageId, text, language)` and `stop()`. Audio blobs are kept in a per-session in-memory `Map` keyed by message id for replay. Starting a recording or leaving voice mode calls `stop()`. Any error is swallowed after a console warning and a non-blocking notice.
- `sanadi-r3f-avatar.tsx`: while `phase === 'speaking'`, read the playing audio's `AnalyserNode` level every frame and set `jawOpen` (and a small mouth-open morph) from it, then ease back to rest.
- Typed chat message component: a "Listen" button on assistant messages that calls `play`. Never auto-plays.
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

- A single sentence longer than `psychology_tts_max_chars` (no full stop): split at a comma or space; never drop text.
- Chunk 2 fails or is rate-limited after chunk 1 already played: stop quietly, keep the text.
- Replay of a message whose audio was evicted or never generated: regenerate, do not error.
- Free-tier 429 while the patient keeps talking: no error banner, text only.
- Patient starts recording while audio is playing: audio stops, microphone does not capture it.
- Reply that mixes Derja and French: instruction must not force a single language.

## Open questions

1. **Model ID:** resolved: `gemini/gemini-3.8-flash-tts` (owner's choice after the listening test). The example config and its routing test use this exact ID.
2. **Voices:** resolved: one female voice (Kore) and one male voice (Puck) chosen by avatar gender; the default avatar is treated as female.
3. **Consent version bump.** Resolved by the owner: reword the `voice` label only (en, fr, ar); `CURRENT_VERSION` stays as is.
4. **Billing.** The Gemini key must be on a billing-enabled project before real patients use this. The free tier may use content to improve Google products, and its quota ran out after about 13 speech calls in testing. Chunked playback sends several requests per reply, so the free tier will run out faster.
