# LiteLLM Proxy Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Route every LLM-API call (chat, embeddings, speech-to-text) through a LiteLLM proxy so the provider is chosen in `litellm_config.yaml`, not in code.

**Architecture:** A stateless `litellm` Docker service exposes an OpenAI-compatible API. `fastapi_ai/core/llm.py` keeps its retry, daily token cap and `monitoring_aiusage` metering but talks to the proxy through a plain `openai.OpenAI` client using logical aliases (`sanadi-small|large|embedding|transcribe`). Django's kids Groq call and the eval judges use the same proxy.

**Tech Stack:** LiteLLM proxy (Docker), `openai` SDK, pydantic-settings (FastAPI), Django, pytest / Django test runner, PyYAML (already installed in `.venv`).

**Spec:** `docs/superpowers/specs/2026-10-13-litellm-proxy-design.md`

## Global Constraints

- Aliases are exactly: `sanadi-small`, `sanadi-large`, `sanadi-embedding`, `sanadi-transcribe`, `sanadi-groq`.
- App-side env vars are exactly: `LLM_BASE_URL`, `LLM_API_KEY`, `LLM_MODEL_SMALL`, `LLM_MODEL_LARGE`, `LLM_MODEL_EMBEDDING`, `LLM_MODEL_TRANSCRIBE` (FastAPI and Django); `KIDS_MAIN_ASSISTANT_MODEL` (Django, default `sanadi-groq`). Proxy-side: `LITELLM_MASTER_KEY`, `AZURE_OPENAI_ENDPOINT`, `AZURE_OPENAI_API_KEY`, `AZURE_OPENAI_API_VERSION`, `GROQ_API_KEY`.
- In compose, apps get `LLM_BASE_URL=http://litellm:4000/v1`. In local non-Docker dev it is `http://127.0.0.1:4000/v1`.
- Metering, the per-user cap, the DB schema and `monitoring_aiusage` are unchanged. The `deployment` field/column carries the alias.
- Provider credentials live only in the proxy's environment. `litellm_config.yaml` holds no literal secrets (only `os.environ/...`) and is gitignored. **Never read the live `litellm_config.yaml` or `backend/.env`**; only the committed `.example` files.
- Pin the LiteLLM image to an exact stable release tag at least two weeks old. Never `latest`/`main`.
- OCR (Document Intelligence), ElevenLabs TTS, Roboflow and YOLO are out of scope.
- Commit messages carry no Claude attribution. Run FastAPI tests with `cd backend/fastapi_ai && ../../.venv/Scripts/python.exe -m pytest -q`; Django tests with `cd backend/django_app && ../../.venv/Scripts/python.exe manage.py test`.

## Review Focus

- Proxy down (connection refused) must raise `AIUnavailable`, not a raw `openai.APIConnectionError` (Task 1).
- Proxy rejects an unknown alias (404/400) must raise `AIUnavailable` (Task 1).
- `LLM_MODEL_TRANSCRIBE=""` or `LLM_MODEL_EMBEDDING=""` must still disable voice/embedding with `AIUnavailable`, not call the proxy with an empty model (Task 1).
- `LLM_BASE_URL` with a trailing slash must not produce `//chat/completions` in the kids call; with no `LLM_BASE_URL` or key the kids call returns `("", model)` so the canned fallback reply is used, not an exception (Task 4).
- `litellm_config.yaml.example` must never contain a literal credential (only `os.environ/...`) (Task 2).

---

### Task 1: FastAPI gateway talks to the proxy

**Files:**
- Modify: `backend/fastapi_ai/core/config.py:28-36`, `backend/fastapi_ai/core/llm.py`, `backend/fastapi_ai/core/llm_judge.py`
- Modify tests: `tests/test_llm_gateway.py`, `tests/test_llm_judge.py`, `tests/test_eval_harness_judges.py`, `tests/test_crisis_over_cap.py`, `tests/test_voice_stt.py` (all under `backend/fastapi_ai/`)

