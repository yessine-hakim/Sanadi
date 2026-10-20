# Documentation Fixes Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make the repo's docs match the code, add a frontend README and a real contract-tests README, give the 11 largest undocumented service modules a module docstring, and add a test that stops cited file paths from drifting.

**Architecture:** One static pytest in the FastAPI suite scans every tracked Markdown file outside `docs/superpowers/` and checks that each cited repo path exists. Everything else is Markdown edits and module docstrings; no behaviour changes.

**Tech Stack:** Python 3.13 stdlib (`re`, `subprocess`, `pathlib`, `urllib.parse`), pytest, git.

**Spec:** [docs/superpowers/specs/2026-10-20-documentation-fixes-design.md](../specs/2026-10-20-documentation-fixes-design.md)

## Global Constraints

- Branch `docs/documentation-fixes`; one PR; merge only after CI is green.
- Do not edit or scan anything under `docs/superpowers/` (history).
- Never open secret files (`backend/.env`, `backend/.env.demo`, `backend/litellm.env`, `backend/jwt-private.env`, `backend/jwt-private.env.demo`, `litellm_config.yaml`); the test only calls `Path.exists()`.
- Commit messages carry no AI attribution (no `Co-Authored-By` for an AI, no "Generated with" line).
- Do not paste raw pytest failure output into reports; summarise.
- FastAPI tests: `cd backend/fastapi_ai && ../.venv/Scripts/python.exe -m pytest -q`. Ruff: `cd backend && .venv/Scripts/python.exe -m ruff check .`

## Review Focus

- A `./`-prefixed path (`./backend/.env`) must be treated like `backend/.env`, both for resolving and for the allowlist. Pinned in Task 1 (`test_dot_slash_prefix_normalised`).
- A line-range suffix (`file.ts:12-30`) must be stripped like a single line. Pinned in Task 1 (`test_link_anchor_and_line_suffix_dropped`).
- Run outside a git checkout, or with git missing, the test must fail, not pass with zero docs. Pinned in Task 1 (`test_doc_files_finds_root_docs_and_skips_history`).
- A new file under `docs/superpowers/` must never be scanned. Pinned by the same test.
- Backticked paths containing spaces (`backend/OCR Architecture.md`) are not extracted; only Markdown links with `%20` are. Known limit, stated in a `shortcut:` comment in Task 1, no test.

---

### Task 1: Doc path-check test

**Files:**
- Create: `backend/fastapi_ai/tests/test_doc_paths.py`

**Interfaces:**
- Produces (module-level, all in the test file):
  - `REPO = Path(__file__).resolve().parents[3]`
  - `SEARCH_ROOTS = ("", "backend", "backend/fastapi_ai", "backend/django_app", "frontend")`
  - `ALLOWED_MISSING: frozenset[str]` = `backend/.env`, `backend/.env.demo`, `backend/litellm.env`, `backend/jwt-private.env`, `backend/jwt-private.env.demo`, `litellm_config.yaml`, `backend/litellm_config.yaml`, `backend/.venv`, `sanadi/backend/jwt-private.env`
  - `doc_files() -> list[str]`: repo-relative POSIX paths from `git ls-files '*.md'` run with `cwd=REPO`, `check=True`, minus those starting with `docs/superpowers/`
  - `cited_paths(text: str) -> list[str]`: extraction rules from spec Design 3, in document order, with a leading `./` removed
  - `resolves(path: str, doc_dir: Path) -> bool`: true if `path` is in `ALLOWED_MISSING`, or exists under `doc_dir` or under `REPO / root` for any root in `SEARCH_ROOTS`, or, when it ends in `.suffix`, the same with that suffix replaced by `.py` (module notation)
  - `missing_paths() -> list[str]`: `"<doc>: <path>"` for every unresolved citation

- [ ] **Step 1: Write the test file with the self-tests and the repo test**

