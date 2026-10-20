# Documentation fixes

Date: 2026-10-20 · Status: approved design, not implemented
Not a roadmap phase. It follows a documentation review of the repo on 2026-10-17.

## Goal

The repo's docs match the code. A newcomer has a starting page for the frontend and for the contract tests. The largest service modules say what they own. A test stops cited file paths from drifting again.

**Success criteria**
- Every file path cited in a tracked Markdown file outside `docs/superpowers/` exists, and a test in the `fastapi` CI job enforces it (Design 3).
- None of the stale references listed under "Current state" remains.
- `frontend/README.md` exists and AGENTS.md links to it. `backend/contract_tests/README.md` explains the suite without needing ARCHITECTURE.md open.
- The 11 modules in Design 4 each start with a module docstring.
- No behaviour change: the Django, FastAPI and frontend suites and CI stay green.

## Decisions (from the owner)

- Scope is all four parts: stale references, READMEs, the path-check test, and module docstrings.
- The design was approved in chat on 2026-10-20 as presented.

## Assumptions (my calls; confirm in review)

- **`docs/superpowers/` is not scanned or edited.** It is history (AGENTS.md: "do not rewrite old ones"), and old specs cite files that were later removed on purpose.
- **The README's Notion link stays.** It is the team's own page; the check covers repo paths, not URLs.
- **Module docstrings only.** Per-function docstrings (489 public functions in FastAPI, 351 in Django) would mostly restate code. No coverage gate.
- **Stale symbol names are not machine-checked.** Only paths are. The `_map_face_label_generic` kind of drift is fixed by hand here and would need a much heavier tool to catch automatically.

## Current state (2026-10-20)

Stale references, found by resolving every cited path and spot-checking named symbols:

| Doc | Line | Says | Actually |
|---|---|---|---|
| `backend/fastapi_ai/wellness/Weekly Wellness Plan Architecture.md` | 153, 187 | "MCP tool" `get_nutrition_summary` in `agent/mcp_server.py` | Plain function `get_nutrition_summary` in `agent/data_access.py`; `agent_architecture.md` says there is no MCP boundary |
| same | 140, 186 | `frontend/app/dashboard/nutrition/wellness-planner/page.tsx` | `frontend/app/[locale]/dashboard/nutrition/wellness-planner/page.tsx` |
| `backend/ARCHITECTURE.md` | 111 | Django's `documents/services/medication_verify.py` | Only `backend/fastapi_ai/extraction/services/medication_verify.py` exists |
| `backend/Psychology Architecture.md` | 93 | `PsychologyService._map_face_label_generic` | `map_face_label` in `psychology/affect/labels.py` |
| `backend/README.md` | 9 | "Related" links `../features.md` | No such file; the feature matrix is the Notion page linked from the root README |
| `README.md` | 42, 75, 81 | Nutrition vision uses Ultralytics YOLO-World | Default backend is Roboflow (`NUTRITION_YOLO_BACKEND=roboflow`, `nutrition/pipeline_nutrition.py`); `ultralytics` is an optional backend and is not in `backend/uv.lock` |

`backend/Psychology Architecture.md:65` is correct (`PsychologyService._fusion` exists) but incomplete: face smoothing now lives in `psychology/affect/fusion.py` `smooth_face_frame`.

Other gaps: no frontend README (its rules live only in AGENTS.md); `backend/contract_tests/README.md` is 3 lines. Docstring coverage: Django modules 14/96, FastAPI modules 46/115.

## Design

### 1. Stale references

Edit the lines in the table above to state what the "Actually" column says. Add `smooth_face_frame` to `Psychology Architecture.md:65`. In the README, the feature and stack bullets name Roboflow-hosted YOLO-World as the default and local Ultralytics as optional; the Ultralytics badge label becomes "Ultralytics (optional)".

### 2. READMEs

