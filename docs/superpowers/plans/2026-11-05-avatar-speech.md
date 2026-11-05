# Avatar Speech Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The Sanadi avatar speaks its replies (auto in voice mode, on "Listen" in typed chat) through Gemini TTS behind the LiteLLM proxy, with a Tunisian accent for Derja, sentence-chunked playback and loudness-driven lip sync.

**Architecture:** FastAPI gets `llm.speak` (same gateway pattern as `llm.transcribe`) and a patient-only `POST /psychology/voice/speak` that returns WAV for one text chunk. The frontend splits replies into chunks, plays them in order through one `AudioContext`, caches blobs per message in memory, and feeds an `AnalyserNode` to the avatar's jaw morph. Playback logic lives in a framework-free class so it is testable under Vitest's `node` environment (no jsdom or testing-library in this repo; do not add them).

**Tech Stack:** FastAPI, OpenAI SDK against LiteLLM, pytest; Next.js 16, React, react-three-fiber, next-intl, Vitest (`environment: 'node'`).

**Spec:** `docs/superpowers/specs/2026-11-05-avatar-speech-design.md`

## Global Constraints

- Alias `sanadi-tts` routes to `gemini/gemini-3.8-flash-tts` with `os.environ/GEMINI_API_KEY`.
- No setting name may contain `tts`: `tests/test_voice_stt.py::test_config_has_no_tts_settings` and the hygiene scan (`psychology_tts`, `synthesizePsychologyVoice`) in `tests/test_no_direct_model_calls.py` fail otherwise. Settings: `llm_model_speech = "sanadi-tts"`, `psychology_speech_voice_female = "Kore"`, `psychology_speech_voice_male = "Puck"`, `psychology_speech_max_chars = 400`.
- The accent instruction goes only in `extra_body={"instructions": ...}`, never in `input`.
- Speech failure never shows an error banner; the reply text is already on screen.
- No server-side or on-disk audio storage. Reply text never appears in logs.
- `voice` consent covers speech; `CURRENT_VERSION` is not bumped. Only the `voiceLabel` copy changes (en, fr, ar).
- Every LLM call goes through `core/llm.py`; blocking calls behind `asyncio.to_thread` (`tests/test_event_loop.py` checks).
- Do not read `backend/.env`, `backend/litellm.env` or `backend/litellm_config.yaml`. Tests against the dev database are forbidden.
- Commits carry no AI attribution (no `Co-Authored-By` trailer for an AI).
- Work on branch `feat/avatar-speech` (cut from `feat/avatar-speech-design`, which holds the spec).

## Review Focus