**Interfaces:**
- Produces (`core.config.settings`): `llm_base_url: str = ""`, `llm_api_key: str = ""`, `llm_model_small: str = "sanadi-small"`, `llm_model_large: str = "sanadi-large"`, `llm_model_embedding: str = "sanadi-embedding"`, `llm_model_transcribe: str = "sanadi-transcribe"`. All `azure_openai_*` fields are removed.
- Produces (`core.llm`): same public API as today (`chat`, `achat`, `embed`, `transcribe`, `is_configured() -> bool`, `ChatResult`, `AIUnavailable`, `AIQuotaExceeded`). `ChatResult.deployment` now holds the model alias. `_client() -> openai.OpenAI`.
- Produces (`core.llm_judge`): `deepeval_judge()`, `langchain_judge()`, `judge_configured()` unchanged in signature; `get_model_name()` returns `f"gateway:{settings.llm_model_large}"`.

- [ ] **Step 1: Update the tests to the new settings and add the failing ones**
  - In every listed test file, replace monkeypatches of `azure_openai_endpoint` → `llm_base_url`, `azure_openai_api_key` → `llm_api_key`, `azure_openai_deployment_{small,large,embedding,transcribe}` → `llm_model_{small,large,embedding,transcribe}`. Keep the test values (`"dep-small"` etc.) so the existing assertions still read naturally; in `test_llm_judge.py` / `test_eval_harness_judges.py` change `"azure:dep-large"` to `"gateway:dep-large"`. Rename `test_route_is_503_when_azure_is_not_configured` → `..._when_the_gateway_is_not_configured`.
  - Add to `tests/test_llm_gateway.py`:
    - `test_proxy_unreachable_raises_ai_unavailable`: `client.chat.completions.create.side_effect = openai.APIConnectionError(request=httpx.Request("POST", "http://litellm:4000"))`; `_chat()` raises `llm.AIUnavailable`; `create.call_count == 1` (not retried).
    - `test_unknown_alias_raises_ai_unavailable`: side_effect `_status_error(openai.NotFoundError, 404)`; `_chat()` raises `llm.AIUnavailable`.
    - `test_client_is_a_plain_openai_client_on_the_proxy`: monkeypatch `llm._c = None`, set `llm_base_url="http://litellm:4000/v1"`, `llm_api_key="mk"`; assert `type(llm._client())` is `openai.OpenAI` (not `AzureOpenAI`) and `str(llm._client().base_url).rstrip("/") == "http://litellm:4000/v1"`; reset `llm._c = None` afterwards.
- [ ] **Step 2: Run to verify failure**
  Run: `cd backend/fastapi_ai && ../../.venv/Scripts/python.exe -m pytest tests/test_llm_gateway.py tests/test_llm_judge.py tests/test_eval_harness_judges.py tests/test_crisis_over_cap.py tests/test_voice_stt.py -q`
  Expected: failures/errors (unknown `llm_*` settings).
- [ ] **Step 3: Implement the settings and gateway**
  - `core/config.py`: replace the Azure block (lines 28-36) with the six `llm_*` fields above and a one-line comment that `llm_model_*` are LiteLLM aliases and an empty value disables that capability. Update the `qdrant_vector_size` comment to say "embedding model output".
  - `core/llm.py`: module docstring → "LLM gateway (LiteLLM proxy)". `_c: openai.OpenAI | None`. `_client_kwargs()` → `base_url=settings.llm_base_url, api_key=settings.llm_api_key, timeout=_TIMEOUT_S, max_retries=0`; `_client()` builds `openai.OpenAI`. `is_configured()` = `bool(llm_base_url and llm_api_key and llm_model_small and llm_model_large)`. Model lookups use `settings.llm_model_*`. Messages/logs say "LLM gateway" instead of "Azure OpenAI". Retry set, cap, metering and `transcribe` token handling stay as they are.
  - `core/llm_judge.py`: `load_model()` returns `settings.llm_model_large`; `get_model_name()` per Interfaces; `langchain_judge()` returns `langchain_openai.ChatOpenAI(base_url=settings.llm_base_url, api_key=settings.llm_api_key, model=settings.llm_model_large, temperature=0.0)`. Update its docstring (no "Azure"); keep the "calls are not metered" note.