```python
def test_link_anchor_and_line_suffix_dropped():
    text = "[a](backend/ARCHITECTURE.md#7-shared) [b](frontend/proxy.ts:23) [c](frontend/proxy.ts:12-30)"
    assert cited_paths(text) == ["backend/ARCHITECTURE.md", "frontend/proxy.ts", "frontend/proxy.ts"]

def test_percent_twenty_decoded():
    assert cited_paths("[o](OCR%20Architecture.md)") == ["OCR Architecture.md"]

def test_backticked_path_needs_slash_and_extension():
    assert cited_paths("`core/llm.py` `core` `llm.py` `backend/.env`") == ["core/llm.py", "backend/.env"]

def test_urls_anchors_absolute_globs_placeholders_skipped():
    text = "[a](https://x.io/a.md) [b](#anchor) `/app/config.yaml` `**/models/x.pt` `docs/<topic>.md` `a/{b}.md`"
    assert cited_paths(text) == []

def test_dot_slash_prefix_normalised():
    assert cited_paths("`./backend/.env`") == ["backend/.env"]
    assert resolves("backend/.env", REPO)

def test_resolution_rules():
    assert resolves("core/llm.py", REPO)            # via backend/fastapi_ai
    assert resolves("users/access.py", REPO)        # via backend/django_app
    assert resolves("core/jobs.enqueue", REPO)      # module notation
    assert not resolves("agent/mcp_server.py", REPO)

def test_doc_files_finds_root_docs_and_skips_history():
    docs = doc_files()
    assert "AGENTS.md" in docs and "backend/ARCHITECTURE.md" in docs
    assert not any(d.startswith("docs/superpowers/") for d in docs)

def test_docs_cite_only_existing_paths():
    assert missing_paths() == []
```

- [ ] **Step 2: Run the self-tests; they fail because the helpers do not exist**

Run: `cd backend/fastapi_ai && ../.venv/Scripts/python.exe -m pytest tests/test_doc_paths.py -q`
Expected: FAIL, `NameError` for `cited_paths` and the other helpers.

- [ ] **Step 3: Implement the constants and the four helpers above the tests**

Regexes: links `\]\(([^)\s]+)\)`; backticks `` `([^`\s]+)` ``; URL `^[a-z][a-z0-9+.-]*:` (case-insensitive); line suffix `:\d+(-\d+)?$`; extension on the last segment `\.[A-Za-z0-9]+$`. Skip any token containing one of `*<>{}`. Read docs as UTF-8. Add the module docstring `"""Static guard: every repo path cited in a tracked doc (outside docs/superpowers/) exists."""` and the comment `# shortcut: backticked paths with spaces are not extracted; use a Markdown link with %20 if one ever matters.`

- [ ] **Step 4: Run the file. Every self-test passes; only the repo test fails, with exactly these misses**

Run: `cd backend/fastapi_ai && ../.venv/Scripts/python.exe -m pytest tests/test_doc_paths.py -q`
Expected: 7 passed, 1 failed (`test_docs_cite_only_existing_paths`). The diff lists:
```
backend/ARCHITECTURE.md: documents/services/medication_verify.py
backend/README.md: ../features.md
backend/fastapi_ai/wellness/Weekly Wellness Plan Architecture.md: frontend/app/dashboard/nutrition/wellness-planner/page.tsx   (twice)
backend/fastapi_ai/wellness/Weekly Wellness Plan Architecture.md: agent/mcp_server.py
backend/fastapi_ai/wellness/Weekly Wellness Plan Architecture.md: fastapi_ai/agent/mcp_server.py
```
Any other miss is either a real stale path (add it to Task 2) or a rule bug (fix the extractor, not the allowlist).

- [ ] **Step 5: Ruff, then commit**

Run: `cd backend && .venv/Scripts/python.exe -m ruff check fastapi_ai/tests/test_doc_paths.py` → `All checks passed!`
```bash
git add backend/fastapi_ai/tests/test_doc_paths.py
git commit -m "test(docs): fail when a doc cites a repo path that does not exist"
```

---

### Task 2: Fix the stale references

