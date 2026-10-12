# Sanadi AI Gateway Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Route every text, vision and embedding model call in `fastapi_ai` through one Azure OpenAI gateway that records per-user usage and enforces a daily token cap.

**Architecture:** A new `fastapi_ai/core/llm.py` owns two lazily created Azure clients, maps a `small`/`large` tier to a deployment, retries once, writes one `monitoring_aiusage` row per call through the shared psycopg pool, and refuses calls over the daily cap. Call sites are migrated one module at a time; each keeps its existing fallback. Embeddings move to the Azure embedding deployment and both Qdrant collections are rebuilt.

**Tech Stack:** FastAPI, `openai` (already in `requirements.txt`; `AzureOpenAI`/`AsyncAzureOpenAI`), psycopg pool (`core/db.py`), Django model + migration (`monitoring` app), Qdrant, pytest.

**Spec:** `docs/superpowers/specs/2026-10-12-sanadi-saas-roadmap-design.md` (Part 2 only; Part 1 is the roadmap, each later sub-project gets its own plan).

## Global Constraints

- Tiers are exactly `"small"` and `"large"`. Small: document field extraction, medication verification, alert wording, memory consolidation and translation. Large: companion replies, visit brief, wellness plans, meal-photo analysis.
- Settings (lower-case in `core/config.py`, upper-case in `.env.example`): `AZURE_OPENAI_ENDPOINT`, `AZURE_OPENAI_API_KEY`, `AZURE_OPENAI_API_VERSION`, `AZURE_OPENAI_DEPLOYMENT_SMALL`, `AZURE_OPENAI_DEPLOYMENT_LARGE`, `AZURE_OPENAI_DEPLOYMENT_EMBEDDING`, `AI_DAILY_TOKEN_CAP_PER_USER`.
- Gateway signatures: `chat(tier, messages, *, user_id, feature, response_format=None, images=None, temperature=None, max_tokens=None) -> ChatResult`; `achat(...)` same; `embed(texts, *, user_id, feature) -> list[list[float]]`.
- A usage-write failure is logged and never fails the model call.
- Over the cap raises `AIQuotaExceeded` (HTTP 429). Calls with `user_id=None` are metered as system and never capped.
- Retry once on timeouts and rate-limit responses, then raise `AIUnavailable`. No second provider.
- Django makes no direct model calls.
- Speech (`psychology/voice_service.py`) and `kids/views.py` are NOT migrated in this plan.
- Extraction accuracy must not drop versus the pre-migration evaluation; if it does, move the affected call to the large tier.
- Existing extraction and psychology test suites pass unchanged.
- Commit messages: no `Co-Authored-By` trailer and no Claude attribution (user's global rule overrides any tool reminder).

## Decisions this plan makes where the spec is silent

- `AIUsage.user` is a nullable FK (`SET_NULL`); `NULL` means system. No fake "system user" row.
- Daily cap default is `200000` tokens (prompt + completion); `0` disables the cap. Day boundary is UTC.
- If the usage table or pool is unreachable, the cap check fails open (treated as 0 tokens used) and logs a warning.
- Embedding deployment is `text-embedding-3-small`, so `qdrant_vector_size` becomes `1536`.
- Risk reasoner agent uses the large tier (clinical reasoning); alert wording uses small.
- `AIQuotaExceeded` and `AIUnavailable` become 429/503 through app-level handlers in `main.py`, not per router. Synchronous user-facing paths (extraction, companion reply, nutrition, wellness) must let `AIQuotaExceeded` propagate through their existing broad `except`; background paths (alerts, consolidation, translation, agent reasoning) keep swallowing it and fall back.
- `psychology/voice_service.py` still imports `groq`, so `groq` stays in `requirements.txt` until weeks 7–8.
- The nutrition route currently has no auth. Per-user metering needs a user, so Task 10 adds the same `require_roles("patient", "doctor")` dependency the extraction route uses.

## Review Focus

- Over-cap user on extraction, companion and nutrition gets 429, not an empty extraction, a fallback reply or a 500 (Tasks 5, 7, 10).
- Azure env vars unset: the service still imports and starts; callers with fallbacks degrade as before, wellness/nutrition return 503 (Tasks 2, 9, 10, 11).
- Metering database unreachable (pool is `None`): the model call still succeeds and the cap does not block (Task 3).
- Arabic input reaches Azure unescaped and Arabic embeds return the configured vector size (Tasks 2, 12).
- Old 384-dimension Qdrant collections left behind: retrieval must log a clear error instead of silently using hash-fallback vectors (Task 12).

---

### Task 1: AIUsage table

**Files:**
- Modify: `backend/django_app/monitoring/models.py`
- Create: `backend/django_app/monitoring/migrations/0008_aiusage.py` (generated)

**Interfaces:**
- Produces: table `monitoring_aiusage(id, user_id NULL, feature varchar(60), tier varchar(16), deployment varchar(100), prompt_tokens int, completion_tokens int, created_at timestamptz)` with an index on `(user_id, created_at)`. Task 3 inserts and sums over it with raw SQL.

- [ ] **Step 1: Precondition.** Run `git status --short backend | head -3`. If it shows `?? backend/`, stop and ask the owner to commit `backend/` as a baseline first; otherwise this plan's commits and diffs mean nothing.
- [ ] **Step 2: Add `class AIUsage(models.Model)`** to `monitoring/models.py` matching the table above (`user` = `ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="ai_usage")`, `PositiveIntegerField` token columns, `created_at = DateTimeField(db_index=False)` with no `auto_now_add` because FastAPI inserts raw SQL, `Meta.indexes = [Index(fields=["user", "created_at"])]`).
- [ ] **Step 3: Generate and apply.** In `backend/django_app`: `python manage.py makemigrations monitoring -n aiusage` then `python manage.py migrate`. Expected: `0008_aiusage` created and applied.
- [ ] **Step 4: Verify.** `python manage.py makemigrations --check --dry-run` prints `No changes detected`.
- [ ] **Step 5: Commit** `monitoring/models.py` and the migration: `feat: add AIUsage table for model usage metering`.

---

### Task 2: Gateway core (tiers, chat, achat, embed, errors, retry)

**Files:**
- Create: `backend/fastapi_ai/core/llm.py`
- Modify: `backend/fastapi_ai/core/config.py` (new settings, defaults: version `2024-10-21`, deployments empty, cap `200000`, `qdrant_vector_size` stays 384 until Task 12)
- Modify: `backend/.env.example` (document the seven variables next to the Groq block)
- Test: `backend/fastapi_ai/tests/test_llm_gateway.py`

**Interfaces:**
- Produces in `core/llm.py`:
  - `Tier = Literal["small", "large"]`
  - `@dataclass(frozen=True) class ChatResult: text: str; prompt_tokens: int; completion_tokens: int; deployment: str`
  - `class AIQuotaExceeded(Exception)`, `class AIUnavailable(Exception)`
  - `def is_configured() -> bool` (endpoint, key and small+large deployments all non-empty)
  - `def chat(...) -> ChatResult`, `async def achat(...) -> ChatResult`, `def embed(texts: list[str], *, user_id: int | None, feature: str) -> list[list[float]]`
  - module-level factories `_client()` and `_aclient()` (lazy, cached) that tests patch.
- `images` is `list[str]` of data URIs or URLs, appended as `{"type": "image_url", "image_url": {"url": ...}}` parts to the last user message.

- [ ] **Step 1: Write failing tests** in `test_llm_gateway.py` with `_client` / `_aclient` patched to a `MagicMock` whose `chat.completions.create` returns an object with `.choices[0].message.content` and `.usage.prompt_tokens/.completion_tokens` (`embeddings.create` returns `.data[i].embedding` and `.usage.prompt_tokens`). Tests:
  - `test_small_and_large_map_to_configured_deployments`: `create` receives `model="dep-small"` / `"dep-large"` from settings.
  - `test_images_become_image_url_parts_on_last_user_message`.
  - `test_response_format_temperature_max_tokens_passed_through_only_when_given`.
  - `test_arabic_text_is_passed_unescaped`: message `"مرحبا 3aslema"` reaches `create` unchanged and the result text round-trips.
  - `test_retries_once_on_timeout_then_succeeds` and `test_retries_once_on_rate_limit` (`openai.APITimeoutError`, `openai.RateLimitError` first, success second; `create` called twice).
  - `test_two_failures_raise_ai_unavailable`; `test_non_retryable_error_raises_ai_unavailable_without_retry` (`openai.BadRequestError`, called once).
  - `test_unconfigured_raises_ai_unavailable_without_calling_client`.
  - `test_achat_matches_chat` (via `asyncio.run`, async mock).
  - `test_embed_returns_vectors_in_order`, `test_embed_empty_list_makes_no_call`, `test_embed_batches_at_64_inputs` (130 texts → 3 calls).
- [ ] **Step 2: Run** `python -m pytest tests/test_llm_gateway.py -v` from `backend/fastapi_ai`. Expected: FAIL (module missing).
- [ ] **Step 3: Add the settings and `.env.example` entries** listed above.
- [ ] **Step 4: Implement `core/llm.py`.** One private `_call_with_retry` shared by sync and async paths is not possible across `await`, so write the retry loop once as a small helper per flavor; wrap every other `openai.OpenAIError` into `AIUnavailable`. Client timeout 120 s. No usage/cap logic yet (Task 3 adds it in `chat`, `achat` and `embed`).
- [ ] **Step 5: Run the tests.** Expected: all PASS.
- [ ] **Step 6: Commit** `core/llm.py`, `core/config.py`, `.env.example`, the test: `feat: add Azure OpenAI gateway with tiers and retry`.

---

### Task 3: Usage metering and daily cap

**Files:**
- Modify: `backend/fastapi_ai/core/llm.py`
- Test: `backend/fastapi_ai/tests/test_llm_gateway.py`

**Interfaces:**
- Consumes: Task 1 table; `core.db.get_connection_pool()`; Task 2 `chat`/`achat`/`embed`.
- Produces: `_tokens_today(user_id: int) -> int` and `_record_usage(*, user_id: int | None, feature: str, tier: str, deployment: str, prompt_tokens: int, completion_tokens: int) -> None` (both module-level, patched by tests). Embedding rows use `tier="embedding"`, `completion_tokens=0`.

- [ ] **Step 1: Write failing tests** (patch `_tokens_today` and `_record_usage`):
  - `test_each_call_records_one_usage_row`: after `chat`, `_record_usage` called once with feature, tier, deployment and token counts from the response; same for `embed` and `achat`.
  - `test_over_cap_raises_quota_exceeded_before_calling_client`: `_tokens_today` returns the cap → `AIQuotaExceeded`, client never called, nothing recorded.
  - `test_system_calls_are_never_capped`: `user_id=None` → `_tokens_today` not called; row recorded with `user_id=None`.
  - `test_cap_zero_disables_cap`.
  - `test_record_failure_does_not_fail_the_call`: `_record_usage` raises → result still returned.
  - `test_tokens_today_failure_fails_open`: `_tokens_today` raises → call proceeds.
  - `test_tokens_today_and_record_usage_return_cleanly_when_pool_is_none`: patch `get_connection_pool` to `None`; `_tokens_today(1) == 0`, `_record_usage(...)` returns without error.
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement.** `_tokens_today`: `SELECT COALESCE(SUM(prompt_tokens + completion_tokens), 0) FROM monitoring_aiusage WHERE user_id = %s AND created_at >= %s` with UTC midnight. `_record_usage`: `INSERT ... VALUES (...)` with `created_at = datetime.now(timezone.utc)`, same `pool.connection()` / `conn.commit()` style as `monitoring/services/persistence.py`. Wrap calls inside `chat`/`achat`/`embed` in the try/except behaviors above; `achat` runs both DB helpers via `asyncio.to_thread`.
- [ ] **Step 4: Run** the whole file. Expected: PASS.
- [ ] **Step 5: Real-DB check.** With the dev Postgres up, run a one-off snippet calling `_record_usage(user_id=None, feature="manual", tier="small", deployment="x", prompt_tokens=3, completion_tokens=4)` then `SELECT` the row via `psql`/Django shell. Expected: one row; delete it afterwards.
- [ ] **Step 6: Commit** `feat: meter model usage and enforce daily token cap`.

---

### Task 4: HTTP mapping for gateway errors

**Files:**
- Create: `backend/fastapi_ai/core/llm_http.py`
- Modify: `backend/fastapi_ai/main.py` (call `register_ai_error_handlers(app)` where the app is built)
- Test: `backend/fastapi_ai/tests/test_llm_http.py`

**Interfaces:**
- Consumes: `AIQuotaExceeded`, `AIUnavailable` from `core.llm`.
- Produces: `def register_ai_error_handlers(app: FastAPI) -> None` — `AIQuotaExceeded` → 429 `{"detail": "Daily AI usage limit reached. Try again tomorrow."}`; `AIUnavailable` → 503 `{"detail": "AI service temporarily unavailable."}`.

- [ ] **Step 1: Write failing tests** on a minimal `FastAPI()` with two routes raising each error and `TestClient`: `test_quota_exceeded_returns_429_with_message`, `test_unavailable_returns_503_with_message`.
- [ ] **Step 2: Run** `python -m pytest tests/test_llm_http.py -v`. Expected: FAIL.
- [ ] **Step 3: Implement** the function and register it in `main.py`.
- [ ] **Step 4: Run.** Expected: PASS.
- [ ] **Step 5: Commit** `feat: map AI quota and availability errors to 429/503`.

---

### Task 5: Document extraction through the gateway

**Files:**
- Modify: `backend/fastapi_ai/extraction/services/groq_extract.py`, `extraction/services/orchestrator.py`, `extraction/router.py`
- Test: `backend/fastapi_ai/tests/test_extraction_gateway.py`

**Interfaces:**
- Consumes: `llm.chat`, `llm.is_configured`, `core.patient_access.claim_user_id(claims) -> int`.
- Produces: `run_groq_structured_extract(raw_ocr_text, *, user_id: int | None = None)` and `run_groq_vision_extract(image_bytes, mime_type, *, user_id: int | None = None)` (names kept to avoid churn; both use tier `small`, feature `"extraction"`, `temperature=0`, JSON `response_format`; vision passes the data URI via `images=`); `extract_document_payload(file_bytes, mime_type, *, ocr_backend="auto", user_id: int | None = None)`.

- [ ] **Step 1: Baseline.** With Groq still configured, run `python scripts/run_extraction_evaluation.py` (see `--help` for the sample set) and save its output to `tmp/extraction_eval_baseline.json`. Do this before editing anything.
- [ ] **Step 2: Write failing tests** with `llm.chat` patched:
  - `test_structured_extract_uses_small_tier_and_returns_parsed_payload`: asserts `tier="small"`, `feature="extraction"`, `user_id` forwarded, `temperature=0`.
  - `test_vision_extract_passes_data_uri_in_images`.
  - `test_ai_unavailable_returns_empty_extraction`: `AIUnavailable` → `{"extracted": {}, "field_evidence": {}}` (existing behavior).
  - `test_quota_exceeded_propagates_from_extract_document_payload`: patch OCR/rules so only the LLM step runs; `AIQuotaExceeded` escapes the orchestrator's broad `except`.
  - `test_unconfigured_raises_runtime_error`: `llm.is_configured()` false → `RuntimeError` as today (orchestrator already logs it).
- [ ] **Step 3: Run.** Expected: FAIL.
- [ ] **Step 4: Implement.** Replace the Groq client code with `llm.chat`; delete the `api_key`/`import groq` blocks. In the orchestrator's LLM `try`, add `except AIQuotaExceeded: raise` before the generic handler and pass `user_id` down (including to `verify_and_enrich_medications`, wired in Task 6). The router passes `user_id=claim_user_id(claims)`. The text prompt keeps its 12000-character truncation.
- [ ] **Step 5: Run** the new tests plus `python -m pytest extraction tests -q`. Expected: PASS, no regressions.
- [ ] **Step 6: Commit** `feat: route document extraction through AI gateway`.

---

### Task 6: Medication verification and the Django duplicate

**Files:**
- Modify: `backend/fastapi_ai/extraction/services/medication_verify.py`, `backend/django_app/core/settings.py`, `backend/django_app/documents/services/pipeline.py`
- Delete: `backend/django_app/documents/services/medication_verify.py`, `backend/django_app/documents/tests/test_medication_verify.py`
- Test: `backend/fastapi_ai/tests/test_medication_verify_gateway.py`

**Interfaces:**
- Consumes: `llm.achat`.
- Produces: `groq_tiebreak_medication(*, medication_name, raw_ocr_text, candidates, user_id=None)` and `groq_suggest_ocr_corrections(*, medication_name, raw_ocr_text, user_id=None)` (names kept; tier `small`, features `"medication_tiebreak"` / `"medication_ocr_correction"`); `verify_and_enrich_medications(merged, raw_ocr_text, *, user_id=None)`.

- [ ] **Step 1: Confirm the Django copy is dead.** Run `grep -rn "medication_verify" backend/django_app --include=*.py` and confirm `documents/services/pipeline.py` does not import it (it calls FastAPI over HTTP; confirmed during planning). Record the Django baseline: `python manage.py test documents` from `backend/django_app` and note which tests already fail (`test_pipeline_medications.py` patches names `pipeline.py` does not define, so it is expected to fail before and after; do not fix it here).
- [ ] **Step 2: Write failing tests** with `llm.achat` patched: `test_tiebreak_uses_small_tier_and_parses_json`, `test_suggest_corrections_uses_small_tier_and_parses_json`, `test_user_id_is_forwarded`.
- [ ] **Step 3: Run.** Expected: FAIL.
- [ ] **Step 4: Implement** the two functions on `achat` (no `AsyncGroq`), thread `user_id` through `verify_and_enrich_medications`, and update the orchestrator call from Task 5 to pass it. Existing "tie-break failed" fallback notes stay.
- [ ] **Step 5: Delete the Django duplicate and its test.** In `django_app/core/settings.py` replace `GROQ_MODEL` with `AZURE_OPENAI_DEPLOYMENT_SMALL = os.getenv("AZURE_OPENAI_DEPLOYMENT_SMALL", "")`; in `pipeline.py:250` set `llm_provider` from that setting. `kids/views.py` reads `GROQ_MODEL` via `os.getenv` directly and is untouched.
- [ ] **Step 6: Run** the FastAPI tests, then `python manage.py test documents` and compare to the Step 1 baseline (only the deleted tests disappear).
- [ ] **Step 7: Commit** `feat: medication verification via AI gateway; remove unused Django copy`.

---

### Task 7: Companion replies

**Files:**
- Modify: `backend/fastapi_ai/psychology/llm_therapy.py`, `backend/fastapi_ai/psychology/service.py` (call at ~line 854)
- Test: `backend/fastapi_ai/tests/test_llm_therapy_gateway.py`

**Interfaces:**
- Consumes: `llm.chat`, `llm.is_configured`.
- Produces: `run_therapy_llm(..., user_id: int | None = None)`; tier `large`, feature `"companion"`, `temperature=0.2`, JSON `response_format`. Returns `None` on `AIUnavailable` or unconfigured (as today).

- [ ] **Step 1: Write failing tests** with `llm.chat` patched: `test_uses_large_tier_and_forwards_user_id`, `test_returns_none_when_unconfigured`, `test_returns_none_on_ai_unavailable`, `test_quota_exceeded_propagates`, `test_arabic_user_text_reaches_prompt_unescaped`.
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement.** Replace the Groq block; keep prompt building and JSON parsing untouched. Pass the session's patient id from `service.py`. Then read the code path from the companion HTTP route down to this call and confirm no broad `except` swallows `AIQuotaExceeded`; if one does, add `except AIQuotaExceeded: raise` there.
- [ ] **Step 4: Run** the new tests and `python -m pytest tests -q`. Expected: PASS.
- [ ] **Step 5: Commit** `feat: companion replies via AI gateway`.

---

### Task 8: Memory consolidation and translation

**Files:**
- Modify: `backend/fastapi_ai/psychology/memory_consolidation.py`, `psychology/memory_translate.py`, `psychology/service.py` (`_json_for_longterm_memory`, ~line 945)
- Test: `backend/fastapi_ai/tests/test_memory_llm_gateway.py`

**Interfaces:**
- Consumes: `llm.chat`, `llm.is_configured`.
- Produces: `run_session_consolidation(...)` unchanged signature (uses its `patient_id`); tier `small`, feature `"memory_consolidation"`, `temperature=0.15`, `max_tokens` from `psychology_consolidation_max_tokens` clamped to 512–8192, JSON mode. `groq_translate_patient_text_to_english(text, source_language_hint, *, user_id=None)` and `translate_summary_strings_for_embedding(summary_dict, *, hint, user_id=None)`; tier `small`, feature `"memory_translate"`, `temperature=0.15`, `max_tokens=384`.

- [ ] **Step 1: Write failing tests** with `llm.chat` patched: `test_consolidation_uses_small_tier_and_patient_id`, `test_consolidation_returns_empty_on_ai_unavailable` (returns `([], None, False, None)`), `test_consolidation_returns_empty_when_unconfigured_or_disabled`, `test_translate_returns_none_on_ai_unavailable`, `test_translate_forwards_user_id`.
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement.** Replace Groq code; swallow `AIQuotaExceeded` here (background path) via the existing broad handlers. The `psychology_consolidation_model` setting stops being read (removed in Task 14).
- [ ] **Step 4: Run** new tests and `python -m pytest tests -q`. Expected: PASS (includes `test_memory_architecture.py` unchanged).
- [ ] **Step 5: Commit** `feat: memory consolidation and translation via AI gateway`.

---

### Task 9: Alert wording and agent risk reasoning

**Files:**
- Modify: `backend/fastapi_ai/monitoring/services/alert_generator.py`, `monitoring/services/persistence.py` (~line 473), `agent/agents/risk_reasoner_agent.py`
- Test: `backend/fastapi_ai/tests/test_alert_agent_gateway.py`

**Interfaces:**
- Consumes: `llm.chat`, `llm.achat`.
- Produces: `generate_alert_with_llm(new_tier, previous_tier, fusion_result, *, user_id: int | None = None) -> tuple[str, str] | None` (tier `small`, feature `"alert"`, `temperature=0.3`, `max_tokens=600`, JSON mode; delete `_get_client` and its lock/flags). `risk_reasoner_agent.run(context, trigger)` unchanged signature, uses `achat` tier `large`, feature `"risk_reasoner"`, `user_id=context.patient_id`, `temperature=0.3`, `max_tokens=1024`.

- [ ] **Step 1: Write failing tests** with the gateway patched: `test_alert_returns_title_and_message_from_json`, `test_alert_returns_none_on_ai_unavailable_unconfigured_or_quota` (deterministic-template fallback is preserved), `test_alert_forwards_user_id`, `test_reasoner_uses_large_tier_and_patient_id`, `test_reasoner_falls_back_to_defaults_on_bad_json` (existing behavior: `risk_tier="LOW"`).
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement.** `persistence.py` passes the patient id it already has. For the reasoner, `AIUnavailable`/quota propagate to the orchestrator as any exception does today (check `agent/orchestrator.py` handles agent exceptions; if not, leave behavior as is and note it).
- [ ] **Step 4: Run** new tests and `python -m pytest tests -q`. Expected: PASS.
- [ ] **Step 5: Commit** `feat: alerts and risk reasoner via AI gateway`.

---

### Task 10: Meal-photo analysis

**Files:**
- Modify: `backend/fastapi_ai/nutrition/pipeline_nutrition.py`, `nutrition/router.py`
- Test: `backend/fastapi_ai/tests/test_nutrition_gateway.py`

**Interfaces:**
- Consumes: `llm.chat`, `llm.is_configured`, `core.rbac.require_roles`, `core.patient_access.claim_user_id`.
- Produces: `PipelineNutrition.__init__()` (no `groq_api_key` argument; raises `EnvironmentError` when `not llm.is_configured()`); `identifier_ingredients_groq(image_path, user_id=None)` (large tier, feature `"meal_vision"`, image via `images=[data_uri]`); `analyser_nutrition_groq(dish_name, ingredients_data, profil, user_id=None)` (large, feature `"meal_nutrition"`, `temperature=0.3`, `max_tokens=2048`); `analyser(image_path, profil, return_masks=False, user_id=None)`.

- [ ] **Step 1: Write failing tests** with `llm.chat` patched and `PipelineNutrition` built via `object.__new__` or a patched `is_configured` to avoid loading detectors: `test_ingredient_vision_sends_image_and_uses_large_tier`, `test_nutrition_analysis_uses_large_tier_and_validates_schema`, `test_user_id_forwarded_from_analyser`, `test_init_raises_environment_error_when_unconfigured`, `test_quota_exceeded_propagates_through_route` (route call with the pipeline's method raising `AIQuotaExceeded` re-raises instead of becoming HTTP 500).
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement.** Remove `requests` calls and `call_with_retry` use (the gateway retries); keep the fenced-JSON stripping. Add `claims: dict = Depends(require_roles("patient", "doctor"))` to the route, pass `claim_user_id(claims)`, and add `except (AIQuotaExceeded, AIUnavailable): raise` before the route's generic `except`. The `NUTRITION_YOLO_BACKEND=groq_only` env value keeps its name.
- [ ] **Step 4: Run** new tests. Expected: PASS. Check the frontend meal-photo call still sends the auth cookie (`grep -rn "nutrition/analyse" frontend --include=*.ts --include=*.tsx`); report if it does not.
- [ ] **Step 5: Commit** `feat: meal-photo analysis via AI gateway; authenticate nutrition route`.

---

### Task 11: Wellness plans

**Files:**
- Modify: `backend/fastapi_ai/wellness/weekly_wellness_pipeline.py`, `wellness/router.py`
- Delete: `backend/fastapi_ai/wellness/navy_openai.py`
- Test: `backend/fastapi_ai/tests/test_wellness_gateway.py`

**Interfaces:**
- Consumes: `llm.chat`.
- Produces: `generate_weekly_wellness_plan(req)` unchanged signature; internal `_call(prompt, *, user_id, max_tokens=4000) -> dict` (tier `large`, feature `"wellness_plan"`, `user_id=req.patient_id`, JSON extraction via the existing `_extract_json`). `GET /wellness/health` reports `{"status": "ok", "ai_configured": llm.is_configured()}`.

- [ ] **Step 1: Write failing tests** with `llm.chat` patched: `test_plan_uses_large_tier_and_patient_id`, `test_unconfigured_raises_environment_error` (route returns 503 as today), `test_quota_exceeded_propagates_from_generate`.
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement.** Drop `_get_client`, `OpenAI`, `NAVY_MODEL`, `_summarize_llm_api_error`'s Navy hints; delete `navy_openai.py`. In the router add `except (AIQuotaExceeded, AIUnavailable): raise` ahead of the broad `except Exception`.
- [ ] **Step 4: Run** new tests plus `python -m pytest wellness tests -q` if wellness tests exist. Expected: PASS. Check `grep -rn navy_openai backend` returns nothing.
- [ ] **Step 5: Commit** `feat: wellness plans via AI gateway; remove Navy client`.

---

### Task 12: Multilingual embeddings and Qdrant rebuild

**Files:**
- Modify: `backend/fastapi_ai/psychology/knowledge_ingestion.py`, `psychology/patient_memory.py`, `core/config.py`, `scripts/clear_patient_memory_qdrant.py` (only if it reads removed settings)
- Test: `backend/fastapi_ai/tests/test_embeddings_gateway.py`

**Interfaces:**
- Consumes: `llm.embed`.
- Produces: `KnowledgeIngestion._embed_text(text: str, user_id: int | None = None) -> list[float]` (calls `llm.embed([text], user_id=user_id, feature="kb_embed")[0]`; on `AIUnavailable` falls back to the existing `_fallback_embed_text`). `qdrant_vector_size` default `1536`. Removed: `_init_embedder`, `_embedder`, `_real_embeddings_enabled`, the HF-inference and SentenceTransformer branches, `qdrant_embedding_model`. `PatientMemory._vector(text)` passes the patient id when it has one.

- [ ] **Step 1: Write failing tests** with `llm.embed` patched: `test_embed_text_calls_gateway_and_returns_vector`, `test_arabic_query_returns_vector_of_configured_size` (patched client returns 1536 floats), `test_falls_back_to_hash_vector_when_unavailable`, `test_stale_collection_size_logs_error` (`_collection_vector_size()` returns 384 while settings say 1536 → `search` logs an error at ERROR level via `caplog` instead of silently using fallback).
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement.** Set `self.vector_size = settings.qdrant_vector_size` in `__init__`; add the size-mismatch error log in the search path where `target_dim` is computed. Remove `sentence-transformers` from `requirements.txt` only if `grep -rn sentence_transformers backend --include=*.py` shows no other importer.
- [ ] **Step 4: Run** new tests and `python -m pytest tests -q`. Expected: PASS.
- [ ] **Step 5: Rebuild the stores.** With Azure and Qdrant configured: run `python scripts/clear_patient_memory_qdrant.py` (recreates the memory collection at 1536), then `python scripts/embed_psychology_qdrant.py` (deletes and rebuilds the KB collection). Confirm both collections report size 1536 and the KB point count matches the audit file in `tmp/psychology_embed_audit.json`.
- [ ] **Step 6: Arabic retrieval check.** Ask three Arabic and two Tunisian-Latin questions about diabetes (for example "كيفاش نخفض السكر" and "3andi stress barcha") through the companion KB search and confirm the returned passages are relevant. Record the five queries and the top passage titles in the PR notes.
- [ ] **Step 7: Commit** `feat: Azure multilingual embeddings for companion KB and memory`.

---

### Task 13: OCR languages

**Files:**
- Modify: `backend/fastapi_ai/extraction/services/local_ocr.py`, `core/config.py`, `Dockerfile`
- Test: `backend/fastapi_ai/tests/test_ocr_language.py`

**Interfaces:**
- Produces: `settings.ocr_language` default `"eng+fra+ara"`; `extract_local_ocr_text` and `extract_local_ocr_payload` default their `language` argument to `settings.ocr_language` (today they hardcode `"eng"`; the setting is unused). Azure Document Intelligence stays the default via `ocr_backend="auto"`, which already tries Azure first and falls back to local; no orchestrator change.

- [ ] **Step 1: Write failing test** `test_local_ocr_default_language_comes_from_settings` (patch `pytesseract.image_to_string`, assert `lang="eng+fra+ara"`).
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement** the default change and add `tesseract-ocr tesseract-ocr-fra tesseract-ocr-ara` to the Dockerfile `apt-get install` line (the image installs no Tesseract today).
- [ ] **Step 4: Run.** Expected: PASS. Run `extraction/test_local_ocr_observability.py` to confirm it still passes.
- [ ] **Step 5: Commit** `feat: local OCR fallback reads English, French and Arabic`.

---

### Task 14: Guard test, cleanup and final verification

**Files:**
- Create: `backend/fastapi_ai/tests/test_no_direct_model_calls.py`
- Modify: `backend/fastapi_ai/core/config.py` (remove `groq_model`, `groq_vision_model`, `psychology_consolidation_model` once nothing reads them; keep `groq_api_key` for voice), `backend/.env.example` (mark Groq key as voice-only)

**Interfaces:**
- Consumes: every earlier task.

- [ ] **Step 1: Write the guard test** `test_no_model_sdk_or_endpoint_outside_gateway`: walk `backend/fastapi_ai` and `backend/django_app` `.py` files and assert that `import groq`, `from groq`, `from openai`, `import openai`, `api.groq.com` and `chat/completions` appear only in an allowlist: `core/llm.py`, `psychology/voice_service.py` (speech, replaced weeks 7–8), `django_app/kids/views.py` (flagged off), anything under `evaluation/`, `scripts/` and `tests/`. Each allowlist entry carries a one-line reason.
- [ ] **Step 2: Run.** If it fails, it names a missed call site: migrate it in a follow-up commit within this task.
- [ ] **Step 3: Remove dead settings** and confirm `grep -rn "settings.groq_model\|groq_vision_model\|psychology_consolidation_model" backend` is empty.
- [ ] **Step 4: Full suites.** `python -m pytest -q` in `backend/fastapi_ai` and `python manage.py test` in `backend/django_app`. Compare to the Task 6 Django baseline; no new failures.
- [ ] **Step 5: Extraction evaluation after.** Rerun `python scripts/run_extraction_evaluation.py` and diff against `tmp/extraction_eval_baseline.json`. If any metric drops, switch that call to the large tier and rerun.
- [ ] **Step 6: Manual end-to-end against real Azure deployments**, one per migrated feature: upload a prescription (extraction + medication check), send a companion message in English and in Arabic, end a session (consolidation), trigger a risk-tier change (alert text), submit a meal photo, generate a wellness plan. After each, confirm a row in `monitoring_aiusage` with the expected `feature` and `tier`.
- [ ] **Step 7: Cap check.** Set `AI_DAILY_TOKEN_CAP_PER_USER=1`, make any capped call as a test user, and confirm HTTP 429 with the message from Task 4. Restore the setting.
- [ ] **Step 8: Commit** `chore: guard against direct model calls; drop dead Groq settings`.

---

## Self-review

- **Spec coverage:** 2.3 module, tiers, settings, metering, cap, errors → Tasks 1–4. Embeddings → 12. OCR → 13. Every 2.4 call site: extraction → 5, medication verify + Django duplicate → 6, companion/consolidation/translate → 7–8, embeddings → 12, alerts + risk reasoner → 9, nutrition (two calls) → 10, wellness + `navy_openai.py` deletion → 11, `kids/views.py` left as is → noted in Global Constraints. `groq` removal condition → Decisions (stays, voice_service). Testing section → Tasks 2, 3, 5, 14. Done-when bullets → Task 14 guard test, usage-row checks, cap check, Arabic retrieval (Task 12 step 6).
- **Spec deviations to confirm with the owner:** nullable user FK instead of a system user row; the voice and kids allowlist entries in the "no SDK outside the gateway" check; nutrition route gains auth.
- **Not checked while planning:** `scripts/run_extraction_evaluation.py` arguments and whether the baseline needs a judge key; `agent/orchestrator.py` exception handling; whether the frontend sends credentials on the nutrition call.