**`frontend/README.md`** (new, about one screen):
- Routing: backend prefixes live once in `lib/backend-routes.json`; `next.config.mjs` turns them into `beforeFiles` rewrites; the `config.matcher` in `proxy.ts` is a static literal because Next truncates proxied bodies over 10 MB; `proxy.test.ts` keeps it in sync, so update both.
- API types: `make api-schema` writes `lib/api/schema/*.json` and `lib/api/*.d.ts`; `lib/api/client.ts` wraps `openapi-fetch`; CI fails on drift.
- Data loading: hooks in `lib/queries/`; query keys include the patient or resource id; every observer of a polled query uses the same options; polling tests use `useFakeTimersAsClient()` from `lib/queries/test-env.ts`; unmigrated screens still use `useEffect` loaders.
- i18n: pages live under `app/[locale]/`, strings in `messages/`.
- Commands: `pnpm lint`, `pnpm test`, `pnpm exec tsc --noEmit`, `pnpm build`.

AGENTS.md gets one link to it under "Frontend routing"; its rules stay in AGENTS.md as well.

**`backend/contract_tests/README.md`** (expanded): what each of the three tests guards (SQL schema, access parity, `_contract` guard), how to run (`make contract`, Docker up), how to add a parity matrix row (points to the docstring in `test_patient_access_parity.py`), and that `DYNAMIC_SQL` stays empty. Links to ARCHITECTURE.md §7 rather than copying it.

### 3. Doc path-check test

`backend/fastapi_ai/tests/test_doc_paths.py`, a static test in the style of `test_cpu_torch_lock.py`. It runs in the existing `fastapi` CI job (full checkout, git available).

- **Docs scanned:** `git ls-files '*.md'` run at the repo root, minus anything under `docs/superpowers/`.
- **Paths extracted:**
  - relative Markdown link targets `[text](target)`, with any `#anchor` and `:line` suffix dropped and `%20` decoded;
  - backticked tokens that contain `/` and whose last segment ends in a dot plus letters or digits (`\.[A-Za-z0-9]+$`, so `backend/.env` counts).
- **Skipped:** URLs (`scheme:`), absolute paths (leading `/`), anchors-only links, and tokens containing `*`, `<`, `>`, `{` or `}`.
- **Resolution:** a path passes if it exists relative to any of: the doc's own folder, the repo root, `backend/`, `backend/fastapi_ai/`, `backend/django_app/`, `frontend/`.
- **Module notation:** a token like `core/jobs.enqueue` (module plus attribute) also passes if the path with its last `.suffix` replaced by `.py` resolves.
- **Allowlist:** `ALLOWED_MISSING`, paths the docs name on purpose that never exist in a CI checkout: the gitignored secret and live-config files `backend/.env`, `backend/.env.demo`, `backend/litellm.env`, `backend/jwt-private.env`, `backend/jwt-private.env.demo`, `litellm_config.yaml`, `backend/litellm_config.yaml`; the local venv `backend/.venv`; and the VM path `sanadi/backend/jwt-private.env` (deploy/README.md). The test only calls `Path.exists()`; it never opens any file it checks.
- **Failure output:** one line per miss, `doc: path`, so the fix is obvious.
- **Self-tests:** the extractor on small strings (a link with an anchor and `:line`, a `%20` path, a backticked path, a URL, a glob, a placeholder), and the resolver on one existing and one missing path.

### 4. Module docstrings

One paragraph at the top of each module: what it owns, what it reads or writes (tables, services, the LLM gateway), and the invariants a reader would not see from one function. No restating of code.

- FastAPI: `clinic/router.py`, `clinic/services/retinopathy_service.py`, `psychology/repositories.py`, `psychology/knowledge_ingestion.py`, `psychology/service.py`, `psychology/patient_memory.py`, `nutrition/pipeline_nutrition.py`.
- Django: `carecircle/views/availability.py`, `carecircle/views/appointments.py`, `carecircle/views/team.py`, `core/auth_views.py`.

These are the largest non-test, non-boilerplate modules without a module docstring (excluding `models.py`, `serializers.py`, `views.py`, `urls.py`, `admin.py`, `apps.py`, `__init__.py`, migrations, scripts, evaluation folders and the vendored `fusion_v11`).

## Delivery

One branch (`docs/documentation-fixes`), one PR. The test lands first and fails on the stale paths; the doc fixes make it pass. Ruff stays clean.

## Out of scope

- Rewriting the deep-dive docs beyond the listed lines.
- Per-function docstrings, a docstring coverage gate, or TypeScript JSDoc.
- Checking symbol names, URLs or anchors inside docs.
- Anything under `docs/superpowers/`.
