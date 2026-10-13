# Remove kids, Tesseract and ElevenLabs Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Delete the `kids` feature, the Tesseract OCR path and ElevenLabs text-to-speech so no dead code, dependency or config remains.

**Architecture:** Pure removal in dependency order (consumers before providers) so every commit builds and passes tests. The one behavioural change is OCR: Azure Document Intelligence becomes the only engine and must fail loudly (`AIUnavailable` → HTTP 503) instead of returning empty text. One cleanup migration in the `users` app drops the kids tables on any database.

**Tech Stack:** Django 5 / DRF, FastAPI, Next.js 16 (pnpm, webpack build), pytest, Django test runner, Docker Compose.

**Spec:** `docs/superpowers/specs/2026-10-13-remove-kids-tesseract-elevenlabs-design.md`

## Global Constraints

- Removal list (must be gone at the end, outside `docs/superpowers/` and `.superpowers/`): `kids`, `tesseract`, `pytesseract`, `local_ocr`, `ocr_language`, `pocket`, `sanadi-groq`, `elevenlabs`, `eleven_`, `xi-api`, `psychology_tts`, `synthesizePsychologyVoice`.
- Kids data is dropped (owner decision). The 7 tables: `kids_kidsinteraction`, `kids_kidsprofile`, `kids_kidsinstructiondocument`, `kids_kidsinstructionchunk`, `kids_kidsdailycheckin`, `kids_kidsassistantturn`, `kids_kidsstorysession`.
- OCR: Azure Document Intelligence only; failure or missing credentials raises `core.llm.AIUnavailable` (mapped to HTTP 503 by `core/llm_http.py`; Django passes 503 through via `AI_PASSTHROUGH_STATUSES`). A page Azure reads successfully but finds empty is not an error.
- Psychology voice keeps speech-to-text (`core.llm.transcribe`); text-to-speech and avatar lip-sync are removed. Typed chat and mic input must keep working.
- AI/LLM code lives in FastAPI only. Django ends with no AI dependency (`huggingface-hub` removed after confirming no import).
- Never read, create, edit or stage `backend/.env`, `backend/litellm.env` or the live `litellm_config.yaml`. Commit messages carry no Claude/Co-Authored-By attribution.
- Commands: FastAPI `cd backend/fastapi_ai && ../../.venv/Scripts/python.exe -m pytest -q`; Django `cd backend/django_app && ../../.venv/Scripts/python.exe manage.py test`; frontend `cd frontend && pnpm exec tsc --noEmit` and `pnpm build`.

## Review Focus

- Azure OCR missing credentials or a failing call must produce HTTP 503 and a failed document, never a successful extraction with empty text (Task 4).
- PDFs must still reach Azure directly (previously local OCR rasterised PDFs): the Azure call receives the PDF bytes and `application/pdf` content type (Task 4).
- The cleanup migration must work on a database that has the kids tables, on one that does not (fresh), and when run twice (Task 3).
- After TTS removal the psychology avatar must not get stuck in a `speaking` phase and the reply must still render as text (Task 5).
- `POST /psychology/voice/synthesize` must be 404/405, and `POST /psychology/voice/transcribe` must be unchanged (Task 6).

---

### Task 1: Remove kids from the frontend

**Files:**
- Delete: `frontend/app/dashboard/kids/_page.tsx`, `frontend/app/[locale]/dashboard/kids/page.tsx`, `frontend/lib/kids-api.ts`
- Modify: `frontend/components/layout/navbar.tsx:44`, `frontend/components/layout/sidebar.tsx:40` (also drop the now-unused `Baby` icon import), `frontend/messages/{en,fr,ar}.json` (the top-level `kids` block and `nav.kids`), `frontend/next.config.mjs:39`, `frontend/proxy.ts:12,33`, `frontend/scripts/update-i18n.js` (the `en.kids`/`fr.kids`/`ar.kids` sections)

**Interfaces:**
- Produces: a frontend with no `/kids` route, API client, nav entry, i18n keys or rewrite.

- [ ] **Step 1: Delete the three kids files and remove every kids reference listed above.** Remove only kids content from the JSON (keep file structure and key order otherwise).
- [ ] **Step 2: Verify no kids reference remains in the frontend:** `git grep -n -i kids -- frontend ':!frontend/pnpm-lock.yaml'` prints nothing (generated `frontend/.next/` is untracked and ignored).
- [ ] **Step 3: Verify build:** `pnpm exec tsc --noEmit` exits 0, then `pnpm build` exits 0 and its route list has no `/dashboard/kids`.
- [ ] **Step 4: Commit:** `git add -A frontend && git commit -m "chore: remove the kids module from the frontend"`

