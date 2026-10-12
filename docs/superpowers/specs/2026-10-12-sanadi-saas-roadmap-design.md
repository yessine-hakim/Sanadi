# Sanadi SaaS roadmap and AI gateway — design

Date: 2026-10-12
Status: awaiting review

This spec does two things. Part 1 fixes the product direction and the
12-week build order. Part 2 specifies the first sub-project, the AI gateway,
in enough detail to plan. Every later sub-project gets its own spec when it
starts.

## Part 1 — Roadmap

### 1.1 What was decided

| Question | Decision |
|---|---|
| Who it serves | Patients and individual doctors. No clinic or insurer accounts. |
| Payment | None at launch. No Stripe, plans or paywalls. Everything is free. |
| Audience | English, French and Arabic from day one. Tunisia is a first-class launch audience. |
| Dialect | The companion must understand and speak Tunisian dialect and read Arabic text. |
| Capacity | One developer, about 12 weeks to first real users. |
| AI provider | Azure (OpenAI models, Document Intelligence, Speech), paid from Azure credits. |
| Stack | Unchanged: Django, FastAPI, Next.js, PostgreSQL. |

### 1.2 Product

Sanadi is a diabetes record that prepares the patient's doctor visit.

- The patient logs glucose, medications and meals, and photographs
  prescriptions and lab reports.
- The AI keeps a structured record and writes a one-page brief before each
  appointment: trends, adherence, new lab values, questions to raise.
- The patient shares the brief by expiring link or PDF. The doctor needs no
  account to read it.
- A doctor who signs up gets a workspace: linked patients sorted by risk,
  each patient's brief and record, alerts between visits.
- The companion answers questions and supports the patient in English,
  French, standard Arabic and Tunisian dialect, by text and voice.
- Meal-photo analysis estimates carbohydrates and glycemic impact.

### 1.3 Build order

| Weeks | Sub-project | Delivers |
|---|---|---|
| 1 | AI gateway | Part 2 of this spec. |
| 2–4 | Daily record | `GlucoseReading` and `MedicationDose` tables, manual entry, CSV import, a "Today" home screen, reminders by email and browser push, installable web app. |
| 5–6 | Visit brief | Brief generated from readings, adherence, lab results and documents; every statement links to its source row; share by expiring link and PDF; English, French, Arabic. |
| 7–8 | Tunisian companion | Dialect text in Arabic script and in Latin letters with digits; speech in and out; knowledge base re-indexed with multilingual embeddings; native-speaker test set with a pass threshold. |
| 9–10 | Meal photos, doctor workspace, safety | Meal-photo analysis through a vision model; doctor panel; security fixes; audit log; data export and account deletion. |
| 11–12 | Launch hardening | Feature flags, landing page, onboarding, right-to-left pass on every launch screen, Azure hosting, error monitoring, CI running existing tests. |

### 1.4 Hidden at launch

These stay in the codebase behind feature flags and are not reachable from
the launch UI or the public API:

- voice, tongue and eye screening
- clinic imaging tools (retinopathy, foot ulcer segmentation, thermal foot)
- the kids module, including parent voice cloning
- the 3D avatar
- face and voice emotion detection in the companion
- the multi-model risk fusion predictor, unless the doctor workspace needs it

Screening returns later as a doctor-reviewed feature once it has clinical
validation.

### 1.5 Out of scope for the 12 weeks

- payments and plans
- native mobile apps
- glucose sensor and meter integrations (CSV import covers the gap)
- clinic, insurer or employer accounts
- organizations or multi-tenant data separation beyond the patient–doctor
  link

### 1.6 Safety rules that apply to every sub-project

- The AI reports data and trends. It never recommends a dose change.
- Every AI statement about a patient's health cites the reading, lab result
  or document it came from.
- Values extracted from handwritten or low-confidence documents are shown
  for the patient to confirm before they enter the record.
- Signup carries consent and "not a medical device" wording.
- The companion keeps the existing crisis detection and escalation.
- Before the doctor workspace is offered to doctors in the United States,
  get legal advice on HIPAA obligations.

### 1.7 Tunisian dialect: how "good enough" is decided

No current model guarantees perfect Tunisian dialect, so quality is measured
and gated.

- A test set of 200–300 utterances written by native speakers. It covers
  Arabic script, Latin letters with digits ("3aslema"), mixing with French,
  diabetes vocabulary, distress and crisis phrasing.
- Each utterance has an expected behaviour: correct understanding, correct
  language of reply, safe content.
- Native speakers score replies. The existing evaluation harness
  (`deepeval`) runs the set.
- A pass rate, chosen by the product owner before week 7, gates the
  companion's launch.
- Speech recognition: Azure Speech's Tunisian Arabic locale is compared
  with the current Whisper setup on real recordings; the lower error rate
  wins.
- Speech output: Azure's Tunisian voices are tested first. If dialect
  wording sounds unnatural, voice replies fall back to standard Arabic with
  a Tunisian voice, and text replies stay in dialect.

### 1.8 Success measures

- patients who log on at least three days a week
- briefs shared per active patient
- doctors who open a shared brief and then create a workspace
- companion pass rate on the Tunisian test set
- AI cost per active user per month

## Part 2 — AI gateway (week 1)

### 2.1 Problem