- [ ] **Step 4: Run to verify pass**
  Run: the Step 2 command, then the full FastAPI suite (`-q`).
  Expected: all PASS (remaining failures, if any, are other test files monkeypatching removed `azure_*` settings: `grep -rn "azure_openai" tests` and fix the same way).
- [ ] **Step 5: Commit**
  `git add backend/fastapi_ai && git commit -m "feat: FastAPI LLM gateway calls the LiteLLM proxy by alias"`

---

### Task 2: Proxy service, config example, secrets hygiene

**Files:**
- Create: `litellm_config.yaml.example`, `backend/fastapi_ai/tests/test_litellm_config.py`
- Modify: `.gitignore`, `docker-compose.yml`, `docker-compose.prod.yml`, `deploy/3-start.sh`, `backend/.env.example`, `docs/superpowers/specs/2026-10-13-litellm-proxy-design.md`

**Interfaces:**
- Consumes: Task 1 `settings.llm_model_*` defaults.
- Produces: compose service `litellm` (port 4000, OpenAI-compatible); the five aliases in the example config.

- [ ] **Step 1: Write the failing tests** in `tests/test_litellm_config.py` (repo root = `Path(__file__).resolve().parents[3]`):
  - `test_example_defines_every_alias_the_code_uses`: parse `litellm_config.yaml.example` with `yaml.safe_load`; the set of `model_name`s ⊇ `{settings.llm_model_small, ..._large, ..._embedding, ..._transcribe, "sanadi-groq"}`.
  - `test_example_has_no_literal_credentials`: every `api_key`, `master_key` in the parsed file (walk `model_list[*].litellm_params` and `general_settings`) starts with `os.environ/`.
  - `test_live_config_is_gitignored`: `"litellm_config.yaml"` is a line in `.gitignore`.
  - `test_compose_files_define_a_pinned_litellm_service`: both compose files parse, have `services.litellm`, whose `image` contains `litellm` and does not end in `:latest` or `:main`/have no tag; `django_app` and `fastapi_ai` have `environment.LLM_BASE_URL == "http://litellm:4000/v1"`.
- [ ] **Step 2: Run to verify failure**
  Run: `cd backend/fastapi_ai && ../../.venv/Scripts/python.exe -m pytest tests/test_litellm_config.py -q` → FAIL (files missing).
