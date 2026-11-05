# Avatar speech (text-to-speech) design

Date: 2026-11-05. Status: ready for owner review. Sub-project of the psychology module.

## Goal

The Sanadi avatar can say its replies aloud in the language of the reply, including Tunisian Derja with a Tunisian accent. Voice mode speaks every reply automatically; typed chat speaks a reply only when the patient presses "Listen". The reply text always appears on screen first.

## What was decided and why

- **Provider: Gemini TTS through the LiteLLM proxy**, new alias `sanadi-tts` routed to `gemini/gemini-3.8-flash-tts` with `os.environ/GEMINI_API_KEY`. In a listening test with synthetic Derja replies the owner judged Gemini clearly more Tunisian than the Edge/Azure `ar-TN` voices (rejected: MSA-like accent; the Edge service is unofficial), and `gemini-3.8-flash-tts` better than `gemini-2.5-flash-preview-tts`. A self-hosted open Derja model (Silma, F5-TTS) was dropped: CC BY-NC 4.0 (non-commercial), needs a reference recording per call, slow on CPU-only production. Changing the model later is one line in the proxy config, no code.
- **Style travels in a separate field, never in the spoken text.** Putting the accent instruction inside the text made the Kore voice read it aloud (13 s clip for a 4 s sentence). Sending it as the OpenAI-style `instructions` field gave a normal 4.7 s clip. The proxy runs with `drop_params: true`, which could drop the field silently; the first implementation task proves it reaches Gemini (see Testing).
- **Reuse the `voice` consent kind.** The reply text goes to the same provider that already receives the patient's audio. The `voice` consent label is reworded (en, fr, ar) to mention spoken replies; `CURRENT_VERSION` is not bumped, so existing consent stays valid (owner's decision).
- **Failure is silent text-only.** The reply is already on screen; if speech fails, is rate-limited or consent is missing, the patient sees no error banner.
- **Voice follows the avatar.** Female avatars use `Kore`, male avatars `Puck`; the default "Sanadi" avatar counts as female.

## Scope

In scope:

- Server endpoint that turns one chunk of reply text into WAV audio.
- **Sentence-chunked playback** for a fast start: the first sentence plays while the next ones are generated. (Provider-side audio streaming is unconfirmed for Gemini through LiteLLM, so it is not used.)
- **Lip sync** from loudness: while audio plays, its level drives the avatar's existing `jawOpen` and mouth morphs. Works for every language; not per-sound visemes.
- **Browser-only replay cache:** audio per message kept in memory for the session, so "Listen again" costs no request. Nothing stored on the server or on disk.
- **Typed chat "Listen" button** on assistant messages; never auto-plays.
- **Playback controls:** a Stop control while speaking, and a "Speak replies" on/off choice in the session settings sheet, remembered in the browser only.
- Docs: `backend/README.md` (alias and `LLM_MODEL_SPEECH`), `backend/Psychology Architecture.md` (voice endpoints table), `backend/.env.example` (`# LLM_MODEL_SPEECH=sanadi-tts`), AGENTS.md alias list.

Out of scope: doctor-facing speech, provider-side streaming, per-sound visemes, server-side audio storage, changing the transcription model, moving the key to billing (owner action, see Rollout).

## Design

### FastAPI

- `core/config.py`: `llm_model_speech: str = "sanadi-tts"` (empty = speech off, like the other aliases), `psychology_speech_voice_female: str = "Kore"`, `psychology_speech_voice_male: str = "Puck"`, `psychology_speech_max_chars: int = 400`. Names must not contain `psychology_tts`: `tests/test_no_direct_model_calls.py` bans that string (it guards the removed ElevenLabs feature).
- `core/llm.py`: `speak(text: str, *, voice: str, instructions: str | None, user_id: int | None, feature: str) -> bytes`. Same shape as `transcribe`: `_require_configured()`, empty `llm_model_speech` raises `AIUnavailable`, `_check_cap(user_id)`, `_with_retry(_client().audio.speech.create, model=..., voice=..., input=text, response_format="wav", extra_body={"instructions": ...})` (omit `extra_body` when instructions is None), then `_meter(tier="speech", prompt_tokens=<reported or len(text) // 4>, completion_tokens=<reported or 0>)`. Returns the response bytes. Logs never include `text`.
- `psychology/voice_service.py`:
  - `speech_style(language: str) -> str | None`: `darija` returns a Tunisian Derja instruction (warm, calm, Tunisian accent, not Modern Standard Arabic, not Egyptian, keep any French words as French); `ar`, `fr`, `en` return a short warm-and-calm instruction with no accent; `mixed` and unknown return None.
  - `speak_reply(text: str, *, language: str, voice_gender: str, user_id: int | None) -> bytes`: picks the voice from settings by `voice_gender` (`female` or `male`, anything else is `female`), calls `llm.speak` with `speech_style(language)` and `feature="psychology.voice_tts"`.
- `psychology/schemas.py`: `VoiceSpeakRequest { text: str, language: Literal["en","fr","ar","darija","mixed"] = "en", voice_gender: Literal["female","male"] = "female" }`.
- `psychology/router.py`: `POST /psychology/voice/speak`, body `VoiceSpeakRequest`, response `audio/wav` bytes. `require_roles("patient")`. `await asyncio.to_thread(assert_consent, claims, None, ("voice",))` first, then the blocking `speak_reply` behind `asyncio.to_thread`. Errors: 400 empty or whitespace text, 413 over `psychology_speech_max_chars`, 429 daily cap (`AIQuotaExceeded`), 503 unconfigured or provider failure (`AIUnavailable`), matching how `/voice/transcribe` lets those two propagate.
- `backend/litellm_config.yaml.example`: add the `sanadi-tts` entry. `tests/test_litellm_config.py`: the alias-set test includes `settings.llm_model_speech`; a routing test asserts `{"model": "gemini/gemini-3.8-flash-tts", "api_key": "os.environ/GEMINI_API_KEY"}`.
- `tests/test_consent_coverage.py`: `ROUTE_FLOOR` 22 -> 23.
- `make api-schema` regenerates `frontend/lib/api/schema/fastapi.json` and its types for the new route; CI fails if that is skipped.