**Files:**
- Modify: `backend/fastapi_ai/wellness/Weekly Wellness Plan Architecture.md:140,153,186,187`
- Modify: `backend/ARCHITECTURE.md:111`
- Modify: `backend/README.md:9`
- Modify: `backend/Psychology Architecture.md:65,93`
- Modify: `README.md:42,75,81`

**Interfaces:**
- Consumes: `test_docs_cite_only_existing_paths` from Task 1.

- [ ] **Step 1: Wellness doc.** Lines 140 and 186: the path becomes `frontend/app/[locale]/dashboard/nutrition/wellness-planner/page.tsx`. Line 153: "**MCP tool** `get_nutrition_summary` (`agent/mcp_server.py`)" becomes "`get_nutrition_summary` in `agent/data_access.py` (a plain function on the shared DB pool)", with the rest of the sentence kept. Line 187: the row label becomes `Agent`, and the cell becomes `fastapi_ai/agent/data_access.py`, `fastapi_ai/agent/orchestrator.py`.
- [ ] **Step 2: ARCHITECTURE.md:111.** The sentence says the medication cross-check is `extraction/services/medication_verify.py` in FastAPI, and Django's `users/access.py` handles per-role read access. Drop the Django `documents/services/medication_verify.py` claim.
- [ ] **Step 3: backend/README.md:9.** Remove the `· [features.md](../features.md)` item from the Related line.
- [ ] **Step 4: Psychology Architecture.md.** Line 93: `PsychologyService._map_face_label_generic` becomes `map_face_label` in `psychology/affect/labels.py`. Line 65: append that per-frame smoothing is `smooth_face_frame` in `psychology/affect/fusion.py`.
- [ ] **Step 5: README.md.**
  - Line 42: "ingredient and portion cues via computer vision (YOLO-World, hosted on Roboflow by default; local Ultralytics optional via `NUTRITION_YOLO_BACKEND`)".
  - Line 75: the badge label text becomes `Ultralytics (optional)`, and the `alt` text matches.
  - Line 81: "**PyTorch** for screening models; nutrition vision uses YOLO-World through Roboflow by default (local **Ultralytics** is optional and not in the lock)".
- [ ] **Step 6: Run the doc test; it passes**

Run: `cd backend/fastapi_ai && ../.venv/Scripts/python.exe -m pytest tests/test_doc_paths.py -q`
Expected: `8 passed`.

- [ ] **Step 7: Commit**
```bash
git add README.md backend/ARCHITECTURE.md backend/README.md "backend/Psychology Architecture.md" "backend/fastapi_ai/wellness/Weekly Wellness Plan Architecture.md"
git commit -m "docs: fix stale paths and names (wellness agent, medication verify, face labels, nutrition vision, features link)"
```

---

### Task 3: Frontend and contract-tests READMEs

**Files:**
- Create: `frontend/README.md`
- Modify: `backend/contract_tests/README.md` (replace the 3 lines)
- Modify: `AGENTS.md` ("Frontend routing" bullet: add one link to `frontend/README.md`)

**Interfaces:**
- Consumes: `test_docs_cite_only_existing_paths` (it now also checks every path these files cite).

- [ ] **Step 1: Write `frontend/README.md`** with the five sections in spec Design 2 (Routing, API types, Data loading, i18n, Commands). Keep it to about one screen, and cite files as Markdown links relative to `frontend/` (for example `[lib/backend-routes.json](lib/backend-routes.json)`).
- [ ] **Step 2: Rewrite `backend/contract_tests/README.md`** with the content in spec Design 2: the three tests and what each guards, running it (`make contract` from the repo root, Docker up, `sanadi_contract` only), adding a parity row (point to the `test_patient_access_parity.py` docstring), `DYNAMIC_SQL` stays empty, and a link to `../ARCHITECTURE.md#7-shared-database-contract-tests`.
- [ ] **Step 3: AGENTS.md.** At the end of the "Frontend routing" bullet, add: `Frontend overview: [frontend/README.md](frontend/README.md).`
- [ ] **Step 4: Run the doc test; it passes**