- A new reply arrives while the previous one is still playing: the old playback stops before the new one starts (Task 5 test `play() while playing stops the previous message`).
- Chunk 2 is rate-limited after chunk 1 played: playback stops quietly, `speaking` returns false (Task 5 test `a failing chunk stops quietly`).
- A sentence of 900 characters with no full stop: split without losing or reordering words (Task 4 test).
- Safari/iOS: audio started outside the tap is blocked; `unlock()` must run synchronously in the tap handlers (Task 6 manual check, Task 5 test that `play` before `unlock` does not throw).
- Consent withdrawn mid-session: chunk request gets 403, playback stops quietly (covered by the failing-chunk test plus Task 2's 403 test).

---

### Task 1: Live check that `instructions` reaches Gemini (gate)

**Files:** none in the repo; scratch script only.

**Interfaces:** Produces a go/no-go ruling for the rest of the plan.

- [ ] **Step 1: Confirm the alias is loaded.** Run `docker logs sanadi-litellm 2>&1 | grep sanadi-tts`. Expected: a `sanadi-tts` line. If the proxy is down, `make db-up`.
- [ ] **Step 2: Render two clips** of `"عسلامة، نسمعك. قولي كيفاش تحس روحك اليوم؟"` with voice `Kore` via `llm._client().audio.speech.create(model="sanadi-tts", voice="Kore", input=..., response_format="wav")`, once with `extra_body={"instructions": "Speak in a warm, calm Tunisian Derja accent, not Modern Standard Arabic, not Egyptian."}` and once without. Save both to the session scratchpad, not the repo. Expected: two WAVs, each under 8 s (a longer clip means the instruction was spoken).
- [ ] **Step 3: Owner listens.** Expected: the clip with instructions sounds clearly more Tunisian. If the two sound the same, stop the plan and ask the owner: the proxy is dropping the field.

### Task 2: Backend speech path (`llm.speak`, service, route, config)

**Files:**
- Modify: `backend/fastapi_ai/core/config.py` (next to `llm_model_transcribe`, line 36; voice settings next to `psychology_voice_max_upload_bytes`, line 118)
- Modify: `backend/fastapi_ai/core/llm.py` (after `transcribe`, line 264)
- Modify: `backend/fastapi_ai/psychology/voice_service.py`, `psychology/schemas.py`, `psychology/router.py` (after `voice_transcribe`, line 284)
- Modify: `backend/litellm_config.yaml.example`, `backend/.env.example` (`# LLM_MODEL_SPEECH=sanadi-tts` after line 54)
- Modify: `backend/fastapi_ai/tests/test_litellm_config.py`, `tests/test_consent_coverage.py` (`ROUTE_FLOOR` 22 -> 23)
- Create: `backend/fastapi_ai/tests/test_voice_speech.py`
- Modify: `backend/fastapi_ai/tests/test_llm_gateway.py` (speech tests next to the transcribe tests, line 332)

**Interfaces:**
- Produces: `llm.speak(text: str, *, voice: str, instructions: str | None, user_id: int | None, feature: str) -> bytes`; `voice_service.speech_style(language: str) -> str | None`; `voice_service.speak_reply(text: str, *, language: str, voice_gender: str, user_id: int | None) -> bytes`; `POST /psychology/voice/speak` with JSON `{"text": str, "language": "en"|"fr"|"ar"|"darija"|"mixed" = "en", "voice_gender": "female"|"male" = "female"}` returning `audio/wav` bytes.

- [ ] **Step 1: Write the failing gateway tests** in `test_llm_gateway.py`, with a `tts` fixture like `stt` (sets `settings.llm_model_speech = "dep-tts"`, `client.audio.speech.create.return_value = SimpleNamespace(content=b"RIFF", usage=None)`):
  - `test_speak_uses_the_speech_deployment_voice_and_instructions`: `llm.speak("salam", voice="Kore", instructions="calm", user_id=1, feature="tts")` returns `b"RIFF"`; the call kwargs are `model="dep-tts", voice="Kore", input="salam", response_format="wav", extra_body={"instructions": "calm"}`; `usage.record` called with `tier="speech", deployment="dep-tts", prompt_tokens=1, completion_tokens=0` (`len("salam") // 4`).
  - `test_speak_without_instructions_sends_no_extra_body`: `"extra_body" not in` the call kwargs.
  - `test_speak_requires_a_speech_deployment`: empty `llm_model_speech` raises `llm.AIUnavailable`, create not called.
  - `test_speak_over_cap_raises_before_calling`: `usage.today.return_value = 100` raises `llm.AIQuotaExceeded`, create not called.
  - `test_speak_retries_once_on_a_timeout`: `side_effect = [_timeout(), SimpleNamespace(content=b"ok", usage=None)]` returns `b"ok"`.
  - `test_speak_never_logs_the_text(caplog)`: on an `openai` status error, `"secret reply"` is not in `caplog.text`.
- [ ] **Step 2: Write the failing service and route tests** in `test_voice_speech.py`, reusing the `api` fixture shape from `test_voice_stt.py` (`register_ai_error_handlers`, claims `{"role": "patient", "user_id": 3}`):
  - `test_speech_style_by_language`: parametrized; `darija` result contains `"Tunisian"`; `ar`, `fr`, `en` results do not contain `"Tunisian"` and are not None; `mixed` and `"xx"` give None.
  - `test_speak_reply_picks_the_voice_by_gender`: parametrized `("female", "Kore"), ("male", "Puck"), ("other", "Kore")`; monkeypatched `llm.speak` sees `voice` and `feature="psychology.voice_tts"`.
  - `test_speak_reply_handles_a_crisis_reply_in_derja`: text `"إذا تحس روحك في خطر، اتصل بالطبيب توا"`, language `darija`: `llm.speak` receives that exact text and an instruction containing `"Tunisian"`.
  - `test_route_returns_wav`: 200, `content-type` starts with `audio/wav`, body `b"RIFF"`, `llm.speak` saw `user_id=3`.
  - `test_route_rejects_empty_text` (`"   "` -> 400), `test_route_rejects_long_text` (`settings.psychology_speech_max_chars = 3`, text `"abcd"` -> 413), `test_route_is_503_when_speech_is_unavailable` (`llm.speak` raises `AIUnavailable` -> 503), `test_route_is_429_on_the_daily_cap`, `test_route_refuses_doctors` (claims role `doctor` -> 403).
  - `test_route_without_voice_consent_is_403`: in `test_consent_coverage.py`, a copy of `test_voice_transcribe_without_voice_consent_is_403` for `POST /psychology/voice/speak` with `json={"text": "hi"}`, marked `real_consent`; asserts 403 and `consent_required`.
  - Config: `test_example_defines_every_alias_the_code_uses` gains `settings.llm_model_speech`; new `test_speech_alias_routes_to_gemini_tts` asserts `{"model": "gemini/gemini-3.8-flash-tts", "api_key": "os.environ/GEMINI_API_KEY"}`.
- [ ] **Step 3: Run to verify failure.** `cd backend/fastapi_ai && ../.venv/Scripts/python.exe -m pytest -q tests/test_llm_gateway.py tests/test_voice_speech.py tests/test_litellm_config.py tests/test_consent_coverage.py`. Expected: the new tests fail (missing `speak`, `speech_style`, route 404, missing alias).
- [ ] **Step 4: Implement.** Settings as in Global Constraints. `llm.speak` mirrors `transcribe` (`_require_configured`, alias check, `_check_cap`, `_with_retry`, `_meter`, return `resp.content`; tokens from `usage.input_tokens`/`output_tokens` when present, else `len(text) // 4` and 0). `speech_style` copy: darija `"Speak in a warm, calm Tunisian Derja accent, like a Tunisian friend. Not Modern Standard Arabic, not Egyptian. Keep French words French."`; ar/fr/en `"Speak warmly and calmly, at a gentle pace."`. Route: `VoiceSpeakRequest` in `schemas.py`; `require_roles("patient")`; consent check, then the length checks (strip first), then `speak_reply` in `asyncio.to_thread`; return `Response(content=..., media_type="audio/wav")`; let `AIQuotaExceeded`/`AIUnavailable` propagate. Add the `sanadi-tts` entry to `litellm_config.yaml.example` and its header comment line (`# sanadi-tts is Gemini 3.8 Flash TTS (Google AI Studio).`).
- [ ] **Step 5: Run the full FastAPI suite.** `cd backend/fastapi_ai && ../.venv/Scripts/python.exe -m pytest -q`. Expected: all pass, including `test_config_has_no_tts_settings`, the hygiene scan and `test_event_loop.py`. Then `cd backend && .venv/Scripts/python.exe -m ruff check .` Expected: clean.
- [ ] **Step 6: Commit.** `git commit -m "feat(psychology): speak replies through the sanadi-tts gateway alias"`

### Task 3: API schema and client function

**Files:**
- Regenerate: `frontend/lib/api/schema/fastapi.json` and the generated types (`make api-schema`)
- Modify: `frontend/lib/psychology-api.ts` (after `transcribePsychologyVoice`, line 224)
- Test: `frontend/lib/psychology-api.test.ts` (create; follow `lib/wellness-api.test.ts` for mocking `fetch`)

**Interfaces:**
- Consumes: the route from Task 2.
- Produces: `speakPsychologyReply(text: string, language: string, voiceGender: 'female' | 'male'): Promise<Blob>`.

- [ ] **Step 1: Failing test** `speakPsychologyReply posts JSON and returns the audio blob`: `fetch` is called with a URL ending `/psychology/voice/speak`, `method: 'POST'`, `credentials: 'include'`, body `{"text":"salam","language":"darija","voice_gender":"male"}`; resolves to a `Blob`. Second test: a 403 response rejects.
- [ ] **Step 2: Run** `cd frontend && pnpm test -- lib/psychology-api.test.ts`. Expected: FAIL (not exported).
- [ ] **Step 3: Implement** with `fetchWithFallback`; on `!response.ok` throw through the same error path `parseJson` uses; on success `response.blob()`.
- [ ] **Step 4: Regenerate** `make api-schema`. Expected: `fastapi.json` gains `/psychology/voice/speak`; `git diff --stat` shows only schema/type files.
- [ ] **Step 5: Run** `pnpm test && pnpm exec tsc --noEmit`. Expected: pass.
- [ ] **Step 6: Commit.** `git commit -m "feat(frontend): client and schema for spoken replies"`

### Task 4: Speech chunking and avatar voice gender

**Files:**
- Create: `frontend/lib/speech-chunks.ts`, `frontend/lib/speech-chunks.test.ts`
- Modify: `frontend/lib/sanadi-avatars.ts`
- Create: `frontend/lib/sanadi-avatars.test.ts`

**Interfaces:**
- Produces: `splitForSpeech(text: string, maxChars = 400): string[]`; `avatarVoiceGender(path: string): 'female' | 'male'`.

- [ ] **Step 1: Failing tests.**
  - `splits after sentence ends including Arabic`: `"عسلامة. كيفك؟ لاباس!"` -> `["عسلامة.", "كيفك؟", "لاباس!"]`.
  - `keeps every word in order` (helper `words(s) = s.split(/\s+/).filter(Boolean)`): for each case (Arabic text with `،`, a 900-char run of `"كلمة "` with no full stop, `"Je suis fatigué، برشا. ok"`), `words(chunks.join(' '))` equals `words(input)` and every chunk length is `<= 400`.
  - `empty text gives no chunks`: `""` and `"  "` -> `[]`.
  - `avatarVoiceGender`: `'/3D%20Avatars/male-omar.glb'` -> `'male'`, `'/3D%20Avatars/female-lina.glb'` -> `'female'`, `SANADI_DEFAULT_AVATAR_PATH` -> `'female'`, `'nonsense'` -> `'female'`.
- [ ] **Step 2: Run** `pnpm test -- lib/speech-chunks.test.ts lib/sanadi-avatars.test.ts`. Expected: FAIL.
- [ ] **Step 3: Implement.** `splitForSpeech`: split after `.`, `!`, `?`, `؟`, `…` or newline; a piece over `maxChars` splits at the last `،`, `,` or `;` before the limit, else the last space, else hard at `maxChars`; trim and drop empties. Add `gender` to `SanadiAvatarChoice` via `glb()` (`male-` prefix is male, else female); `avatarVoiceGender` resolves through `coerceSanadiAvatarPath` then looks up the choice.
- [ ] **Step 4: Run** the same command. Expected: PASS.
- [ ] **Step 5: Commit.** `git commit -m "feat(frontend): speech chunking and avatar voice gender"`

### Task 5: Reply speech player and React hook

**Files:**
- Create: `frontend/lib/reply-speech-player.ts`, `frontend/lib/reply-speech-player.test.ts`
- Create: `frontend/components/psychology/use-reply-speech.ts`

**Interfaces:**
- Consumes: `splitForSpeech` (Task 4), `speakPsychologyReply` (Task 3).
- Produces:
  - `class ReplySpeechPlayer` constructed with `{ fetchChunk: (text: string) => Promise<Blob>, playBlob: (blob: Blob, signal: AbortSignal) => Promise<void>, onSpeakingChange: (speaking: boolean) => void }`, methods `play(messageId: string, text: string, fetchChunk?: (text: string) => Promise<Blob>): Promise<void>`, `stop(): void`, getter `speaking: boolean`. Holds `Map<string, Blob[]>` replay cache.
  - `useReplySpeech({ enabled: boolean, voiceGender: 'female' | 'male' }): { speaking: boolean, play(messageId: string, text: string, language: string): void, stop(): void, unlock(): void, analyser: AnalyserNode | null }`.

- [ ] **Step 1: Failing player tests** (fake `fetchChunk` and `playBlob` with controllable promises):
  - `plays chunks in order`: text of 3 sentences -> `playBlob` called with blobs 1, 2, 3 in order; `onSpeakingChange` sees `true` then `false`.
  - `requests chunk 2 before chunk 1 finishes`: when `playBlob` for chunk 1 is still pending, `fetchChunk` has been called twice.
  - `a failing chunk stops quietly`: chunk 2 rejects -> `play` resolves (no throw), chunk 3 never played, speaking ends `false`.
  - `stop() aborts the current chunk`: the `AbortSignal` passed to `playBlob` is aborted; speaking `false`.
  - `play() while playing stops the previous message`: second `play` aborts the first signal before the second message's first chunk plays.
  - `replay uses the cache`: second `play` of the same id calls `fetchChunk` zero times.
- [ ] **Step 2: Run** `pnpm test -- lib/reply-speech-player.test.ts`. Expected: FAIL.
- [ ] **Step 3: Implement `ReplySpeechPlayer`.** Prefetch one chunk ahead; each `play` takes a fresh `AbortController` and aborts the previous one; a failure logs `console.warn('[Sanadi] speech chunk failed')` with no text and ends.
- [ ] **Step 4: Run** the same command. Expected: PASS.
- [ ] **Step 5: Implement `useReplySpeech`.** One `AudioContext` and `AnalyserNode` per mount, created in `unlock()` (which also calls `ctx.resume()`); `playBlob` decodes with `ctx.decodeAudioData` and plays an `AudioBufferSourceNode` connected through the analyser to the destination, resolving on `ended` and stopping on abort. `play` is a no-op when `enabled` is false or the context was never unlocked; it calls the player with `fetchChunk = (t) => speakPsychologyReply(t, language, voiceGender)`. Close the context on unmount.
- [ ] **Step 6: Run** `pnpm test && pnpm exec tsc --noEmit && pnpm lint`. Expected: pass.
- [ ] **Step 7: Commit.** `git commit -m "feat(frontend): chunked reply speech player"`

### Task 6: Wire speech into the session UI, lip sync and copy

**Files:**
- Modify: `frontend/components/psychology/sanadi-avatar.tsx:5` (`AvatarPhase` adds `'speaking'`)
- Modify: `frontend/components/psychology/sanadi-r3f-avatar.tsx` (jaw from analyser while speaking; new optional prop `analyser?: AnalyserNode | null`)
- Modify: `frontend/components/psychology/session-helpers.ts:44` (`ChatEntry` gains `language?: string`)
- Modify: `frontend/components/psychology/use-therapy-exchange.ts` (store `language: result.language_detected` on assistant entries; in voice mode call `deps.speakReply?.(id, result.reply, result.language_detected)` after the reply is appended)
- Modify: `frontend/components/psychology/use-voice-turn.ts` (call `unlock()` then `stop()` at the start of a recording)
- Modify: `frontend/components/psychology/use-session-prefs.ts` (`speakReplies: boolean`, default true, persisted like `sanadiAvatarPath`, plus `setSpeakReplies`)
- Modify: `frontend/components/psychology/session-settings-sheet.tsx` (a "Speak replies" switch)
- Modify: `frontend/components/psychology/session-voice-view.tsx` (Stop button while `avatarPhase === 'speaking'`; pass `analyser` to `SanadiTalkingHead`)
- Modify: `frontend/components/psychology/session-chat-view.tsx` (Listen button on assistant `text` entries when `voiceOk`, calling `unlock()` then `play(entry.id, entry.content, entry.language ?? 'en')`)
- Modify: `frontend/app/[locale]/dashboard/psychology/page.tsx` (create `useReplySpeech({ enabled: speakReplies && voiceOk, voiceGender: avatarVoiceGender(sanadiAvatarPath) })`, pass its functions down, `'speaking'` maps to `t('voicePhaseSpeaking')`; set `avatarPhase` to `'speaking'`/`'idle'` from `speaking`; `stop()` when leaving voice mode, where `releaseVoiceAudio()` is called at line 232)
- Modify: `frontend/messages/{en,fr,ar}.json`

**Interfaces:**
- Consumes: `useReplySpeech` (Task 5), `avatarVoiceGender` (Task 4).

- [ ] **Step 1: Copy.** In the `psychology` namespace next to `voicePhaseIdle`: `voicePhaseSpeaking` (en "Sanadi is speaking", fr "Sanadi parle", ar "سنادي يتكلم"), `listen` (en "Listen", fr "Écouter", ar "استمع"), `stopSpeaking` (en "Stop", fr "Arrêter", ar "إيقاف"), `speakReplies` (en "Speak replies aloud", fr "Lire les réponses à voix haute", ar "قراءة الردود بصوت عالٍ"). Replace `voiceLabel`: en "Allow voice recording, transcription and spoken replies in therapy sessions", fr "Autoriser l'enregistrement vocal, la transcription et les réponses lues à voix haute pendant les séances de thérapie", ar "السماح بتسجيل الصوت ونسخه وقراءة الردود بصوت عالٍ في جلسات العلاج".
- [ ] **Step 2: Wire the files above.** Lip sync: in the existing `useFrame` loop, when `phase === 'speaking'` and an analyser exists, read `getByteTimeDomainData`, compute RMS, set `jawOpen` to `min(1, rms * 4)` smoothed toward the target (factor 0.35 per frame); otherwise ease `jawOpen` to 0. Only on meshes where `isLikelyFacialMorphMesh` is true.
- [ ] **Step 3: Run** `cd frontend && pnpm lint && pnpm test && pnpm exec tsc --noEmit && pnpm build`. Expected: all pass.
- [ ] **Step 4: Manual check in the browser** (dev stack up, fake data, voice consent granted): in voice mode say one Derja sentence; the reply text appears, then the avatar speaks with jaw movement and the phase line reads "Sanadi is speaking"; Stop silences it; starting a new recording silences it; "Speak replies" off keeps it silent; in typed chat "Listen" plays and a second "Listen" on the same message makes no network request. Expected: all observed. If the free-tier quota is exhausted, record that and retry after the reset.
- [ ] **Step 5: Commit.** `git commit -m "feat(psychology): the avatar speaks its replies"`

### Task 7: Documentation

**Files:**
- Modify: `backend/README.md`, `backend/Psychology Architecture.md` (voice endpoints table: add `/psychology/voice/speak`), `AGENTS.md` (alias list adds `sanadi-tts`; the "Removed on purpose" ElevenLabs line stays).

- [ ] **Step 1: Write the docs.** Route row: patient only, JSON `{text, language, voice_gender}`, `audio/wav`, 400/413/429/503, `voice` consent. README: the new alias and `LLM_MODEL_SPEECH`, and that the free Gemini tier is for testing with made-up data only.
- [ ] **Step 2: Run** `cd backend/fastapi_ai && ../.venv/Scripts/python.exe -m pytest -q tests/test_no_direct_model_calls.py`. Expected: PASS (docs must not spell the banned terms).
- [ ] **Step 3: Commit.** `git commit -m "docs: spoken replies"`

---

## Self-Review

- **Spec coverage:** gateway, service, route, config and tests (Task 2); schema and client (3); chunking and voice by avatar (4); chunked playback, replay cache, stop, autoplay unlock (5); `speaking` phase, lip sync, typed-chat Listen, Speak-replies setting, Stop control, stop on recording, consent copy (6); docs (7); the `instructions` gate (1). Billing is a rollout action for the owner, not a task.
- **Names checked against the code:** `require_roles`, `register_ai_error_handlers`, `ROUTE_FLOOR = 22`, `language_detected`, `user.consent.voice`, `useSessionPrefs`, `isLikelyFacialMorphMesh`, `AvatarPhase` at `sanadi-avatar.tsx:5`.
- **Known gap:** hook and component code (Tasks 5 step 5 and 6) has no automated test because Vitest runs in `node`; the logic that can fail is in `ReplySpeechPlayer`, which is tested, and the rest is covered by the manual check.
