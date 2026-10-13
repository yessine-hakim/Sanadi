# Remove the `kids` module and Tesseract OCR

Date: 2026-10-13 · Status: draft for review
Part of a four-project architecture cleanup (A removals → B boundary hardening → C psychology emotion models and fusion; D god-file splits ride along with B/C). This spec is **A** only.

## Goal

Delete the `kids` feature and the Tesseract OCR path completely, so nothing dead remains, the FastAPI image is lighter, and all AI/LLM code lives in FastAPI only.

**Success criteria**
- `git grep -i` for `kids`, `tesseract`, `pytesseract`, `local_ocr`, `ocr_language`, `pocket`, `sanadi-groq` finds nothing outside historical `docs/superpowers/` and `.superpowers/`.
- Django contains no AI/LLM code and no AI dependency (`huggingface-hub` removed).
- OCR is Azure Document Intelligence only; an Azure failure marks the document failed with a clear error.
- Both test suites, `next build`, `docker compose config` and `makemigrations --check` pass; `migrate` runs on a database that already has the kids tables.

## Decisions (from the owner)

- Existing kids data is **dropped**: 7 tables and the kids media folder. No archive. Permanent for real data; acceptable because the feature is being rebuilt from scratch with a new stack.
- Tesseract is not needed; Azure OCR is the single engine, no fallback.
- AI/LLM code belongs in FastAPI. Django has only `kids` AI code today, so deleting `kids` satisfies this.

## Scope

In: the `kids` feature in frontend, FastAPI, Django, LiteLLM config and docs; Tesseract in code, dependencies, Docker image and docs.
Out: the psychology emotion models (project C), boundary hardening (B), the god-file splits (D), the Azure OCR implementation itself beyond removing its fallback.

## Design

### 1. Remove `kids` (order keeps every commit green)

1. **Frontend:** delete `app/dashboard/kids/_page.tsx`, `app/[locale]/dashboard/kids/page.tsx`, `lib/kids-api.ts`; remove the entries in `components/layout/navbar.tsx` and `sidebar.tsx`; remove the `kids` keys from `messages/{en,fr,ar}.json`; remove the `/kids/:path*` rewrite in `next.config.mjs` and the `/kids/` prefix and matcher entry in `proxy.ts`.
2. **FastAPI:** delete `kids/` (router), its `include_router` in `main.py`, and any kids test. Remove the `django_app/kids/views.py` entry from the guard allowlist in `tests/test_no_direct_model_calls.py` (the guard gets stricter).
3. **Django code:** remove `kids` from `core/urls.py`; remove kids references in `clinical/management/commands/generate_synthetic_datasets.py` (and its test) and in `core/media_views.py`; replace the `core/test_media.py` fixtures that use a `kids/` media directory with a neutral directory name, keeping the traversal and content-disposition assertions.
4. **Database, two steps:** (a) keep the app installed and add one migration `kids/0004_delete_kids_models` deleting all 7 models (`KidsInteraction`, `KidsProfile`, `KidsInstructionDocument`, `KidsInstructionChunk`, `KidsDailyCheckin`, `KidsAssistantTurn`, `KidsStorySession`) in dependency order; (b) in the next commit remove the app (`INSTALLED_APPS`, directory, migrations). Result: a database that ran 0001-0003 migrates cleanly to the dropped state through 0004. **Known limit:** after step (b) a fresh database never creates the tables, and an existing database still has `kids_*` rows in `django_migrations` plus (if 0004 ran) no tables; that is harmless. If a deployment skips 0004 and goes straight to step (b), the 7 tables remain orphaned and need a manual `DROP TABLE`; the plan documents this in the owner checklist.
5. **Media and files:** delete the kids media folder from the local and deployed media volumes (owner checklist; not in git).
6. **Config and dependencies:** remove the `sanadi-groq` alias from `litellm_config.yaml.example` and `GROQ_API_KEY` from `backend/litellm.env.example` (plus the alias test expectations in `tests/test_litellm_config.py`); remove `KIDS_MAIN_ASSISTANT_MODEL` and any `GROQ`/`pocket`/`fish` leftovers; delete `requirements-kids-pocket-tts.txt`; remove `huggingface-hub` from `django_app/requirements.txt` after confirming no Django import uses it; remove ElevenLabs/voice-clone settings that only kids used (verify before deleting; psychology voice uses ElevenLabs and stays).
7. **Docs:** remove kids from `README.md`, `backend/README.md`, `backend/ARCHITECTURE.md` module tables and `core` comments.

### 2. Remove Tesseract

- Delete `extraction/services/local_ocr.py` and `extraction/test_local_ocr_observability.py`.
- `extraction/services/orchestrator.py`: flow becomes preprocess → `extract_azure_ocr_payload` → extraction; the dynamic-import/`None` fallback branches go. If Azure OCR is unconfigured or raises, the orchestrator raises a clear error that the router and Django's `documents/services/pipeline.py` already surface as a failed document (confirm and add a test).
- Remove `pytesseract` from `requirements.txt`, the three `tesseract-ocr*` apt packages from `fastapi_ai/Dockerfile`, and `ocr_language` from `core/config.py`.
- Re-derive the remaining apt packages: keep a package only if an import in the image still needs it (`poppler-utils` for `pdf2image`; check `libgl1`, `libxcb1`, `libglib2.0-0` against `opencv-python-headless`, `torch` and `segmentation-models-pytorch`); document the result in the commit message.
- Docs: `OCR Architecture.md` (strategy, diagram, fallback text) and `ARCHITECTURE.md` §4.

## Error handling

Azure OCR failure → the `extraction` route returns an error status the existing `AI_PASSTHROUGH_STATUSES` handling in Django maps to a failed document with a message; no fallback, no silent empty text.

## Testing

- Delete tests of removed code; update tests that referenced it (`test_media`, synthetic-datasets command, `test_litellm_config`, guard).
- New: orchestrator test that an unconfigured or failing Azure OCR raises the documented error and never returns empty text as success.
- New: a repo-hygiene test (in the existing guard test) that fails if `pytesseract` or `kids` returns to the dependency files or `INSTALLED_APPS`.
- Final verification list from "Success criteria"; Docker image build checked with `docker build` for the FastAPI service if Docker is available.

## Risks

- The drop migration destroys any real kids data (accepted by the owner).
- Removing the fallback means an Azure OCR outage stops document processing (intended).
- Image-size claims are unmeasured until the build is run; the spec does not promise a number.
- Frontend `next build` may surface leftover imports of `kids-api`; the plan treats the build as a gate.
