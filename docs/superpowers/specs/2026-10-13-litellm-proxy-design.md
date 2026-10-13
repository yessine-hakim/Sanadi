# LiteLLM proxy for all LLM-API calls

Date: 2026-10-13 · Status: draft for review

## Goal

Every model call (chat, embeddings, speech-to-text) goes through a LiteLLM proxy. Application code knows only
logical model aliases. Changing provider (Azure today, others later) is an edit to `litellm_config.yaml`, not to code.

**Success criteria**
- No application code or app-level setting references Azure/Groq endpoints, keys, or deployment names.
- Swapping a provider = edit `litellm_config.yaml` + the proxy's env, restart the proxy. No app rebuild.
- Per-user daily token cap and `monitoring_aiusage` metering behave exactly as today.

## Scope

In: FastAPI gateway (`core/llm.py`: chat, achat, embed, transcribe), the RAGAS/DeepEval judges
(`core/llm_judge.py`), Django kids Groq call (`kids/views.py`), Django `documents/pipeline.py` provider label.

Out: Azure Document Intelligence (OCR), ElevenLabs TTS, Roboflow, YOLO. Not LLM-API-shaped; LiteLLM is a poor fit.
Also out: LiteLLM virtual keys / budgets / spend tracking (metering stays in the app; the proxy is stateless, no DB).

## Architecture

```
django_app ──┐                      ┌─> Azure OpenAI (small, large, embedding, transcribe)
fastapi_ai ──┼─> litellm proxy ─────┤
eval judges ─┘   (OpenAI-compatible)└─> Groq (kids)  /  any future provider
```

Apps hold only `LLM_BASE_URL` + `LLM_API_KEY` (the proxy master key). Provider credentials exist only in the
proxy's environment.

## Components

### 1. Proxy service
- New `litellm` service in `docker-compose.yml` and `docker-compose.prod.yml`: image `ghcr.io/berriai/litellm`
  pinned to an exact version, `--config /app/config.yaml --port 4000`, config mounted read-only from
  `./litellm_config.yaml`, `env_file: ./backend/.env`. Published to the host in dev only; in prod reachable on the
  compose network only. `django_app` and `fastapi_ai` get `depends_on: litellm`.
- Commit `litellm_config.yaml.example`. The live `litellm_config.yaml` is added to `.gitignore` (it is currently
  untracked **and not ignored**, despite its header comment claiming otherwise).

### 2. Model aliases (`litellm_config.yaml.example`)
| alias | maps to |
|---|---|
| `sanadi-small` | `azure/<deployment name>` (written in `litellm_config.yaml`) |
| `sanadi-large` | `azure/<deployment name>` (written in `litellm_config.yaml`) |
| `sanadi-embedding` | `azure/<deployment name>` (written in `litellm_config.yaml`) |
| `sanadi-transcribe` | `azure/<deployment name>` (written in `litellm_config.yaml`) |
| `sanadi-groq` | `groq/<model>` (kids) |

Azure entries take endpoint, key and api version from env (`os.environ/...`). This fixes the existing local entry,
which uses `openai/gpt-5-mini` against an Azure endpoint. `general_settings.master_key` from env;
`litellm_settings.drop_params: true` kept.

### 3. FastAPI `core/config.py` and `core/llm.py`
- Replace `azure_openai_*` settings with `llm_base_url`, `llm_api_key`, `llm_model_small|large|embedding|transcribe`
  (defaults = the aliases above).
- `_client()` returns `openai.OpenAI(base_url=..., api_key=..., timeout=120, max_retries=0)`.
- `is_configured()` = base URL and key set. Messages read "LLM gateway", not "Azure OpenAI".
- Retry, `_RETRYABLE`, `_check_cap`, `_meter`, tier logic unchanged: the proxy returns OpenAI-shaped errors. A dead
  proxy raises `APIConnectionError` (an `OpenAIError`), which already maps to `AIUnavailable`.
- `ChatResult.deployment` and the `monitoring_aiusage.deployment` column now carry the alias. No migration.
- `embed` keeps `dimensions=settings.qdrant_vector_size`; `transcribe` keeps the Whisper call shape.

### 4. Other callers
- `core/llm_judge.py`: `langchain_judge` uses `ChatOpenAI(base_url=proxy, model=large alias)`; drops the direct Azure
  call. DeepEval judge already goes through `llm.chat`.
- `kids/views.py` `_call_groq_chat`: POST to `{LLM_BASE_URL}/chat/completions` with model `sanadi-groq` and the proxy
  key instead of `api.groq.com`. Behind the same flag as today.
- `documents/pipeline.py`: `llm_provider_used` records the small alias instead of the Azure deployment setting.
- `backend/django_app/core/settings.py`: add `LLM_BASE_URL`, `LLM_API_KEY`; drop `AZURE_OPENAI_DEPLOYMENT_SMALL`.

### 5. Env and docs
- `backend/.env.example`: add `LLM_BASE_URL`, `LLM_API_KEY`, `LITELLM_MASTER_KEY`; mark the Azure/Groq vars as
  consumed by the proxy only. Update the architecture docs and eval READMEs that mention Azure directly.
- The shared `backend/.env` is read by the proxy and both apps, so the apps still *could* see provider keys. The
  code just never uses them.

## Error handling
Unchanged contract: `AIUnavailable` on proxy down / provider failure after one retry, `AIQuotaExceeded` on cap.
Proxy 429s from the provider surface as `RateLimitError` and take the existing retry path.

## Testing
- Update `tests/test_llm_gateway.py` and the guard/judge tests for the new client and settings (they currently
  monkeypatch `azure_openai_deployment_*`).
- New test: every alias referenced in code (settings defaults + kids) exists in `litellm_config.yaml.example`.
- New test: `.gitignore` lists `litellm_config.yaml`.
- Manual smoke test (needs live Azure, owner runs): `docker compose up litellm`, then one chat, one embed, one
  transcribe through the proxy.

## Risks / open verification
- Azure embedding `dimensions` and Whisper transcription pass-through via LiteLLM are verified only by the smoke test.
- Existing `monitoring_aiusage.deployment` rows hold Azure deployment names; new rows hold aliases (cosmetic).
- Rolling back = revert the commit; Azure env vars stay in `.env`, so no secrets move.
- Pin the LiteLLM image: unpinned proxy images are a supply-chain and breaking-change risk.