---

### Task 2: Remove kids from FastAPI and the LiteLLM config

**Files:**
- Delete: `backend/fastapi_ai/kids/` (router and `__init__`)
- Modify: `backend/fastapi_ai/main.py:60,123`, `backend/fastapi_ai/tests/test_no_direct_model_calls.py:16` (remove the `django_app/kids/views.py` allowlist entry), `litellm_config.yaml.example` (remove the `sanadi-groq` model), `backend/litellm.env.example:12` (remove the Groq block and `GROQ_API_KEY`), `backend/fastapi_ai/tests/test_litellm_config.py` (alias expectations: drop `sanadi-groq`; the proxy env example must no longer define `GROQ_API_KEY`), `backend/.env.example` (any `GROQ`/`KIDS_*` leftovers)
- Test: `backend/fastapi_ai/tests/test_litellm_config.py`

**Interfaces:**
- Consumes: Task 1 (frontend no longer calls `/kids/*`).
- Produces: FastAPI with no kids router; LiteLLM config with four aliases (`sanadi-small|large|embedding|transcribe`).

- [ ] **Step 1: Update `test_litellm_config.py` first** so the alias test expects exactly the four aliases (no `sanadi-groq`) and add `test_proxy_env_example_has_no_groq_key` (the `litellm.env.example` defines no `GROQ_API_KEY`). Run `pytest tests/test_litellm_config.py -q`; expected RED on the two assertions.
- [ ] **Step 2: Remove the files and references above.** Also grep `backend/fastapi_ai` for any other `kids` import (`git grep -n -i kids -- backend/fastapi_ai`) and clear them.
- [ ] **Step 3: Run the full FastAPI suite:** expected all pass (the guard test now has no kids exemption, so it also proves no direct provider call remains).
- [ ] **Step 4: Commit:** `git add -A backend litellm_config.yaml.example && git commit -m "chore: remove the kids router and the Groq alias"` (never stage the live `litellm_config.yaml`).

---

### Task 3: Remove the kids Django app with a cleanup migration

**Files:**
- Delete: `backend/django_app/kids/` (whole app), `backend/django_app/requirements-kids-pocket-tts.txt`
- Create: `backend/django_app/users/migrations/0008_drop_kids_artifacts.py` (use the next free number), `backend/django_app/users/test_drop_kids_artifacts.py`
- Modify: `backend/django_app/core/settings.py:49` (remove `"kids"` from `INSTALLED_APPS`), `backend/django_app/core/urls.py:17`, `backend/django_app/core/media_views.py:16` (comment), `backend/django_app/core/test_media.py` (replace the `kids` media directory fixtures with a neutral name, e.g. `uploads`; keep every traversal, 401/403, 404 and content-disposition assertion), `backend/django_app/clinical/management/commands/generate_synthetic_datasets.py:15,198-` and `backend/django_app/clinical/tests/test_synthetic_datasets_command.py:7,28` (drop the KidsInteraction generation and its count assertion), `backend/django_app/requirements.txt` (remove `huggingface-hub` only if `git grep -n huggingface_hub -- backend/django_app` finds no import outside `kids/`), `backend/ARCHITECTURE.md`, `backend/README.md`, `README.md` (kids mentions)

**Interfaces:**
- Produces: `drop_kids_artifacts(apps, schema_editor) -> None` in the new migration module; Django with no `kids` app and no AI dependency.

