# Remove the `kids` module, Tesseract OCR and ElevenLabs TTS

Date: 2026-10-13 · Status: draft for review
Part of a four-project architecture cleanup (A removals → B boundary hardening → C psychology emotion models and fusion; D god-file splits ride along with B/C). This spec is **A** only.

## Goal

Delete the `kids` feature, the Tesseract OCR path and ElevenLabs text-to-speech completely, so nothing dead remains, the FastAPI image is lighter, and all AI/LLM code lives in FastAPI only.

**Success criteria**
- `git grep -i` for `kids`, `tesseract`, `pytesseract`, `local_ocr`, `ocr_language`, `pocket`, `sanadi-groq`, `elevenlabs`, `eleven_`, `xi-api`, `psychology_tts`, `synthesizePsychologyVoice` finds nothing outside historical `docs/superpowers/` and `.superpowers/`.
- Django contains no AI/LLM code and no AI dependency (`huggingface-hub` removed).
- OCR is Azure Document Intelligence only; an Azure failure marks the document failed with a clear error.
- Both test suites, `next build`, `docker compose config` and `makemigrations --check` pass; `migrate` runs on a database that already has the kids tables.

## Decisions (from the owner)

- Existing kids data is **dropped**: 7 tables and the kids media folder. No archive. Permanent for real data; acceptable because the feature is being rebuilt from scratch with a new stack.
- Tesseract is not needed; Azure OCR is the single engine, no fallback.
- ElevenLabs is no longer used: remove all of it (kids voice cloning, psychology text-to-speech, config, env, docs). **Ruling:** the Sanadi companion therefore stops speaking replies aloud until a replacement TTS is chosen in project C; typed chat and microphone input (speech-to-text through the LLM gateway) keep working. Costs a visible product regression for patients using voice mode; reversible through git.
- AI/LLM code belongs in FastAPI. Django has only `kids` AI code today, so deleting `kids` satisfies this.

## Scope

In: the `kids` feature in frontend, FastAPI, Django, LiteLLM config and docs; Tesseract in code, dependencies, Docker image and docs; ElevenLabs TTS in FastAPI, frontend, config and docs.
Out: the psychology emotion models and the replacement TTS (project C), boundary hardening (B), the god-file splits (D), the Azure OCR implementation itself beyond removing its fallback.

## Design

### 1. Remove `kids` (order keeps every commit green)

1. **Frontend:** delete `app/dashboard/kids/_page.tsx`, `app/[locale]/dashboard/kids/page.tsx`, `lib/kids-api.ts`; remove the entries in `components/layout/navbar.tsx` and `sidebar.tsx`; remove the `kids` keys from `messages/{en,fr,ar}.json`; remove the `/kids/:path*` rewrite in `next.config.mjs` and the `/kids/` prefix and matcher entry in `proxy.ts`.
2. **FastAPI:** delete `kids/` (router), its `include_router` in `main.py`, and any kids test. Remove the `django_app/kids/views.py` entry from the guard allowlist in `tests/test_no_direct_model_calls.py` (the guard gets stricter).
3. **Django code:** remove `kids` from `core/urls.py`; remove kids references in `clinical/management/commands/generate_synthetic_datasets.py` (and its test) and in `core/media_views.py`; replace the `core/test_media.py` fixtures that use a `kids/` media directory with a neutral directory name, keeping the traversal and content-disposition assertions.
4. **Database, one cleanup migration in a surviving app.** Add `users/00NN_drop_kids_artifacts.py` (next free number after `0007_doctorprofile_is_verified`), a single `RunPython(drop_kids_artifacts, noop_reverse)` that: runs `DROP TABLE IF EXISTS ... CASCADE` for the 7 tables (`kids_kidsinteraction`, `kids_kidsprofile`, `kids_kidsinstructiondocument`, `kids_kidsinstructionchunk`, `kids_kidsdailycheckin`, `kids_kidsassistantturn`, `kids_kidsstorysession`); deletes the `kids` rows from `django_content_type` through the ORM (cascades to permissions); and deletes the `kids` rows from `django_migrations`. It runs on any database whatever kids migrations it had applied, is a no-op on a fresh one, and is irreversible (reverse is a no-op). The `kids` app and its migrations are then deleted in the same change. This replaces the earlier two-step design, which would have left orphaned tables when a deployment skipped the intermediate version.
5. **Media and files:** delete the kids media folder from the local and deployed media volumes (owner checklist; not in git).
6. **Config and dependencies:** remove the `sanadi-groq` alias from `litellm_config.yaml.example` and `GROQ_API_KEY` from `backend/litellm.env.example` (plus the alias test expectations in `tests/test_litellm_config.py`); remove `KIDS_MAIN_ASSISTANT_MODEL` and any `GROQ`/`pocket`/`fish` leftovers; delete `requirements-kids-pocket-tts.txt`; remove `huggingface-hub` from `django_app/requirements.txt` after confirming no Django import uses it; remove every kids voice-clone setting (ElevenLabs, Fish, Pocket).
7. **Docs:** remove kids from `README.md`, `backend/README.md`, `backend/ARCHITECTURE.md` module tables and `core` comments.