- [ ] **Step 3: Implement**
  - `litellm_config.yaml.example`: `model_list` with the five aliases. Azure entries: `model: azure/<your-deployment-name>` (placeholder, edited by the owner), `api_base: os.environ/AZURE_OPENAI_ENDPOINT`, `api_key: os.environ/AZURE_OPENAI_API_KEY`, `api_version: os.environ/AZURE_OPENAI_API_VERSION`. `sanadi-groq`: `model: groq/llama-3.3-70b-versatile`, `api_key: os.environ/GROQ_API_KEY`. `general_settings.master_key: os.environ/LITELLM_MASTER_KEY`; `litellm_settings.drop_params: true`. Header comment: copy to `litellm_config.yaml`, edit deployment names, this is the only place provider/model names live.
  - `.gitignore`: add line `litellm_config.yaml`.
  - `docker-compose.yml`: add service `litellm` (pinned image tag chosen per Global Constraints, `container_name: sanadi-litellm`, `restart: unless-stopped`, `command: ["--config", "/app/config.yaml", "--port", "4000"]`, `volumes: ./litellm_config.yaml:/app/config.yaml:ro`, `env_file: ./backend/.env`, `ports: "4000:4000"`). Add `LLM_BASE_URL: http://litellm:4000/v1` to `django_app.environment` and `fastapi_ai.environment`, and `litellm` to both `depends_on`.
  - `docker-compose.prod.yml`: same service with no `ports` (compose network only); same `environment`/`depends_on` additions.
  - `deploy/3-start.sh`: add `scp litellm_config.yaml azureuser@"$VM_IP":~/sanadi/litellm_config.yaml` next to the other `scp` lines.
  - `backend/.env.example`: add a `# --- LiteLLM proxy ---` block with `LITELLM_MASTER_KEY=`, `LLM_BASE_URL=http://127.0.0.1:4000/v1` (comment: Docker overrides it), `LLM_API_KEY=` (comment: must equal `LITELLM_MASTER_KEY`), and optional commented `LLM_MODEL_*` overrides. Retitle the Azure block "consumed by the proxy only" and remove `AZURE_OPENAI_DEPLOYMENT_*` (deployment names now live in `litellm_config.yaml`). Retitle the Groq block likewise and remove `GROQ_MODEL`. Keep the non-reasoning-model note, reworded to point at the config.
  - Spec: in the alias table and component 2, replace `azure/<AZURE_OPENAI_DEPLOYMENT_*>` with "`azure/<deployment name>` written in `litellm_config.yaml`; endpoint, key and api version come from env".
- [ ] **Step 4: Run to verify pass**
  Run: Step 2 command → PASS. Then `docker compose -f docker-compose.yml config -q` and `docker compose -f docker-compose.prod.yml config -q` → exit 0 (skip and say so if Docker is unavailable).
- [ ] **Step 5: Commit**
  `git add litellm_config.yaml.example .gitignore docker-compose.yml docker-compose.prod.yml deploy/3-start.sh backend/.env.example backend/fastapi_ai/tests/test_litellm_config.py docs/superpowers/specs/2026-10-13-litellm-proxy-design.md && git commit -m "feat: LiteLLM proxy service, config example, gitignore live config"`
  Do **not** `git add` the live `litellm_config.yaml`; it must show as ignored afterwards (`git status --short` clean of it).

---

### Task 3: Django settings and document pipeline label

**Files:**
- Modify: `backend/django_app/core/settings.py:119`, `backend/django_app/documents/services/pipeline.py:257`
- Test: `backend/django_app/documents/test_llm_label.py` (create)

**Interfaces:**
- Produces (`django.conf.settings`): `LLM_BASE_URL: str` (stripped, no trailing `/`), `LLM_API_KEY: str`, `LLM_MODEL_SMALL: str` (default `"sanadi-small"`). `AZURE_OPENAI_DEPLOYMENT_SMALL` is removed.

- [ ] **Step 1: Write the failing test** `test_llm_label.py` (Django `SimpleTestCase`), asserting: `settings.LLM_MODEL_SMALL == "sanadi-small"` by default; `core.settings._clean_url(" http://x/v1/ ") == "http://x/v1"` and `_clean_url(None) == ""`; `not hasattr(settings, "AZURE_OPENAI_DEPLOYMENT_SMALL")`.
- [ ] **Step 2: Run to verify failure**
  Run: `cd backend/django_app && ../../.venv/Scripts/python.exe manage.py test documents.test_llm_label` → FAIL.
- [ ] **Step 3: Implement** in `core/settings.py`: `_clean_url(value: str | None) -> str` (strip + `rstrip("/")`), `LLM_BASE_URL = _clean_url(os.getenv("LLM_BASE_URL"))`, `LLM_API_KEY = os.getenv("LLM_API_KEY", "").strip()`, `LLM_MODEL_SMALL = os.getenv("LLM_MODEL_SMALL", "sanadi-small")`; delete the `AZURE_OPENAI_DEPLOYMENT_SMALL` line. In `pipeline.py:257` use `getattr(settings, "LLM_MODEL_SMALL", "")`.
- [ ] **Step 4: Run to verify pass**
  Run: Step 2 command, then the full Django suite → PASS.