Run: `cd backend/fastapi_ai && ../.venv/Scripts/python.exe -m pytest tests/test_doc_paths.py -q`
Expected: `8 passed`.

- [ ] **Step 5: Commit**
```bash
git add frontend/README.md backend/contract_tests/README.md AGENTS.md
git commit -m "docs: add frontend README, expand contract tests README"
```

---

### Task 4: Module docstrings

**Files (module docstring only, first statement of each file):**
- `backend/fastapi_ai/clinic/router.py`
- `backend/fastapi_ai/clinic/services/retinopathy_service.py`
- `backend/fastapi_ai/psychology/repositories.py`
- `backend/fastapi_ai/psychology/knowledge_ingestion.py`
- `backend/fastapi_ai/psychology/service.py`
- `backend/fastapi_ai/psychology/patient_memory.py`
- `backend/fastapi_ai/nutrition/pipeline_nutrition.py`
- `backend/django_app/carecircle/views/availability.py`
- `backend/django_app/carecircle/views/appointments.py`
- `backend/django_app/carecircle/views/team.py`
- `backend/django_app/core/auth_views.py`

**Interfaces:** none.

- [ ] **Step 1: Write each docstring after reading the module.** Use one paragraph of 3–6 lines covering what the module owns; what it reads or writes (tables, the LLM gateway `core/llm.py`, the DB pool `core/db.py`, model weights); and the invariants a reader can't see from one function. Examples of such invariants: `_inference_lock` around Grad-CAM, patient-scoped memory queries, `NUTRITION_YOLO_BACKEND` defaulting to `roboflow`, doctor verification gating availability, the auth cookie and throttle scope. Don't restate signatures. Put the docstring before any `from __future__` import.
- [ ] **Step 2: Check that every file now has a module docstring and still compiles**

Run from the repo root:
```bash
backend/.venv/Scripts/python.exe -c "import ast,sys; fs=sys.argv[1:]; bad=[f for f in fs if not ast.get_docstring(ast.parse(open(f,encoding='utf-8').read()))]; print(bad or 'ok'); sys.exit(bool(bad))" backend/fastapi_ai/clinic/router.py backend/fastapi_ai/clinic/services/retinopathy_service.py backend/fastapi_ai/psychology/repositories.py backend/fastapi_ai/psychology/knowledge_ingestion.py backend/fastapi_ai/psychology/service.py backend/fastapi_ai/psychology/patient_memory.py backend/fastapi_ai/nutrition/pipeline_nutrition.py backend/django_app/carecircle/views/availability.py backend/django_app/carecircle/views/appointments.py backend/django_app/carecircle/views/team.py backend/django_app/core/auth_views.py
```
Expected: `ok`.

- [ ] **Step 3: Ruff and the FastAPI suite**

Run: `cd backend && .venv/Scripts/python.exe -m ruff check .` → `All checks passed!`
Run: `cd backend/fastapi_ai && ../.venv/Scripts/python.exe -m pytest -q` → all pass.

- [ ] **Step 4: Commit**
```bash
git add backend/fastapi_ai/clinic backend/fastapi_ai/psychology backend/fastapi_ai/nutrition/pipeline_nutrition.py backend/django_app/carecircle/views backend/django_app/core/auth_views.py
git commit -m "docs: module docstrings for the largest undocumented service modules"
```

---

### Task 5: Final verification and PR

- [ ] **Step 1: Django suite** (Docker Desktop running): `cd backend/django_app && ../.venv/Scripts/python.exe manage.py test` → OK. The four Django files changed only by docstrings, so this guards against an accidental edit.
- [ ] **Step 2: Diff check.** `git diff main --stat` lists only the files named in Tasks 1–4.
- [ ] **Step 3: Ask the owner before pushing.** Once approved: `git push -u origin docs/documentation-fixes`, then open a PR whose body summarises the four parts and links the spec. No AI attribution.
