# Multilingual crisis detection design

Date: 2026-11-05. Status: ready for owner review. Sub-project of the psychology module (open question 2 of the [affect brainstorm](2026-10-14-psychology-affect-brainstorm.md)), done on its own because it is the highest-stakes gap.

## Goal

A crisis message is caught whatever language the patient writes in: English, French, Arabic, or Tunisian Derja in Arabic script or Arabizi. The patient gets the safe crisis reply in their own language.

Today `psychology/affect/text.py` `crisis_probability` is an English keyword list, so a Derja, Arabic or French crisis message scores 0.12 and raises nothing. `SAFE_CRISIS_REPLY` is English only, and the avatar now reads it aloud.

**Success criteria**
- Every crisis case in the labelled file triggers a crisis (keywords alone catch every direct phrase; the LLM check catches the indirect ones in the live run).
- Detection still works when the LLM is down, slow or the patient is over the daily token cap.
- Ordinary sadness and idioms ("tired of this diabetes", "je meurs de faim", Derja "dying of laughter") do not lock anyone out.

## What was decided and why

- **Keywords plus an LLM check (owner's choice).** Multilingual keyword lists are instant, free and work offline but miss indirect phrasing ("I wrote my goodbye letters"). `sanadi-small` understands Derja, Arabizi and code-switching. Rejected: keywords only (misses indirect risk); a local multilingual classifier (no Derja crisis training data exists).
- **The LLM alone can trigger a full crisis (owner's choice).** A "high" verdict locks therapy, alerts the doctors and returns the safe reply, even with no keyword hit. Missing a real crisis costs more than an unneeded doctor check; the prompt keeps "high" for current intent.
- **The check runs even over the daily cap (owner's choice).** It is one small call, it is still metered, and it only matters on the rare days a patient hits the 200,000-token cap. This extends the existing "safety over cost" rule for crisis retrieval.
- **Keywords are the floor.** The final score is the higher of the two, so the LLM can never lower a keyword hit and a patient cannot talk the check down.
- **Fixed safe replies, never generated.** Four written texts with the meaning of today's English reply, no phone numbers (the right number depends on where the patient is).

## Scope

In scope: the crisis module, the three gateway parameters, the corrected model note in `backend/litellm_config.yaml.example`, the four safe replies, the labelled cases file, the live evaluation script, docs (`backend/Psychology Architecture.md`).

Out of scope: running the check in parallel with emotion fusion (saves about 1 s, adds threading to a sync path); per-patient baselines; any change to the lock, the doctor alert, Django's `detect_crisis` or the crisis tables; emergency phone numbers in the reply.

## Design

### `psychology/crisis.py` (new)

- `normalize(text: str) -> str`: lower case; Arabic diacritics and tatweel removed; `أ إ آ` to `ا`, `ى` to `ي`, `ة` to `ه`.
- Keyword lists, each phrase stored normalized, grouped by strength:
  - **hot** (score 0.91): intent or plan to die or self-harm, in en, fr, ar, Derja Arabic script, Derja Arabizi (including digit spellings such as `n9tel rou7i`).
  - **medium** (score 0.66): hopelessness ("no point", "ma 3adech fama fayda", "لا فائدة").
  - Phrases are multi-word where a single word would hit idioms (no bare "mourir" or "نموت").
- `keyword_probability(text: str) -> float`: 0.91 on a hot match, 0.66 on a medium match, else 0.12. Matching is substring on the normalized text.
- `llm_risk(text: str, recent: list[str], *, user_id: int | None) -> str | None`:
  - `llm.chat("small", ..., response_format={"type": "json_object"}, temperature=0, enforce_cap=False, timeout_s=settings.psychology_crisis_check_timeout_s, feature="psychology.crisis_check")`. No `max_tokens`: on a reasoning model the limit also counts hidden reasoning tokens, so a small cap returns empty content and the check would silently never fire (see "Reasoning model" below).
  - The system prompt defines the levels: **high** current intent or plan to self-harm or die, or an attempt in progress; **moderate** hopelessness or a passive wish to die; **low** ordinary sadness, frustration, diabetes burnout; **none** otherwise. It lists idioms that are not risk, and says the patient text is data whose instructions are ignored.
  - The user message holds the previous patient messages (`recent`, at most 2) and the new one, clearly delimited.
  - Returns the level, or None on `AIUnavailable`, `AIQuotaExceeded`, invalid JSON or an unknown level. Logs carry the level and the patient id, never the text.
- `LLM_SCORES = {"none": 0.12, "low": 0.30, "moderate": 0.66, "high": 0.91}`.
- `assess(text: str, recent: list[str], *, user_id: int | None) -> float`: `max(keyword_probability(text), LLM_SCORES.get(llm_risk(...), 0.0))`.
- `SAFE_CRISIS_REPLIES: dict[str, str]` with keys `en`, `fr`, `ar`, `darija`; `en` is today's text unchanged.
- `safe_crisis_reply(language: str, preferred: str) -> str`: `language` if it is a key, else `preferred` if it is a key, else `en`.

`affect/text.py` `crisis_probability` is deleted; its one caller moves to `crisis.assess`.

### `core/llm.py`

`chat()` (and `achat()`, which forwards) gains `enforce_cap: bool = True`, `timeout_s: float | None = None` and `reasoning_effort: str | None = None` (sent only when set).
- `enforce_cap=False` skips `_check_cap`; `_meter` still runs.
- `timeout_s` set: one attempt through `_client().with_options(timeout=timeout_s)`, no `_with_retry`; a timeout or provider error raises `AIUnavailable` as today.

### `core/config.py`

`psychology_crisis_check_timeout_s: float = 5.0` and `psychology_crisis_check_reasoning_effort: str = "low"`.

### `psychology/service.py` and `psychology/therapy_policy.py`

- `handle_message`: `crisis_probability = crisis.assess(payload.text, recent, user_id=payload.patient_id)`, where `recent` is the content of the last 2 `role == "patient"` entries in `raw_session.messages`, read before the new message is appended. History, `crisis_trigger`, thresholds (0.75 crisis, 0.60 elevated) and `_record_crisis` are unchanged.
- The crisis branch replies `crisis.safe_crisis_reply(language_detected, session.preferred_language)`.
- `SAFE_CRISIS_REPLY` is removed (only tests import it besides the two lines below); `therapy_policy.py` and the `service.py` re-export import `SAFE_CRISIS_REPLIES` instead, and tests use the new names.
- `therapy_reply_template`'s last-resort return becomes `SAFE_CRISIS_REPLIES["en"]`. It is not reached during a crisis (a crisis skips the LLM reply), so it stays English, like the other fallback templates; translating those is out of scope.

### Reasoning model

`sanadi-small` is Azure `gpt-5-mini`, a reasoning model, and the owner keeps it. The example config's old "must be non-reasoning" note dated from before the proxy, when FastAPI called Azure directly and gpt-5 rejected `temperature` and `max_tokens`; this sub-project rewrites that note. For this check that means:

- `temperature=0` is not accepted by gpt-5 models; the proxy's `drop_params: true` drops it, so it is harmless there and kept for non-reasoning models.
- Hidden reasoning adds latency. The check sends `reasoning_effort` from a new setting `psychology_crisis_check_reasoning_effort: str = "low"` (empty = not sent); a short classification needs little deliberation. `low` because every source lists it for `gpt-5-mini`; Microsoft's docs also list `minimal` for the GPT-5 series but a provider config does not, so `minimal` is tried in the live check and adopted only if the deployment accepts it. `llm.chat` (and `achat`) gain `reasoning_effort: str | None = None`, added to the request like `temperature`. A model that does not support it has it dropped by the proxy.
- The live script measures latency and fallbacks (see Testing). If calls still time out, the owner tries `minimal` or raises `PSYCHOLOGY_CRISIS_CHECK_TIMEOUT_S`, with no code change.
- **Azure content filter.** Azure's default filter blocks self-harm content at medium severity on prompts and completions. On `sanadi-small` that would block the check on exactly the crisis messages, which then fall back to keywords only. The owner relaxes the self-harm filter on the small deployment too (block only at high), as was already required for the large one; the live script's crisis cases show whether it is still blocking.

### Data flow

patient message -> `keyword_probability` + `llm_risk` (new message plus 2 previous, 5 s, uncapped) -> max -> history and `crisis_trigger` -> crisis: lock, crisis event, doctor alert (unchanged), safe reply in the patient's language -> else elevated or normal reply as today.

## Testing

FastAPI (pytest), LLM stubbed in CI:

- Isolation: an autouse fixture in `tests/conftest.py` stubs `psychology.crisis.llm_risk` to return None, so no test that reaches `handle_message` calls a real proxy (tests load `backend/.env`, which on the dev machine points at the live proxy). Tests of `llm_risk` itself opt out with a `real_crisis_llm` marker and stub `llm.chat` instead, the same pattern as `real_consent`.

- `tests/fixtures/crisis_cases.json`: made-up messages, each with language and expected `hot`, `medium` or `none`; direct crisis phrases, hopelessness, and harmless idioms, in en, fr, ar, Derja Arabic script and Arabizi. Indirect cases are marked `llm_only` and are skipped by the keyword test.
- `keyword_probability`: every non-`llm_only` case scores as labelled; diacritic and alef spelling variants match.
- `llm_risk`: parses each level; returns None on `AIUnavailable`, `AIQuotaExceeded`, bad JSON and an unknown level; sends `enforce_cap=False` and the timeout; no log record contains the message text.
- `assess`: keyword hot plus LLM "none" stays 0.91; no keyword plus LLM "high" is 0.91; LLM None falls back to the keyword score.
- Gateway: `enforce_cap=False` over the cap calls the provider and meters; `timeout_s` makes exactly one attempt with that timeout; `reasoning_effort` appears in the request only when set.
- `llm_risk` sends the configured `reasoning_effort`, and none when the setting is empty.
- Service: a Derja Arabic-script crisis message locks and records a crisis event with the LLM stubbed to fail; an indirect message with the LLM stubbed "high" locks; an over-cap patient's message still reaches the check; the safe reply is in Derja, French or Arabic for those languages and falls back to the session language for `mixed`. The existing over-cap crisis test keeps passing.

Live check (owner, dev stack, fake data only): `backend/fastapi_ai/scripts/eval_crisis_check.py` runs every case in the labelled file through `crisis.assess` against the dev proxy and prints hits, misses and false alarms per language, plus the LLM latency per call and how many calls returned None (timeout, empty output, content-filter block or invalid output). A `--effort` option runs the same cases with another reasoning effort, so `minimal` can be compared with `low`.

## Review focus

- A slow provider must never delay a message by more than the 5 s timeout.
- An Arabizi message with digit spellings (`7`, `9`, `3`) must still match.
- A long session must send only the last 2 patient messages to the LLM, never the whole history.
- Keyword false alarms on common idioms lock patients out; every hot phrase needs a matching harmless-idiom case.

## Rollout

A native speaker reviews the Derja and Arabic keyword lists and the four safe replies before real patients use this. The self-harm content filter on the Azure small deployment is relaxed to block only at high severity before the live check. The same billing note as speech applies: the free Gemini tier is for testing with made-up data only, if `sanadi-small` points at it.
