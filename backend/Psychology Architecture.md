# Sanadi AI Platform — Psychology Module
**Architecture and Implementation Guide (code-aligned)**

---

## Executive Summary

**Sanadi (سنَدي)** is Sanadi’s multimodal psychology assistant for diabetic patients.  
It runs in the **`backend/fastapi_ai`** service (FastAPI) with:

- real-time emotion inference (face, speech, text), using Hugging Face Inference where configured or local pipelines,
- deterministic distress fusion and mental-state classification,
- CBT-oriented RAG (dynamic top‑k, hybrid rerank with mental-state topic boost) + LLM response generation (gateway alias `sanadi-large`),
- pgvector episodic memory, optional LLM translation before memory upsert, session-end consolidation into **`semantic_profile_json`** on **`PsychologyProfile`**,
- crisis safety gating and physician-review controls,
- session, trends, crisis, and KB observability endpoints,
- offline evaluation harness (RAGAS + DeepEval; provider keys via env),

This document matches the code under **`backend/fastapi_ai/psychology/`** and Django ORM models in **`backend/django_app/psychology/`** (tables the FastAPI repositories use).

**Router mount:** `main.py` includes the psychology router at **`/psychology/*`** (no extra global prefix).

---

## 1) Runtime Architecture

| Layer | Main pieces |
|---|---|
| Frontend | Psychology dashboard / chat UI (Next.js app under `frontend/`) |
| API | `psychology/router.py` — REST + WebSocket |
| Core | `PsychologyService` in `psychology/service.py`; `create_psychology_service()` wires DB-backed or in-memory stores |
| Knowledge / RAG | `KnowledgeBase` in `psychology/knowledge_ingestion.py` (table `psychology_knowledgechunk`); dynamic `k` via `psychology/kb_retrieval.py` |
| Episodic memory | Table `psychology_patientmemory` (`PgPatientMemoryStore`, durable per patient; in-process store when there is no DB pool); decay + clinical rerank in `psychology/patient_memory.py` |
| Session consolidation | `psychology/memory_consolidation.py` (LLM gateway, alias **`sanadi-small`**). When **`psychology_consolidation_defer`** is true and Postgres is used, consolidation runs after the HTTP response (background) for snappier session end. |
| Persistence | PostgreSQL via `psychology/repositories.py` → Django tables (`psychology_*`); in-memory stores if the pool is unavailable |
| Safety | Crisis probability + triggers + logging + **`physician_review_required`** on profile |
| Voice | `psychology/voice_service.py` — speech-to-text through the LLM gateway (`core.llm.transcribe`, LiteLLM proxy) |

### Request path (chat turn)

```mermaid
flowchart LR
    ui[Frontend Psychology UI] --> api["POST /psychology/message"]
    api --> svc[PsychologyService.handle_message]
    svc --> fusion[Multimodal fusion]
    svc --> kb[KnowledgeBase.search + rerank]
    svc --> llm[run_therapy_llm]
    llm --> schema[JSON validation / fallback]
    svc --> stores[Session / trend / crisis stores]
    stores --> resp[MessageResponse]
```

---

## 2) Input modalities and fallback behavior

The message pipeline accepts optional camera/audio signals and always processes text:

- **`text`** is required in practice, or supplied via **`speech_transcript`** (merged in `MessageRequest`).
- **`face_frame_base64`** optional.
- **`speech_audio_base64`** optional.
- Optional client hints (skip server inference): **`face_emotion`** + **`face_confidence`**, **`speech_emotion`** + **`speech_confidence`**.
- Cached face evidence (recent window) can be reused when the current frame fails or is omitted — see **`PsychologyService._fusion`** in `service.py`; per-frame smoothing is **`smooth_face_frame`** in `psychology/affect/fusion.py`.
- Text-only sessions are fully supported.

Implemented in **`_fusion()`** and **`MessageRequest`** validators in **`psychology/schemas.py`**.

### Voice endpoints (patient session UI)

**`POST /psychology/voice/transcribe`** uses the same RBAC as **`POST /psychology/message`**: roles **`patient`**, **`doctor`** (not **`caregiver`**). **`POST /psychology/voice/speak`** is patient only.