- [ ] **Step 1: Write the failing test** `users/test_drop_kids_artifacts.py` (Django `TestCase`): import the migration module with `importlib.import_module("users.migrations.0008_drop_kids_artifacts")`; with `connection.schema_editor()` create two scratch tables named like kids tables (`CREATE TABLE kids_kidsprofile (id integer)`, `kids_kidsstorysession`), insert a `ContentType(app_label="kids", model="kidsprofile")` and a `django_migrations` row for app `kids`, call `drop_kids_artifacts(django.apps.apps, schema_editor)`, then assert: both tables are gone, no `kids` ContentType, no `kids` rows in `django_migrations`; calling it a second time raises nothing (idempotent); and `users.migrations` module's operation list has exactly one `RunPython` whose reverse is a no-op.
- [ ] **Step 2: Run to verify failure:** `manage.py test users.test_drop_kids_artifacts` → FAIL (module missing).
- [ ] **Step 3: Implement the migration.** Dependencies: the previous `users` migration plus `("contenttypes", "0002_remove_content_type_name")`. `drop_kids_artifacts` runs `DROP TABLE IF EXISTS <table> CASCADE` for each of the 7 tables via `schema_editor.execute`, deletes `ContentType` rows with `app_label="kids"` through `apps.get_model("contenttypes", "ContentType")`, and deletes `app="kids"` rows from `django_migrations` with a parameterised `DELETE`. The operation is `migrations.RunPython(drop_kids_artifacts, migrations.RunPython.noop)`.
- [ ] **Step 4: Remove the kids app and every reference listed above**, then `git grep -n -i kids -- backend ':!*.md'` must print nothing (migration table names in the new file and its test are the only allowed hits: they spell `kids_kids...`, so allow exactly those two files).
- [ ] **Step 5: Verify:** `manage.py makemigrations --check --dry-run` exits 0; full Django suite passes; and, if Docker is available, against a throwaway Postgres: on the previous commit run `manage.py migrate` (creating the kids tables), switch to this commit, run `manage.py migrate` again, and confirm the 7 tables no longer exist (`\dt kids_*` is empty). If Docker is unavailable, say in the report that this live-database check was not run; the unit test in Step 1 still covers the function.
- [ ] **Step 6: Commit:** `git add -A backend README.md && git commit -m "chore: remove the kids Django app and drop its tables"`

---

### Task 4: OCR is Azure Document Intelligence only

**Files:**
- Delete: `backend/fastapi_ai/extraction/services/local_ocr.py`, `backend/fastapi_ai/extraction/test_local_ocr_observability.py`, `backend/fastapi_ai/tests/test_ocr_language.py`
- Modify: `backend/fastapi_ai/extraction/services/azure_ocr.py`, `backend/fastapi_ai/extraction/services/orchestrator.py`, `backend/fastapi_ai/extraction/router.py:38`, `backend/fastapi_ai/extraction/evaluation/runner.py` (drop `ocr_backend`), `backend/fastapi_ai/scripts/run_extraction_evaluation.py` (drop `--ocr-backend`), `backend/fastapi_ai/extraction/test_deepeval_runner.py:73`, `backend/fastapi_ai/tests/test_extraction_gateway.py:85-116`, `backend/fastapi_ai/core/config.py:37` (remove `ocr_language`), `backend/fastapi_ai/requirements.txt` (remove `pytesseract`, and `pdf2image` if unused), `backend/fastapi_ai/Dockerfile` (remove the three `tesseract-ocr*` packages and `poppler-utils` if `pdf2image` is gone), `backend/ARCHITECTURE.md:91-94`, `backend/OCR Architecture.md`
- Test: `backend/fastapi_ai/tests/test_azure_ocr.py` (create), `backend/fastapi_ai/tests/test_extraction_gateway.py`

**Interfaces:**
- Consumes: `core.llm.AIUnavailable`.
- Produces: `async extract_azure_ocr_payload(file_bytes: bytes, mime_type: str) -> dict` (same payload shape, now raising `AIUnavailable` when credentials are missing or the SDK call fails); `async extract_document_payload(file_bytes: bytes, mime_type: str, *, user_id: int | None = None) -> dict` (no `ocr_backend` parameter).

