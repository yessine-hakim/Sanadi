# Derja Arabic-Script Detection Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `detect_language` labels Tunisian Derja written in Arabic script as `darija`, so the therapy prompt tells the model to reply in Derja.

**Architecture:** Add an Arabic-script marker list next to the existing Latin one in `detect_language`; the Arabic-script branch returns `darija` when a marker matches and keeps returning `ar` otherwise. No other call site changes: `service.py:150` feeds `llm_therapy.py` ("Detected language"), `session_memory.py:137` feeds the memory translation hint.

**Tech Stack:** Python, pytest (FastAPI tests: `cd backend/fastapi_ai && ../.venv/Scripts/python.exe -m pytest -q`).

**Spec:** none written; scope comes from the 2026-11-04 session finding. `psychology/schemas.py:97` already allows `darija`, and `llm_therapy.py:19` already has the Darija reply instruction.

## Global Constraints

- Return values stay in `Literal["en", "fr", "ar", "darija", "mixed"]` (`psychology/schemas.py:97`).
- Existing Latin Darija, French, MSA and English results must not change.
- No new dependencies. No LLM call in `detect_language` (it runs on every message).
- Commits carry no AI attribution (AGENTS.md).

## Review Focus

- MSA text that shares a word with Derja (e.g. "نحب" is Derja only; "كيف" alone is MSA/any dialect): must stay `ar`.
- Plain Arabic-script text with no markers, e.g. "أشعر بالحزن": stays `ar`.
- Arabic-script text with no `ال`/`مرحبا` tokens currently falls through to `en` (e.g. "عسلامة نحب نرتاح برشا"): must become `darija`; unmarked such text staying `en` is a known limit, see Task 1 step 3.
- Mixed Latin and Arabic script ("salam نحب"): keep the existing Latin rules' result.
- Empty string: `en`.

---

### Task 1: Arabic-script Derja markers

**Files:**
- Modify: `backend/fastapi_ai/psychology/affect/text.py:93-125` (`detect_language`)
- Create: `backend/fastapi_ai/tests/test_detect_language.py`

**Interfaces:**
- Consumes: nothing.
- Produces: `detect_language(text: str) -> str`, unchanged signature.

- [ ] **Step 1: Write the failing tests** in `tests/test_detect_language.py`, parametrized `(text, expected)`:
  - `"على سلامة، السكر متاعي طلع برشا اليوم الصباح وحاسس روحي دايخ شوية."` → `darija`
  - `"نحب نكلم الطبيب باش يعطيني دواء اخر"` → `darija`
  - `"عسلامة نحب نرتاح برشا"` → `darija`
  - `"مرحبا، كان مستوى السكر لدي 140 هذا الصباح وأشعر ببعض الدوار."` → `ar`
  - `"أشعر بالحزن"` → `ar`
  - `"chnowa 3andi barsha"` → `darija`
  - `"Bonjour, je me sens fatigué"` → `fr`
  - `"I feel tired"` → `en`
  - `""` → `en`

- [ ] **Step 2: Run to verify failure**

Run: `cd backend/fastapi_ai && ../.venv/Scripts/python.exe -m pytest -q tests/test_detect_language.py`
Expected: the three Derja Arabic-script cases FAIL (`ar`, `ar`, `en`); the rest pass.

- [ ] **Step 3: Implement.** In `detect_language`, define `darija_ar_tokens` as a tuple of Arabic-script words that are Tunisian-only: `برشا`, `متاعي`, `متاعك`, `نحب`, `باش`, `شنوة`, `عسلامة`, `على سلامة`, `نجم`, `مريقل`, `دايخ`, `حاسس`, `شوية`, `ياسر`, `توا`, `فما`, `موش`, `ماني`. Return `darija` when any occurs in `text`, placed after the Latin Darija checks and **before** the existing MSA `ar` check. Also run the MSA check only after a `darija` miss, and add a final branch: if the text contains any Arabic-script character (`؀`-`ۿ`) and nothing else matched, return `ar` (this replaces the `en` fall-through for unmarked Arabic). Keep the list a module-level constant so it can grow. Add a one-line comment: `shortcut: keyword list, upgrade to a classifier if Derja coverage proves too thin.`

- [ ] **Step 4: Run to verify pass**

Run: `cd backend/fastapi_ai && ../.venv/Scripts/python.exe -m pytest -q tests/test_detect_language.py`
Expected: all PASS. Then run the full psychology tests: `../.venv/Scripts/python.exe -m pytest -q -k "psychology or session or voice"`; expected PASS (nothing else depends on the old labels, but `memory_translation_hint` now sees `darija` for these texts, which is intended).

- [ ] **Step 5: Commit**

```bash
git add backend/fastapi_ai/psychology/affect/text.py backend/fastapi_ai/tests/test_detect_language.py
git commit -m "fix(psychology): detect Tunisian Derja written in Arabic script"
```

---

## Self-Review

- **Coverage:** the finding (Arabic-script Derja labelled `ar`/`en`) maps to Task 1; Review Focus lines each map to a test row.
- **Known limit:** keyword matching misses Derja that uses none of the markers; it then lands on `ar`, which is the pre-existing behavior for Arabic.
- **Not covered, out of scope:** the avatar does not speak replies (no TTS exists); whether the model actually answers in Derja given the prompt is only checkable by running a chat turn.
- **Proportion:** one function, one test file.