- [ ] **Step 5: Commit**
  `git add backend/django_app && git commit -m "feat: Django reads LLM proxy settings; document pipeline records the model alias"`

---

### Task 4: Kids chat goes through the proxy

**Files:**
- Modify: `backend/django_app/kids/views.py:410-455` (`_kids_llm_model`, `_call_groq_chat`) and its three call sites at ~1054-1057 and ~1201-1226
- Test: `backend/django_app/kids/test_llm_proxy.py` (create)

**Interfaces:**
- Consumes: Task 3 `settings.LLM_BASE_URL`, `settings.LLM_API_KEY`.
- Produces: `_kids_llm_model() -> str` (`KIDS_MAIN_ASSISTANT_MODEL` or `"sanadi-groq"`); `_call_kids_llm(messages: list[dict[str, str]], max_tokens: int = 220) -> tuple[str, str]` returning `(text, model)`, or `("", model)` when base URL or key is unset. `_call_groq_chat` is renamed to `_call_kids_llm` everywhere.

- [ ] **Step 1: Write the failing tests** (`SimpleTestCase`, `mock.patch("kids.views.httpx.Client")`, `override_settings`):
  - `test_posts_to_the_proxy_with_the_alias`: `LLM_BASE_URL="http://litellm:4000/v1/"`, `LLM_API_KEY="mk"`; mocked response JSON `{"choices":[{"message":{"content":" hi "}}]}`; result `("hi", "sanadi-groq")`; the POST URL is exactly `http://litellm:4000/v1/chat/completions` (no `//`), `Authorization` is `Bearer mk`, body `model == "sanadi-groq"`.
  - `test_unconfigured_returns_empty_text_without_a_request`: empty URL or empty key → `("", "sanadi-groq")` and the mocked client is never constructed.
  - `test_kids_model_env_override`: `KIDS_MAIN_ASSISTANT_MODEL=custom-alias` → `_kids_llm_model() == "custom-alias"`.
  - `test_http_error_propagates`: mocked response whose `raise_for_status` raises `httpx.HTTPStatusError` → the call raises it (callers already catch).
- [ ] **Step 2: Run to verify failure**
  Run: `cd backend/django_app && ../../.venv/Scripts/python.exe manage.py test kids.test_llm_proxy` → FAIL.
- [ ] **Step 3: Implement** `_kids_llm_model` and `_call_kids_llm` per Interfaces: POST `f"{settings.LLM_BASE_URL}/chat/completions"` with the existing timeout (45 s), temperature 0.55 and `max_tokens`; **delete** the retry-on-4xx fallback to `llama-3.3-70b-versatile` (the alias makes it meaningless); keep the response parsing. Rename the three call sites and the local variable names (`provider = "groq"` strings stay unchanged since they are stored labels; check with `grep -n 'provider = "groq"'` and leave them).
- [ ] **Step 4: Run to verify pass**
  Run: Step 2 command, then the full Django suite → PASS.
- [ ] **Step 5: Commit**
  `git add backend/django_app/kids && git commit -m "feat: kids chat calls the LiteLLM proxy instead of Groq directly"`

---

### Task 5: Sweep leftovers, tighten the guard, docs, final verification

**Files:**
- Modify: `backend/fastapi_ai/tests/test_no_direct_model_calls.py`, `backend/fastapi_ai/nutrition/pipeline_nutrition.py:146-147`, `backend/fastapi_ai/psychology/evaluation/run_deepeval_eval.py:53`, `backend/fastapi_ai/psychology/evaluation/run_ragas_eval.py:209`, `backend/fastapi_ai/scripts/embed_psychology_qdrant.py:193`, and the docs listed in Step 3.