### Frontend

- `lib/sanadi-avatars.ts`: `SanadiAvatarChoice` gains `gender: 'female' | 'male'` (`female-*` files female, `male-*` male, default avatar female) and a helper `avatarVoiceGender(path: string): 'female' | 'male'`.
- `lib/psychology-api.ts`: `speakPsychologyReply(text: string, language: string, voiceGender: 'female' | 'male'): Promise<Blob>`, same fetch helper as `transcribePsychologyVoice`.
- `lib/speech-chunks.ts` (new, pure): `splitForSpeech(text: string, maxChars = 400): string[]`. Splits after `.`, `!`, `?`, `؟`, `…` and newlines; a piece still over `maxChars` splits at `،`, `,` or `;`, then at the last space before the limit. Never drops or reorders text; joining the pieces with spaces gives back the original words.
- `components/psychology/use-reply-speech.ts` (new): one `AudioContext` per session, created or resumed inside the patient's own tap (the "Speak" button, or "Listen"), because browsers block audio started later without a gesture. `play(messageId, text, language)` requests chunk 1, starts it, requests chunk 2 while 1 plays, and so on; plays chunks back to back. Exposes `speaking`, `stop()`, and the `AnalyserNode` for lip sync. Per-session `Map<messageId, Blob[]>` replay cache; a missing entry is regenerated. A failed chunk stops playback quietly (console warning only). The "Speak replies" off setting, or missing `voice` consent, makes `play` a no-op.
- `components/psychology/sanadi-avatar.tsx`: `AvatarPhase` gains `'speaking'`. The hook sets it when the first chunk starts and `'idle'` when playback ends or stops. `messages/{en,fr,ar}.json`: `voicePhaseSpeaking`, `listen`, `stopSpeaking`, `speakReplies` labels, and the reworded `voiceLabel` consent text.
- `components/psychology/sanadi-r3f-avatar.tsx`: while `phase === 'speaking'`, read the analyser level each frame and set `jawOpen` (and a small mouth-open morph) from it, easing back to rest; only on facial meshes (`isLikelyFacialMorphMesh`).
- `use-therapy-exchange.ts`: in voice mode, after the reply is appended, call `play` with the new message id, `result.reply` and `result.language_detected`. Each assistant message stores its `language_detected`, so typed-chat "Listen" uses the right language.
- `use-voice-turn.ts`: starting a recording calls `stop()` first, so the microphone never records the avatar.
- Typed chat message list: a "Listen" button on assistant messages, shown only when `voice` consent is granted.

### Data flow

patient audio -> `/voice/transcribe` -> `/message` (reply + `language_detected`) -> reply text on screen -> `splitForSpeech` -> `/voice/speak` per chunk (text, language, voice gender from the avatar) -> WAV -> played in order, avatar `speaking`, jaw driven by loudness.

## Testing

FastAPI (pytest):

- `llm.speak`: sends the speech alias, voice and input; passes `instructions` in `extra_body` and omits it when None; retries once on timeout; over the daily cap raises before calling; empty alias raises `AIUnavailable`; meters tier `speech`; no log line contains the text.
- `speech_style`: `darija` mentions Tunisian; `ar`/`fr`/`en` do not; `mixed` is None. `speak_reply` picks `Kore` for female, `Puck` for male and for an unknown gender, and passes the crisis-style reply "إذا تحس روحك في خطر، اتصل بالطبيب توا" with the Derja instruction.
- Route: 200 returns the WAV bytes with `audio/wav`; 403 `consent_required` without `voice` consent (marked `real_consent`, like the transcribe test); 400 empty; 413 over the limit; 503 when `llm.speak` raises `AIUnavailable`; 429 on `AIQuotaExceeded`; a doctor token is refused.
- Config: the litellm example and routing tests above.

Frontend (Vitest):

- `splitForSpeech`: Arabic `؟` and `،`, a 900-character sentence with no full stop, mixed Derja and French, empty text; joined output keeps every word in order.
- `use-reply-speech`: plays chunks in order; requests chunk 2 before chunk 1 ends; a chunk failure stops quietly; `stop()` stops and sets `idle`; replay hits the cache without a request; "Speak replies" off makes `play` a no-op.
- `avatarVoiceGender`: female, male and default avatar paths.

Live check (first task, dev stack, fake data only): one `/voice/speak` call with and without `instructions`; the two clips differ audibly in accent. If they do not, the field is being dropped and the plan stops for a decision. Then one Derja reply heard end to end in the browser.

## Review focus

- A reply arrives while a previous one is still playing: stop the old one, play the new one.
- The patient leaves voice mode or the page mid-sentence: audio stops, the `AudioContext` is closed.
- Rate limit on chunk 2 after chunk 1 played: playback stops quietly, the text stays.
- Safari/iOS: the `AudioContext` must be resumed within the tap or nothing plays.
- Consent withdrawn mid-session: the next chunk gets 403 and playback stops quietly.

## Rollout

The free Gemini tier is for the owner's own testing with made-up data only. Before real patients use this, the Gemini key must come from a billing-enabled Google Cloud project: the free tier may use submitted content to improve Google's products, and its speech quota ran out after about 13 calls in testing. Chunked playback sends several requests per reply, so it will run out faster.