- [ ] **Step 1: Write the failing tests** in `tests/test_azure_ocr.py`: `test_missing_credentials_raises_ai_unavailable` (blank endpoint and key in `settings`); `test_sdk_failure_raises_ai_unavailable` (monkeypatch `DocumentIntelligenceClient` to raise); `test_pdf_bytes_and_content_type_reach_azure` (fake client records `body`/`content_type`; assert `application/pdf` and the same bytes); `test_empty_page_is_not_an_error` (fake result with no lines returns `text == ""` and a note, no exception). Update `test_extraction_gateway.py`: its OCR stub patches `orchestrator.extract_azure_ocr_payload` (async) and drops `ocr_backend=` from calls; add `test_azure_unavailable_propagates_from_extract_document_payload` asserting `AIUnavailable` surfaces unchanged.
- [ ] **Step 2: Run to verify failure:** `pytest tests/test_azure_ocr.py tests/test_extraction_gateway.py -q` → FAIL.
- [ ] **Step 3: Implement.** `azure_ocr.py`: replace the "credentials not configured" and `except Exception` returns with raising `AIUnavailable` (log the cause, include a short message; do not leak secrets). Keep the success path and the empty-text note. `orchestrator.py`: flow is `optimize_image_for_ocr` → `await extract_azure_ocr_payload` → existing extraction steps; delete the `ocr_backend` parameter, validation and fallbacks; do not catch `AIUnavailable`. Update the router call, evaluation runner/CLI and `test_deepeval_runner.py` for the removed parameter.
- [ ] **Step 4: Delete the local OCR code and its tests; remove the dependencies, `ocr_language` and Docker packages.** Re-derive remaining apt packages: keep a package only if the image still imports need it. If Docker is available, `docker build` the FastAPI image and run `python -c "import cv2, PIL, torch"` inside it; keep `libgl1 libxcb1 libglib2.0-0` unless that check passes without them. If Docker is unavailable, keep them and say so in the report.
- [ ] **Step 5: Docs:** `ARCHITECTURE.md` §4 and `OCR Architecture.md` describe the Azure-only pipeline (remove fallback strategy text, the Tesseract diagram branch and the "Fallback Engine" bullet).
- [ ] **Step 6: Run the full FastAPI suite** → all pass. **Commit:** `git add -A backend && git commit -m "feat: OCR runs on Azure Document Intelligence only; fail loudly when unavailable"`

---

### Task 5: Remove text-to-speech from the frontend

**Files:**
- Modify: `frontend/lib/psychology-api.ts:247-305` (remove `SynthesizedSpeech` and `synthesizePsychologyVoice`), `frontend/app/dashboard/psychology/_page.tsx` (remove `speakAssistantReply` at ~730-760 and its call at ~881, the playback-only `speaking` transitions, imports of the removed exports, and unused i18n keys), `frontend/components/psychology/sanadi-r3f-avatar.tsx` (remove `speakFromServiceTts` from `SanadiTalkingHeadHandle`, the viseme/lip-sync code `buildSegments`/`wordToVisemes` and helpers, and the playback audio-analyser plumbing used only for TTS; keep model rendering and idle/listening/thinking animation), `frontend/messages/{en,fr,ar}.json` (strings used only by TTS playback), `frontend/app/api/sanadi-talkinghead-default/route.ts` only if it served only TTS assets (otherwise leave)
- Verify only: `frontend/components/psychology/sanadi-waveform.tsx` (mic waveform stays)

**Interfaces:**
- Consumes: Task 6 is independent; this task only removes the client call to `/psychology/voice/synthesize`.
- Produces: the psychology page shows assistant replies as text and never enters a `speaking` phase from playback.

- [ ] **Step 1: Remove the exports, the call site and the dead avatar/lip-sync code.** After each reply the avatar phase must return to idle (trace every `setAvatarPhase('speaking')` and remove or replace with the idle transition).
- [ ] **Step 2: Verify:** `pnpm exec tsc --noEmit` exits 0; `git grep -n -i "synthesize\|SynthesizedSpeech\|speakFromServiceTts\|wtimes\|wdurations\|viseme" -- frontend ':!frontend/pnpm-lock.yaml'` prints nothing; `pnpm build` exits 0. Add a short note to the report on how the page behaves after a reply (phase transitions), traced from the code.
- [ ] **Step 3: Commit:** `git add -A frontend && git commit -m "chore: remove text-to-speech playback from the psychology page"`

---

### Task 6: Remove ElevenLabs from FastAPI

**Files:**
- Modify: `backend/fastapi_ai/psychology/voice_service.py` (keep only speech-to-text: `_whisper_language`, `transcribe_audio_bytes`; delete `ElevenLabsSpeechError`, `VoiceConfigurationError` if unused, `ELEVENLABS_TTS_TIMESTAMPS_URL`, `_elevenlabs_voice_id`, `_chars_to_word_timestamps`, `_synthesize_elevenlabs`, `synthesize_speech_mp3`, unused imports such as `httpx`), `backend/fastapi_ai/psychology/router.py:31-38,296-311` (remove the `/voice/synthesize` route and imports), `backend/fastapi_ai/psychology/schemas.py:171` (`VoiceSynthesizeRequest`), `backend/fastapi_ai/core/config.py:120-167` (`elevenlabs_api_key`, `psychology_tts_provider`, `psychology_elevenlabs_*`, the provider-normalising validator and comments), `backend/.env.example:55-56`, `backend/Psychology Architecture.md` (voice section, endpoint table row, §8.4, rate-limit note, TTS row), `README.md`
- Test: `backend/fastapi_ai/tests/test_voice_stt.py`; add `backend/fastapi_ai/tests/test_voice_routes.py` if no route-level test file exists