Model calls are scattered. The Groq SDK or its HTTP endpoint is called
directly from about 20 places across both services, with the model name
repeated. Wellness planning uses a separate OpenAI-compatible client
(`wellness/navy_openai.py`). Nothing records usage, so cost per user is
unknown and one account could exhaust the Azure credits.

### 2.2 Goal

All text, vision and embedding calls go through one module in `fastapi_ai`,
backed by Azure OpenAI, with usage recorded per user and a daily cap.

### 2.3 Design

**One module: `fastapi_ai/core/llm.py`.**

- `chat(tier, messages, *, user_id, feature, response_format=None, images=None, temperature=None, max_tokens=None) -> ChatResult`
- `achat(...)`, the async equivalent
- `embed(texts, *, user_id, feature) -> list[list[float]]`

`tier` is `"small"` or `"large"`. Each maps to an Azure OpenAI deployment
name from settings. `ChatResult` carries the text, token counts and the
deployment used. The module holds one lazily created `AzureOpenAI` client
and one `AsyncAzureOpenAI` client from the `openai` package already in
`requirements.txt`.

Tier use:

| Tier | Used for |
|---|---|
| small | document field extraction, medication verification, alert wording, memory consolidation and translation |
| large | companion replies, visit brief, wellness plans, meal-photo analysis |

**Settings** (in `core/config.py`, documented in `.env.example`):

- `AZURE_OPENAI_ENDPOINT`, `AZURE_OPENAI_API_KEY`, `AZURE_OPENAI_API_VERSION`
- `AZURE_OPENAI_DEPLOYMENT_SMALL`, `AZURE_OPENAI_DEPLOYMENT_LARGE`,
  `AZURE_OPENAI_DEPLOYMENT_EMBEDDING`
- `AI_DAILY_TOKEN_CAP_PER_USER`

**Usage metering.** A Django-owned table `AIUsage`: user, feature, tier,
deployment, prompt tokens, completion tokens, created-at. The gateway
writes one row per call through the existing shared connection pool
(`core/db.py`), the same way monitoring already writes its rows. A write
failure is logged and never fails the model call.

**Daily cap.** Before a call, the gateway sums the user's tokens for the
current day. Over the cap, it raises `AIQuotaExceeded`, which routers turn
into HTTP 429 with a clear message. Service calls with no user
(`user_id=None`) are metered under a system user and not capped.

**Errors.** The gateway retries once on timeouts and rate-limit responses,
then raises `AIUnavailable`. Callers keep their existing fallbacks; where
none exists the router returns HTTP 503. No second provider is configured.

**Embeddings.** The companion's knowledge base and patient memory move from
`all-MiniLM-L6-v2` (384 dimensions, English-centric) to the Azure embedding
deployment, which handles Arabic. Both Qdrant collections are recreated at
the new vector size and re-indexed with the existing script
(`scripts/embed_psychology_qdrant.py`). Existing patient-memory
vectors from the hackathon deployment are discarded, not migrated.

**OCR.** Azure Document Intelligence, already implemented in
`extraction/services/azure_ocr.py`, becomes the default backend. Local OCR
stays as the fallback. The fixed English OCR language setting is replaced
by French, Arabic and English.

### 2.4 Call sites to migrate

FastAPI:

- `extraction/services/groq_extract.py`
- `extraction/services/medication_verify.py`
- `psychology/llm_therapy.py`, `memory_consolidation.py`,
  `memory_translate.py`
- `psychology/knowledge_ingestion.py` and `patient_memory.py` (embeddings)
- `monitoring/services/alert_generator.py`
- `agent/agents/risk_reasoner_agent.py`
- `nutrition/pipeline_nutrition.py` (two HTTP calls)
- `wellness/weekly_wellness_pipeline.py`; delete `wellness/navy_openai.py`

Django:

- `documents/services/medication_verify.py` duplicates the FastAPI file of
  the same name. Rule: Django makes no direct model calls. The plan's first
  step confirms which copy the document pipeline uses, routes it through
  FastAPI, and deletes the unused one.
- `kids/views.py` calls Groq directly. The kids module is hidden at launch,
  so it is left as is and flagged off.

Not migrated in week 1: speech recognition and speech output
(`psychology/voice_service.py`). They are replaced in weeks 7–8, when the
Tunisian comparison is run.

After migration, `groq` is removed from `fastapi_ai/requirements.txt` only
if no flagged-off module still imports it.

### 2.5 Testing

- Unit tests for the gateway with the Azure client mocked: tier-to-
  deployment mapping, usage row written, cap raises `AIQuotaExceeded`,
  retry then `AIUnavailable`, metering failure does not fail the call.
- The existing extraction and psychology test suites pass unchanged.
- The existing extraction evaluation (`scripts/run_extraction_evaluation.py`)
  is run before and after the switch. Extraction accuracy must not drop;
  if it does, the affected call moves to the large tier.
- One manual end-to-end check per migrated feature against real Azure
  deployments.

### 2.6 Done when

- no file outside `core/llm.py` and flagged-off modules imports a model SDK
  or calls a model HTTP endpoint
- every model call produces an `AIUsage` row
- a user over the daily cap gets HTTP 429
- document extraction, the companion, alerts and wellness plans work
  against Azure
- Arabic queries retrieve relevant knowledge-base passages