### 2. Remove Tesseract

- Delete `extraction/services/local_ocr.py`, `extraction/test_local_ocr_observability.py` and `tests/test_ocr_language.py`; remove `pdf2image` and `poppler-utils` if nothing else uses them (only `local_ocr` does today).
- `extraction/services/orchestrator.py`: flow becomes preprocess → `extract_azure_ocr_payload` → extraction. The `ocr_backend` parameter, the dynamic-import and `None` fallback branches go, as do the `ocr_backend` plumbing in `extraction/evaluation/runner.py`, `scripts/run_extraction_evaluation.py` and `extraction/test_deepeval_runner.py`.
- `extraction/services/azure_ocr.py` currently swallows every error and returns empty text (safe only because Tesseract caught it). It must instead raise `core.llm.AIUnavailable` when Document Intelligence is unconfigured or the call fails. `core/llm_http.py` already maps that to HTTP 503 and Django's `AI_PASSTHROUGH_STATUSES` passes it to the failed-document message. A genuinely empty page (Azure succeeded, no text) is not an error and keeps using the existing vision-extraction path for images.
- Remove `pytesseract` from `requirements.txt`, the three `tesseract-ocr*` apt packages from `fastapi_ai/Dockerfile`, and `ocr_language` from `core/config.py`.
- Re-derive the remaining apt packages: keep a package only if an import in the image still needs it (`poppler-utils` for `pdf2image`; check `libgl1`, `libxcb1`, `libglib2.0-0` against `opencv-python-headless`, `torch` and `segmentation-models-pytorch`); document the result in the commit message.
- Docs: `OCR Architecture.md` (strategy, diagram, fallback text) and `ARCHITECTURE.md` §4.

### 3. Remove ElevenLabs (psychology text-to-speech)

- **FastAPI:** in `psychology/voice_service.py` delete synthesis (`_synthesize_elevenlabs`, `synthesize_speech_mp3`, `_elevenlabs_voice_id`, `_chars_to_word_timestamps`, `ElevenLabsSpeechError`, the TTS-specific `VoiceConfigurationError` use) and keep only speech-to-text; remove the `POST /psychology/voice/synthesize` route and its imports in `psychology/router.py`; remove `VoiceSynthesizeRequest` from `schemas.py`; remove from `core/config.py` `elevenlabs_api_key`, `psychology_tts_provider`, `psychology_elevenlabs_*` and the validator that normalises the provider; remove the "ElevenLabs only" comments; update the voice tests (`test_voice_stt.py` keeps only STT cases; delete TTS tests).
- **Frontend:** remove `synthesizePsychologyVoice` and the `SynthesizedSpeech` type from `lib/psychology-api.ts`; in `app/dashboard/psychology/_page.tsx` remove `speakAssistantReply` and its call after each reply, the `speaking` avatar phase transitions that only exist for playback, and the related i18n strings; in `components/psychology/sanadi-r3f-avatar.tsx` remove the TTS entry point `speakFromServiceTts`, the viseme/lip-sync timeline (`buildSegments`, `wordToVisemes` and friends) and the audio-analyser plumbing that existed only for playback, keeping the avatar render, idle/listening/thinking animation and the microphone waveform. Remove the `/psychology/voice/synthesize` mention in rewrites/docs if any. The implementer verifies with `tsc` and `next build` that nothing else imported the removed exports.
- **Config and docs:** remove `ELEVENLABS_API_KEY` from `backend/.env.example`; update `Psychology Architecture.md` (voice section, TTS row, endpoint table, section 8.4, rate-limit note) and `README.md`.
- **Out of scope here:** choosing a replacement TTS and the avatar's future lip-sync; that is decided in project C.

## Error handling

Azure OCR failure → the `extraction` route returns an error status the existing `AI_PASSTHROUGH_STATUSES` handling in Django maps to a failed document with a message; no fallback, no silent empty text.

## Testing

- Delete tests of removed code; update tests that referenced it (`test_media`, synthetic-datasets command, `test_litellm_config`, guard).
- New: orchestrator test that an unconfigured or failing Azure OCR raises the documented error and never returns empty text as success.
- New: a repo-hygiene test (in the existing guard test) that fails if `pytesseract` or `kids` returns to the dependency files or `INSTALLED_APPS`.
- Final verification list from "Success criteria"; Docker image build checked with `docker build` for the FastAPI service if Docker is available.

## Risks

- The drop migration destroys any real kids data (accepted by the owner).
- Removing TTS removes spoken replies and avatar lip-sync from the psychology voice mode until project C picks a replacement (accepted by the owner's instruction to drop ElevenLabs).
- Removing the fallback means an Azure OCR outage stops document processing (intended).
- Image-size claims are unmeasured until the build is run; the spec does not promise a number.
- Frontend `next build` may surface leftover imports of `kids-api`; the plan treats the build as a gate.