**Interfaces:**
- Consumes: Task 5 (frontend no longer calls the endpoint).
- Produces: `psychology/voice_service.py` exporting only `transcribe_audio_bytes(data: bytes, *, filename: str, language_hint: str | None = None, user_id: int | None = None) -> tuple[str, str | None]`.

- [ ] **Step 1: Write the failing tests:** `test_synthesize_route_is_gone` (POST `/psychology/voice/synthesize` returns 404 or 405 with a valid patient token fixture used by the existing STT route tests); `test_transcribe_route_still_works` (existing STT route test unchanged and passing); `test_config_has_no_tts_settings` (no attribute whose name contains `elevenlabs` or `tts` on `core.config.settings`). Delete the TTS cases in `test_voice_stt.py`. Run: expected RED on the first and third.
- [ ] **Step 2: Implement the removals above.**
- [ ] **Step 3: Verify:** full FastAPI suite passes; `git grep -n -i "elevenlabs\|eleven_\|xi-api\|psychology_tts" -- backend` prints nothing.
- [ ] **Step 4: Commit:** `git add -A backend README.md && git commit -m "chore: remove ElevenLabs text-to-speech from FastAPI"`

---

### Task 7: Final sweep and hygiene guard

**Files:**
- Modify: `backend/fastapi_ai/tests/test_no_direct_model_calls.py` (add a hygiene test), docs and READMEs as found by the grep, `backend/fastapi_ai/requirements.txt` / `backend/django_app/requirements.txt` (anything left unused)
- Test: `backend/fastapi_ai/tests/test_no_direct_model_calls.py`

- [ ] **Step 1: Write the failing hygiene test** `test_removed_features_stay_removed`: scan tracked text files outside `docs/superpowers/` (use the same walker pattern as the guard, over `backend/`, `frontend/` excluding `node_modules`, `.next`, lockfiles, and `docs/`) for the removal-list terms from Global Constraints (case-insensitive) and assert none, except the new migration file and its test (which spell `kids_kids...` table names; allowlist exactly those two paths). Run: expect RED if anything remains.
- [ ] **Step 2: Clear whatever the test and `git grep -n -i "kids\|tesseract\|elevenlabs\|pocket\|sanadi-groq" -- . ':!docs/superpowers' ':!frontend/pnpm-lock.yaml'` find** (docs, READMEs, comments, lockfile entries for unused packages via `pnpm install` only if `package.json` changed).
- [ ] **Step 3: Full verification:** FastAPI suite, Django suite, `makemigrations --check --dry-run`, `pnpm exec tsc --noEmit`, `pnpm build`, `docker compose -f docker-compose.yml config -q` (note: needs `backend/litellm.env`; if absent, validate with a temporary dummy env file outside the repo as in the earlier branch), and the grep above must print nothing.
- [ ] **Step 4: Commit:** `git add -A backend frontend docs README.md && git commit -m "chore: final sweep for removed features; add a hygiene test"` (confirm `git status --short` shows no `.env`, `litellm.env` or live `litellm_config.yaml` staged).

---

## Owner checklist (after merge)

1. Deploy runs `manage.py migrate`; the `users` cleanup migration drops the kids tables. Back up the database first if any kids data matters.
2. Delete the kids media folder from the media volumes (local `backend/django_app/media/kids` and on the VM) and `GROQ_API_KEY` / `ELEVENLABS_API_KEY` from your env files.
3. Remove the `sanadi-groq` model from your live `litellm_config.yaml` and restart the proxy.
4. Voice mode now shows replies as text only; decide the replacement TTS in the psychology emotion/voice project (C).

## Self-review

- **Spec coverage:** kids frontend (T1), kids FastAPI/LiteLLM (T2), kids Django + migration + synthetic datasets + media (T3), Tesseract + Azure semantics + Docker deps (T4), ElevenLabs frontend (T5) and backend (T6), docs/hygiene/verification (T7). Spec success criteria map to T7 Step 3.
- **Types and names:** `drop_kids_artifacts`, `extract_azure_ocr_payload`, `extract_document_payload(..., user_id=...)`, `transcribe_audio_bytes` are used consistently across tasks.
- **Not verified:** the exact next migration number in `users` (implementer checks), the Docker apt-package minimum (needs a build), and the frontend lip-sync deletion scope (implementer traces imports).