- [ ] **Step 1: Extend the guard (failing test first)** in `tests/test_no_direct_model_calls.py`: add `azure_openai|AZURE_OPENAI|AzureOpenAI|AzureChatOpenAI` to `FORBIDDEN`, drop `django_app/kids/views.py` from `ALLOWLIST` (kids now uses `chat/completions` against the proxy: keep the `chat/completions` allowance by allowlisting that path with reason "talks to the LiteLLM proxy over HTTP"; do not allowlist it for Azure/Groq). Add `test_guard_flags_an_azure_reference`: writes `AZURE_OPENAI_ENDPOINT` to `svc/bad.py` and expects one violation.
- [ ] **Step 2: Run to verify failure**
  Run: `cd backend/fastapi_ai && ../../.venv/Scripts/python.exe -m pytest tests/test_no_direct_model_calls.py -q` → real violations listed (the four messages above).
- [ ] **Step 3: Fix the violations and docs.** Reword the four messages to name the gateway ("LLM gateway is not configured. Set LLM_BASE_URL and LLM_API_KEY, and run the LiteLLM proxy (docker compose up litellm)."). Then `grep -rln "Azure OpenAI\|AZURE_OPENAI" backend --include=*.md` (ignore `docs/superpowers/`, which is historical) and update the matches (`backend/fastapi_ai/agent/agent_architecture.md`, `backend/fastapi_ai/extraction/evaluation/README.md`, `backend/fastapi_ai/psychology/evaluation/README.md`, `backend/fastapi_ai/wellness/Weekly Wellness Plan Architecture.md`, `backend/Psychology Architecture.md`) to describe the LiteLLM gateway and aliases. Add a short "LLM proxy" section to `backend/README.md` (how to copy the example config, start `docker compose up litellm`, swap provider by editing it, and that `LLM_API_KEY` must equal `LITELLM_MASTER_KEY`).
- [ ] **Step 4: Run to verify pass**
  Run the full FastAPI suite and the full Django suite → all PASS. Run `git grep -n -i "azure_openai\|AzureOpenAI" -- "*.py" ":!docs"` → no output except tests that assert absence.
- [ ] **Step 5: Commit**
  `git add -A backend docs && git commit -m "chore: remove remaining direct-provider references; guard against them; document the proxy"` (confirm `git status` shows no `litellm_config.yaml` or `.env` staged first).

---

## Owner checklist (needs live Azure; the agent cannot do this)

1. Copy `litellm_config.yaml.example` to `litellm_config.yaml`; set the real Azure deployment names in it (or fold them into your existing live file, replacing the `openai/gpt-5-mini` entry with `azure/<deployment>`).
2. Create `backend/litellm.env` from `backend/litellm.env.example`: provider keys (`AZURE_OPENAI_*`, `GROQ_API_KEY` if kids is enabled) and `LITELLM_MASTER_KEY` live ONLY there. Put the same master key in `backend/.env` as `LLM_API_KEY`.
3. `docker compose up -d litellm`, then one chat, one embedding and one transcription via the app. Confirm embedding `dimensions=1536` is honoured and a `monitoring_aiusage` row appears with the alias in `deployment`.
4. If `small`/`large` are gpt-5 or o-series deployments, confirm `max_tokens`/`temperature` are accepted through the proxy (`drop_params: true` is set); the old `.env.example` warned these deployments return 400 when called directly.

## Self-review

- **Spec coverage:** proxy service/compose/prod/gitignore/example (T2); settings + `llm.py` + judge (T1); kids (T4); pipeline label + Django settings (T3); env/docs (T2, T5); tests incl. alias, gitignore, secrets (T2); guard (T5); smoke test (owner checklist). Spec deviation: deployment names live in the YAML, not env (LiteLLM does not interpolate env inside `model:`); spec amended in T2.
- **Type consistency:** `settings.llm_model_*` (FastAPI), `settings.LLM_*` (Django), `_call_kids_llm`, `_clean_url` are used with the same names in every task that mentions them.
- **Not verified:** whether `os.environ/` is honoured for `api_version` in the installed LiteLLM release (the owner checklist step 3 would show it); pick the pinned tag after checking its release notes.