| Endpoint | Role | Description |
|---|---|---|
| **`POST /psychology/voice/transcribe`** | patient, doctor | Multipart field **`audio`**; optional form **`language_hint`** (`en`, `fr`, `ar`, `darija`, `mixed`). Speech-to-text via the **`LLM_MODEL_TRANSCRIBE`** alias (503 when the gateway is not configured; 429 when the caller's daily AI cap is reached). Max size **`psychology_voice_max_upload_bytes`** (default 10 MiB). Returns JSON with **`text`** and optional **`language_guess`** (`VoiceTranscribeResponse`; 422 if no speech detected). |
| **`POST /psychology/voice/speak`** | patient | JSON **`{text, language, voice_gender}`** (`language`: `en`, `fr`, `ar`, `darija`, `mixed`, default `en`; `voice_gender`: `female`, `male`, default `female`). Text-to-speech via the **`LLM_MODEL_SPEECH`** alias (default `sanadi-tts`). One chunk of at most **`psychology_speech_max_chars`** (400) characters; returns **`audio/wav`**. Voices: `Kore` (female avatars), `Puck` (male), set by `psychology_speech_voice_female` / `psychology_speech_voice_male`; the Derja accent is requested through `instructions`, never in the spoken text. 400 empty text, 413 too long, 429 daily AI cap, 503 speech unavailable; needs `voice` consent (403 `consent_required`). The frontend speaks each reply sentence by sentence and caches audio only in browser memory; nothing is stored on the server. |

---

## 3) Emotion + mental state stack

### 3.1 Emotion inference

Settings live in **`core/config.py`**. Remote vs local is governed by **`psychology_emotion_inference_mode`**: **`auto`** | **`inference_api`** | **`local`**.

- **`auto`**: uses HF Inference for embeddings (KB path) and for modalities that have a token and allowed remote path; local fallbacks where not.
- Token resolution: **`psychology_hf_api_token`**, else **`HF_TOKEN`** / **`HUGGINGFACE_HUB_TOKEN`**.
- **`psychology_hf_inference_provider`**: Hub provider routing for the Inference client (default **`auto`**; **`hf-inference`** for legacy proxy if needed).
- **`psychology_hf_inference_timeout_s`**: remote call timeout (default 8s).

| Modality | Implementation notes |
|---|---|
| Face | **`psychology_face_emotion_model`** (default `mo-thecreator/vit-Facial-Expression-Recognition`). Mapped to Sanadi’s five labels by **`map_face_label`** in `psychology/affect/labels.py`. |
| Speech | Local ModelScope / emotion2vec pipeline: **`psychology_speech_emotion_model`** (default `iic/emotion2vec_plus_large`). Optional HF Inference audio classification when **`psychology_speech_emotion_use_hf_inference`** is true — repo **`psychology_speech_emotion_hf_model`** (default `superb/hubert-large-superb-er`). |
| Text | Fast heuristics by default. If **`psychology_text_emotion_use_hf`** forces local **`transformers`**, or Inference is used when token + mode allow: **`psychology_text_emotion_model`**, with optional fallback **`psychology_text_emotion_hf_fallback_model`**. Explicit Inference-only flag: **`psychology_text_emotion_use_hf_inference`** (default false; many Hub models are not on Inference). |
| Embeddings | The LLM gateway alias `sanadi-embedding` through **`core.llm.embed`** (1536 dimensions). **`embedding_dimensions`** (default 1536) must equal the migrated column dimension; a contract test checks it. If the gateway is unavailable, a deterministic hash vector of the same size is used for queries and appends, but re-indexing deliberately aborts instead, so hash vectors never reach the knowledge table. |

### 3.2 Multimodal fusion (distress)

Server-side fusion is **deterministic**: per-modality distress proxies, entropy-based **`gate_weight`**, then blended **`distress_score`** — see **`_fusion()`** in **`service.py`**.

### 3.3 Fusion output schema (illustrative)

```json
{
  "label": "anxious",
  "distress_score": 0.42,
  "confidence": 0.78,
  "stress_level": 4,
  "sentiment_score": -0.4,
  "modalities_used": ["text", "face"]
}
```

### 3.4 Mental state classification

Rule-based (not a separate classifier model):

- **`Crisis`** if **`crisis_detected`**: **`_crisis_trigger`** — single-turn crisis probability **`>= CRISIS_THRESHOLD` (0.75)** or rolling history rule (see **`service.py`**).
- Else trend-adjusted distress: **`adjusted = distress + max(0, trend_slope) * 0.03`** (slope from last 7 **`PsychologyEmotionLog`** points), then thresholds for **`Depressed`**, **`Distressed`**, **`Anxious`**, **`Neutral`**.

---

## 4) Therapy generation (RAG + LLM)

Orchestrated in **`_therapy_reply_multimodal()`**:

1. **`resolve_kb_retrieval_limit()`** from message length + **`MentalState`**, clamped **`psychology_kb_limit_min`** … **`psychology_kb_limit_max`** (defaults 2–8, base **`psychology_kb_default_limit`** 5).
2. **`KnowledgeBase.search(..., mental_state=mental_state)`** — vector recall (one SQL query, cosine distance) (**`psychology_kb_recall_limit`**, default 16), then hybrid rerank including **mental-state preferred `sanadi_topic` boost** (**`psychology_kb_mental_state_topic_boost`**).
3. **`_retrieval_quality`**: **`empty`** if no chunks; **`low_score`** if best hybrid score **< `MIN_RETRIEVAL_SCORE` (0.16)**; else **`ok`**.
4. Prompt build **`llm_therapy.py`**: user text + language + fusion + **`semantic_profile_compact`** + health JSON + up to **5** episodic lines + up to **4** KB snippets.
5. **`run_therapy_llm()`** → the LLM gateway, alias **`settings.llm_model_large`** (default **`sanadi-large`**), **`response_format: json_object`**.
6. Strict JSON validation; template / **`llm_low_context_fallback`** when retrieval is weak.

### LLM choice (production default)

- **Therapy:** **`llm_model_large`** — alias **`sanadi-large`**, resolved by the LiteLLM proxy (JSON mode for structured replies).
- **Consolidation and memory translation:** **`llm_model_small`** — alias **`sanadi-small`**.

### LLM JSON contract (internal)

```json
{
  "reply": "string",
  "technique": "string",
  "recommendation": "string|null",
  "citations": ["chunk_id_or_source"],
  "safety_mode": "normal|low_context|elevated_guard|crisis_guard"
}
```

### External API schema (`POST /psychology/message`)

Same shape as before: **`session_id`**, **`reply`**, **`emotion`**, **`distress_score`**, **`language_detected`**, **`technique_used`**, **`recommendation`**, **`crisis_detected`**, **`mental_state`**, **`fusion`**, **`physician_review_required`**, **`anomaly_flags`**, **`retrieval_quality`** (`ok` \| `low_score` \| `empty`).

---

## 5) Retrieval and knowledge base

### 5.1 Storage

- Postgres tables `psychology_knowledgechunk` (knowledge base, unique by `chunk_key`) and `psychology_patientmemory` (per-patient memory, foreign key to the user with `CASCADE`), both with a `vector(1536)` column and no vector index (exact scan). Owned by Django's `psychology` app; FastAPI uses them through `core/db.py`.
- Chunk payload includes **`source_version`** = **`psychology_kb_source_version`** (default **`"3"`**) — bump and reindex when the corpus changes; search results expose **`kb_freshness`** (`current` \| `stale` \| `unknown`).
- Ingestion: manifest stubs (**`psychology/knowledge_ingestion.py`**) plus **`psychology data/sanadi_knowledge_base.md`** when present (resolved via **`psychology/pdf_kb.py`**: env **`psychology_data_dir`** or repo **`psychology data/`**). Chunking via **`psychology/chunking.py`** (`chunk_sanadi_kb_markdown`, etc.).

### 5.2 Hybrid rerank

Base blend: **`w_vec * vector_score + w_lex * lexical + w_cat * category_norm`** (lexical = token-set overlap; **`category_norm`** from **`_category_priority`**).

Then multipliers on the combined score:

- **`content_kind == manifest_stub`** → × **`psychology_kb_manifest_stub_rerank_multiplier`** (default **0.38**) so real Sanadi chunks beat manifest stubs.
- **`sanadi_topic`** in **preferred topics for current mental state** → × **`psychology_kb_mental_state_topic_boost`** (default **1.25**); topics from **`preferred_sanadi_topics_for_mental_state`** in **`kb_retrieval.py`**.
- Preamble chunks **`SANADI_PREAMBLE`** / **`sanadi_preamble`** → × **`psychology_kb_preamble_rerank_multiplier`** (default **0.82**).

Default weights: vector **0.75**, lexical **0.15**, category **0.10**. Optional JSON override file **`psychology_kb_rerank_config_path`** with keys **`vector`**, **`lexical`**, **`category`**.

Language filter: unless **`psychology_kb_english_only`** is true, search filters by **`language`** (matching language or English) in SQL; `source_version` and `ingested_at` are plain column filters.

### 5.3 Markdown ingestion / reindex

- **`KnowledgeBase.reindex_sources()`** — embeds Sanadi markdown when present; otherwise manifest-only + warning. It embeds everything first, then in one transaction upserts by `chunk_key` and deletes rows no longer present, so re-indexing always replaces the table content and a gateway failure leaves it untouched. The CLI is `backend/fastapi_ai/scripts/embed_psychology_kb.py`.
- **`POST /psychology/knowledge/reindex`** — **doctor** only.

### 5.4 Ops / debug endpoints

| Method | Path | Roles | Notes |
|---|---|---|---|
| GET | **`/psychology/knowledge/search`** | doctor | Query params: **`q`**, **`language`**, **`limit`**, optional **`source_version`**, **`min_ingested_at`** (ISO). |
| GET | **`/psychology/knowledge/sources`** | doctor | Manifest listing |
| POST | **`/psychology/knowledge/reindex`** | doctor | Returns stats + **`kb_ready`** (only means the database pool is available; it does not mean chunks are indexed) |
| GET | **`/psychology/rag/health`** | doctor | **`chunk_count`** (the real indexed-state signal), rerank tunables, latency p50, **`configured_source_version`**, etc. |
| GET | **`/health/psychology`** | *(no auth)* | Lightweight probe: **`postgres_pool`**, **`kb_ready`** booleans (both only mean the pool is available; check **`chunk_count`** on `/psychology/rag/health` for indexed state) |

---

## 6) Safety and crisis controls

- Crisis probability is the higher of multilingual keyword lists (en, fr, ar, Derja in Arabic script and Arabizi) and a `sanadi-small` risk check (new message plus 2 previous, 5 s, single attempt, not capped, falls back to keywords); threshold + history trigger; crisis event persisted; the safe reply is fixed text in en, fr, ar or Derja, chosen by the detected language, or the session language when detection is "en" (its default, e.g. Arabizi) or mixed; recommendation steers to clinician contact.
- Physician gate: blocks new sessions when active (`physician_review_required`). The crisis path sets it; session consolidation sets it through `request_physician_review` (also stamps `physician_review_requested_at` and enqueues `coordination.evaluate`). FastAPI never clears it: a doctor closing the Django case (`PATCH /api/v1/clinical/cases/{id}`) lifts it when the patient has no open case left. Patients with no linked doctor are unlocked in Django admin.

### Runtime anomaly telemetry

**`anomaly_flags`** on **`/psychology/message`** may include retrieval / LLM / safety families (see **`handle_message`** and **`_therapy_reply_multimodal`** in **`service.py`**), e.g. **`retrieval_low_score`**, **`retrieval_empty`**, **`llm_parse_fallback`**, **`fusion_abrupt_jump`**, guard modes, etc.

---

## 7) Session, trends, memory, storage

**`create_psychology_service()`** uses **`core.db.get_connection_pool()`**:

- With pool: **`PsqlSessionStore`**, **`PsqlCrisisStore`**, **`PsqlTrendStore`** → Django-aligned tables (**`PsychologySession`**, **`PsychologyMessage`**, **`PsychologyCrisisEvent`**, **`PsychologyEmotionLog`**, **`PsychologyProfile`**, …).
- Without pool: in-memory stores (dev only).

**Episodic memory:** **`build_memory_store()`** in **`patient_memory.py`**, tuned by **`psychology_memory_*`**. Session turns use **`psychology_memory_search_limit`** (bounded in code between 3 and 12). Optional **English translation** before the memory insert: **`psychology_memory_translate_to_english`** (LLM, `sanadi-small`). Memory is cleared with `scripts/clear_patient_memory.py` (`--patient-id N` or `--all`; needs `--yes` unless `--dry-run`).

**Session end:** **`run_session_consolidation()`** updates **`semantic_profile_json`** and may request physician review (see section 6). **`mem0_enabled`** in config is reserved: when true, consolidation still uses the native LLM path and only logs that Mem0 was requested (**`memory_consolidation.py`**).

### RBAC snapshot (`router.py`)

| Pattern | Roles |
|---|---|
| **`/session/start`**, **`GET /session/{id}`**, **`GET /sessions/history/{patient_id}`**, **`GET /trends/{patient_id}`** | patient, doctor, caregiver — patients may only read **their own** history (see **`_assert_session_history_access`**) |
| **`/message`**, **`/emotion/frame`**, **`/voice/*`**, **`/session/end`**, **`WS /ws/emotion/{patient_id}`** | patient, doctor |
| **`GET /crisis/events`** | doctor, caregiver (**`patient_id`** required) |
| **`/knowledge/*`**, **`GET /rag/health`** | doctor |

WebSocket **`/psychology/ws/emotion/{patient_id}`**: token via query **`token`** or cookie **`access_token`**; **patient** may only subscribe to **own** **`patient_id`**. Per-frame inference **`asyncio.wait_for(..., 2.5s)`**; loop sleep **~0.25s** (~4 fps). Client sends JSON **`{ "frame_base64": "..." }`** per frame.

### Core REST endpoints

- `POST /psychology/session/start`
- `POST /psychology/message`
- `POST /psychology/session/end`
- `GET /psychology/session/{session_id}`
- `GET /psychology/sessions/history/{patient_id}?limit=…` (default 25, max 60)
- `GET /psychology/trends/{patient_id}`
- `GET /psychology/crisis/events?patient_id=…`

---

## 8) API schemas (request examples)

### 8.1 Start session

```json
{
  "patient_id": 123,
  "preferred_language": "en"
}
```

### 8.2 Message

```json
{
  "session_id": "uuid",
  "patient_id": 123,
  "text": "I feel overwhelmed today",
  "face_frame_base64": null,
  "face_emotion": null,
  "face_confidence": null,
  "speech_audio_base64": null,
  "speech_emotion": null,
  "speech_confidence": null,
  "speech_transcript": null
}
```

### 8.3 Emotion frame

```json
{
  "patient_id": 123,
  "frame_base64": "data:image/jpeg;base64,..."
}
```

---

## 9) Evaluation architecture

Package: **`backend/fastapi_ai/psychology/evaluation/`**

- **RAGAS** — retrieval / grounding style metrics
- **DeepEval** — answer quality / safety style scoring
- Keys from **`backend/.env`**; Gemini / OpenAI supported per eval scripts
- Reports under **`backend/fastapi_ai/tmp/sanadi_eval_reports/`**

Entry scripts include **`backend/fastapi_ai/scripts/run_sanadi_evaluation.py`**.

---

## 10) Operational notes

- First run may download local **`transformers`** / ModelScope weights when **`psychology_emotion_inference_mode=local`** or when remote paths fail.
- Changing **`embedding_dimensions`** needs a Django migration for both vector columns and a full re-embed.
- LLM provider rate limits and quotas affect voice and therapy latency.
- The dev database must be a pgvector image (`pgvector/pgvector:pg16`); Supabase needs permission to create the `vector` extension.

---

## 11) Technology stack (snapshot)

| Area | Implementation |
|---|---|
| API | FastAPI; JWT via **`core.security`** / **`core.rbac`** |
| Orchestration | **`PsychologyService`** |
| Therapy LLM | AI gateway, `large` tier (**`LLM_MODEL_LARGE`** alias, default `sanadi-large`) |
| Consolidation LLM | AI gateway, `small` tier (**`LLM_MODEL_SMALL`** alias, default `sanadi-small`) |
| STT | **`LLM_MODEL_TRANSCRIBE`** alias (default `sanadi-transcribe`), routed by the LiteLLM proxy |
| Face / speech / text emotion | HF Inference +/or local pipelines per **`core/config`** |
| Embeddings | AI gateway alias `sanadi-embedding` (1536 dimensions), hash fallback |
| Vector store | PostgreSQL + pgvector (`psychology_knowledgechunk`, `psychology_patientmemory`) |
| Evaluation | RAGAS + DeepEval |

---

*Confidential — Sanadi AI Platform — Psychology module architecture (aligned with current implementation)*
