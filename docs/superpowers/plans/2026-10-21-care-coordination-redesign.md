# Care-coordination redesign Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the FastAPI care-coordination pipeline with a Django `coordination` app where tested detectors and fixed rules decide what to send, and a stateless FastAPI endpoint only writes the wording.

**Architecture:** A Celery task `coordination.evaluate(patient_id, reason)` runs detectors over the ORM, upserts `CoordinationSignal` rows, picks the unsent ones (event: urgent only; digest: urgent + notable), asks FastAPI `POST /agent/compose` for per-role text (templates on any failure), then in one transaction locks the signals, writes `HealthAlert` / `FamilyUpdate` / `CrisisEscalation` rows, and marks them sent. A daily beat task fans out one digest run per patient. The old orchestrator, raw-SQL data access, cooldown table and `/coordinate` routes are deleted last.

**Tech Stack:** Django 5 + DRF, Celery on Redis, FastAPI + Pydantic, `core/llm.py` (LiteLLM proxy), httpx, PostgreSQL.

**Spec:** [docs/superpowers/specs/2026-10-21-care-coordination-redesign-design.md](../specs/2026-10-21-care-coordination-redesign-design.md)

## Global Constraints

- Branch: `feat/care-coordination-redesign`. Commit messages carry no AI attribution (no `Co-Authored-By`, no "Generated with").
- Django never imports model or LLM code; it reaches FastAPI only over HTTP with `X-Internal-Key: settings.INTERNAL_API_KEY` at `settings.AI_SERVICE_URL`.
- Every LLM call goes through `core/llm.py` (`llm.achat("large", ...)`); no provider SDK.
- `LOOKBACK_DAYS = 7`, `SKIP_THRESHOLD = 3`, digest at `crontab(hour=8, minute=0)` in `TIME_ZONE`, compose timeouts 30 s (urgent) / 60 s (digest), max 1,200 characters per role message.
- Urgent compose uses `user_id=None`; digest uses the patient id.
- Caregiver facts never contain risk scores, lab values, or therapy summaries beyond a `themes` list.
- Tasks are `acks_late` and must be idempotent; FastAPI publishes only names in `core/jobs.PUBLISHED_TASKS`.
- FastAPI SQL: no new literal SQL in `agent/`; the `DYNAMIC_SQL` allowlist stays empty.
- Never migrate or test against the dev database. Django tests: `cd backend/django_app && ../.venv/Scripts/python.exe manage.py test <label>` (Docker Desktop running). FastAPI tests: `cd backend/fastapi_ai && ../.venv/Scripts/python.exe -m pytest -q <path>`. Contract tests: `make contract`.
- Do not paste raw pytest failure output into reports; summarise.

## Review Focus

1. **A patient with no linked doctor and no caregivers gets a crisis.** Expected: the patient message and an escalation with `physician=None` are written; no doctor or caregiver rows; the run is `sent`. Test: `test_crisis_without_care_team_still_escalates` (Task 5).
2. **A caregiver link that is pending (not `accepted`).** Expected: that caregiver gets nothing. Test: `test_pending_caregiver_is_not_a_recipient` (Task 5).
3. **The same task delivered twice (acks_late redelivery after commit).** Expected: the second run is `nothing_to_send` and sends no HTTP request. Test: `test_second_run_sends_nothing` (Task 5).
4. **The LLM returns text for a role that was not asked for, or omits one that was.** Expected: 502 from FastAPI, templates in Django. Tests: `test_missing_role_is_502`, `test_extra_role_is_502` (Task 4), `test_invalid_response_falls_back_to_templates` (Task 3).
5. **The first digest after deploy, with months of old data.** Expected: only data from the last 7 days produces signals. Test: `test_old_data_is_ignored` per detector (Task 2).

---

## File structure

**Create (Django, `backend/django_app/coordination/`):**
- `__init__.py`, `apps.py` (`CoordinationConfig`, `verbose_name="Care coordination"`)
- `models.py`: `CoordinationSignal`, `CoordinationRun`
- `migrations/0001_initial.py` (generated)
- `admin.py`: both models, read-only
- `policy.py`: every constant and rule (levels, audiences, titles, selection, role payloads)
- `detectors.py`: one function per signal kind, plus `detect_all`
- `templates.py`: fixed fallback text
- `compose.py`: HTTP client for `/agent/compose` with template fallback
- `service.py`: `evaluate()` (detect → select → compose → commit)
- `tasks.py`: `coordination.evaluate`, `coordination.digest_all`
- `management/__init__.py`, `management/commands/__init__.py`, `management/commands/run_care_digest.py`
- `tests/__init__.py`, `tests/factories.py`, `tests/test_models.py`, `tests/test_detectors.py`, `tests/test_policy.py`, `tests/test_compose.py`, `tests/test_service.py`, `tests/test_tasks.py`

**Create (FastAPI):** `backend/fastapi_ai/agent/compose.py`, `backend/fastapi_ai/tests/test_agent_compose.py`

**Modify:** `backend/django_app/core/settings.py`, `backend/fastapi_ai/agent/router.py`, `backend/fastapi_ai/agent/schemas.py`, `backend/fastapi_ai/core/jobs.py`, `backend/fastapi_ai/psychology/repositories.py`, `backend/fastapi_ai/psychology/session_memory.py`, `backend/fastapi_ai/monitoring/services/fusion_service.py`, `backend/django_app/nutrition/views.py`, `backend/django_app/monitoring/models.py`, `backend/django_app/monitoring/tasks.py`, tests listed per task, docs in Task 8.

**Delete:** `backend/fastapi_ai/agent/orchestrator.py`, `data_access.py`, `cooldown.py`, `agents/`; `backend/django_app/monitoring/management/commands/run_coordination_agent.py`.

---

### Task 1: `coordination` app and models

**Files:**
- Create: `coordination/__init__.py`, `apps.py`, `models.py`, `admin.py`, `migrations/__init__.py`, `migrations/0001_initial.py`, `tests/__init__.py`, `tests/factories.py`, `tests/test_models.py`
- Modify: `backend/django_app/core/settings.py:50-70` (add `"coordination"` after `"audit"`)

**Interfaces:**
- Produces:
  - `CoordinationSignal` with `Kind` choices `crisis, risk_critical, risk_up, lab_out_of_range, adherence_drop, high_distress, therapy_summary` and `Level` choices `urgent, notable`. Fields: `patient` FK (`related_name="coordination_signals"`), `kind`, `level`, `facts` JSON (default `dict`), `key` CharField(64), `detected_at` (`auto_now_add`), `sent_at` (null), `run` FK to `CoordinationRun` (null, `SET_NULL`, `related_name="signals"`). `UniqueConstraint(fields=["patient", "kind", "key"], name="uniq_coordination_signal")`.
  - `CoordinationRun` with `Reason` choices `event, digest`, `Status` choices `running, sent, nothing_to_send, superseded, failed`, and `ComposedBy` choices `llm, template`. Fields: `patient` FK (`related_name="coordination_runs"`), `reason`, `status` (default `running`), `composed_by` (blank), `messages_sent` (PositiveInteger, default 0), `error` CharField(255, blank), `started_at` (`auto_now_add`), `finished_at` (null).
  - `tests/factories.py`:
    - `make_patient(**kw)`, `make_doctor(**kw)`, `make_caregiver(**kw)` return users with the right role.
    - `link_doctor(patient, doctor)` creates a `PatientDoctorLink`.
    - `link_caregiver(patient, caregiver, status="accepted")` creates a `users.models.PatientCaregiverLink`.

- [ ] **Step 1: Write failing tests in `tests/test_models.py`**

```python
def test_signal_is_unique_per_patient_kind_key(self):
    p = make_patient()
    CoordinationSignal.objects.create(patient=p, kind="crisis", level="urgent", key="a")
    with self.assertRaises(IntegrityError):
        CoordinationSignal.objects.create(patient=p, kind="crisis", level="urgent", key="a")

def test_same_key_for_another_kind_is_allowed(self): ...  # kind="risk_up", key="a" saves

def test_admin_is_read_only(self):
    for model in (CoordinationSignal, CoordinationRun):
        ma = admin.site._registry[model]
        self.assertFalse(ma.has_add_permission(rf_request))
        self.assertFalse(ma.has_change_permission(rf_request))
        self.assertFalse(ma.has_delete_permission(rf_request))
```

- [ ] **Step 2: Run, expect failure** — `manage.py test coordination.tests.test_models` → import error (no app).
- [ ] **Step 3: Implement the app, models and admin; add to `INSTALLED_APPS`; `manage.py makemigrations coordination`.** The admin follows `audit/admin.py`'s read-only pattern.
- [ ] **Step 4: Run, expect pass** — same command; also `manage.py makemigrations --check --dry-run` prints "No changes detected".
- [ ] **Step 5: Commit** — `git commit -m "feat(coordination): app with signal and run models"`

---

### Task 2: Policy and detectors

**Files:**
- Create: `coordination/policy.py`, `coordination/detectors.py`, `tests/test_policy.py`, `tests/test_detectors.py`

**Interfaces:**
- Consumes: Task 1 models and factories.
- Produces (`policy.py`):
  - `LOOKBACK_DAYS = 7`, `SKIP_THRESHOLD = 3`
  - `LEVELS: dict[str, str]`: `crisis` and `risk_critical` → `"urgent"`, the rest → `"notable"`.
  - `AUDIENCES: dict[str, frozenset[str]]`, from the spec's table:
    - `crisis`, `risk_critical`, `adherence_drop`, `high_distress` → `{patient, caregiver, doctor}`
    - `risk_up`, `lab_out_of_range` → `{patient, doctor}`
    - `therapy_summary` → `{caregiver, doctor}`
  - `URGENT_TITLES = {"crisis": "Urgent: crisis support", "risk_critical": "Urgent: risk is now critical"}`, `DIGEST_TITLE = "Daily care summary"`
  - `def select(signals: list[CoordinationSignal], reason: str) -> tuple[list, list]` returns `(urgent, notable)`; `reason == "event"` always returns an empty `notable`.
  - `def roles_payload(signals, *, has_doctor: bool, has_caregivers: bool) -> dict[str, list[dict] | None]`, with keys `patient`, `caregiver`, `doctor`. A role's value is `[{"kind": s.kind, "facts": s.facts[role]}]` for each signal whose `facts` has that role. It is `None` when no signal is addressed to that role, when the doctor is missing (`doctor`), or when no caregivers are accepted (`caregiver`).
  - `def urgent_title(signals) -> str` returns the title of the first kind in `("crisis", "risk_critical")` that is present.
- Produces (`detectors.py`):
  - `@dataclass(frozen=True) class Detected: kind: str; key: str; facts: dict[str, dict]`. `facts` holds only the roles in `AUDIENCES[kind]`.
  - `def detect_all(patient, now: datetime) -> list[Detected]` calls each detector with `since = now - timedelta(days=LOOKBACK_DAYS)` and `now`.
  - One function per kind, each `(patient, since: datetime, now: datetime) -> list[Detected]`:
    - `detect_crisis`: `PsychologyCrisisEvent` rows with `acknowledged_at` null and `created_at >= since`. Key is the event id.
    - `detect_risk`: `RiskAssessment` rows with `assessed_at >= since`, newest first, compared with the previous assessment of any age (none counts as `low`). Emits `risk_critical` if the newest is `critical` and the previous is not; emits `risk_up` if the newest is `high` and the previous is `low`. Key is the newest assessment's id.
    - `detect_lab_out_of_range`: `PatientLabResult` rows with `is_out_of_range=True` and `coalesce(observed_at, created_at) >= since`. Key is the lab id.
    - `detect_adherence_drop`: skipped `ExerciseSession` rows with `scheduled_for >= since`, plus skipped `Meal` rows whose date (`wellness_plan.week_start + day_index` days) is on or after `since.date()`. Fires when the total is at least `SKIP_THRESHOLD`. Key is `f"{iso_year}-W{iso_week:02d}"` of `now`.
    - `detect_high_distress`: the latest `EmotionAssessment` with `assessed_at >= since` and `distress_level` in `{high, crisis}`. Key is the assessment id.
    - `detect_therapy_summary`: `PsychologySession` rows with `ended_at >= since` and a non-null `session_summary_json`. Key is `session_id`.
  - Per-role facts:
    - **Doctor and patient** get the specifics: tier, score, drivers, lab name/value/unit/range, skip counts, emotion, distress level. The doctor also gets the summary's themes, techniques and risk flags.
    - **Caregiver** facts may only use the keys `{"themes", "skips", "distress", "tier_label"}`. `tier_label` is `"critical"` only, with no score.

- [ ] **Step 1: Write failing tests**
  - `test_detectors.py`, one class per detector:
    - `test_fires`: create a qualifying row; expect exactly one `Detected` with the right `kind` and `key`.
    - `test_does_not_fire`: a non-qualifying row returns `[]`. Cases: an acknowledged crisis; high→critical gives `risk_critical` but low→low gives nothing; an in-range lab; 2 skips; moderate distress; a session that hasn't ended.
    - `test_old_data_is_ignored`: a qualifying row 8 days old returns `[]`.
    - `test_facts_only_for_audience`: `set(d.facts) == AUDIENCES[d.kind]`.
    - `test_caregiver_facts_are_restricted` (one test over all kinds): for every `Detected` from a fully populated patient, `set(d.facts.get("caregiver", {})) <= {"themes", "skips", "distress", "tier_label"}`, and no caregiver value contains the score, the lab value or the summary text.
  - `test_policy.py`:

```python
def test_event_selects_urgent_only(self):
    urgent, notable = select([sig("crisis"), sig("risk_up")], "event")
    assert [s.kind for s in urgent] == ["crisis"] and notable == []

def test_digest_selects_both(self): ...  # ["crisis"], ["risk_up"]

def test_roles_payload_drops_missing_recipients(self):
    p = roles_payload([sig("crisis")], has_doctor=False, has_caregivers=False)
    assert p["doctor"] is None and p["caregiver"] is None and p["patient"][0]["kind"] == "crisis"

def test_roles_payload_skips_roles_outside_audience(self):
    p = roles_payload([sig("therapy_summary")], has_doctor=True, has_caregivers=True)
    assert p["patient"] is None

def test_urgent_title_prefers_crisis(self):
    assert urgent_title([sig("risk_critical"), sig("crisis")]) == "Urgent: crisis support"
```

- [ ] **Step 2: Run, expect failure** — `manage.py test coordination.tests.test_policy coordination.tests.test_detectors`
- [ ] **Step 3: Implement `policy.py` and `detectors.py`** with the signatures above. Use the ORM only.
- [ ] **Step 4: Run, expect pass** (same command).
- [ ] **Step 5: Commit** — `git commit -m "feat(coordination): detectors and policy"`

---

### Task 3: Templates and the compose client (Django)

**Files:**
- Create: `coordination/templates.py`, `coordination/compose.py`, `tests/test_compose.py`

**Interfaces:**
- Consumes: `policy.roles_payload` output shape.
- Produces:
  - `templates.render(urgency: str, roles: dict[str, list[dict] | None]) -> dict[str, str | None]`: one string per non-null role, from `TEXT[(kind, role)]` lines joined with a space. Opening line: `"Daily care summary:"` for digest, none for urgent.
  - The crisis lines must be exactly:
    - patient: "You are not alone. Please reach out to your care team or someone you trust right now, and contact emergency services if you are in immediate danger."
    - caregiver: "A crisis signal was detected in your family member's therapy session. Please check in with them now and help them contact their care team or emergency services if needed."
    - doctor: "A crisis was detected in the patient's AI therapy session. Please review and contact the patient promptly."
  - Every other line is plain English, one sentence, and uses no values from `facts`.
  - `compose.compose(patient_id: int, urgency: str, roles: dict) -> tuple[dict[str, str | None], str]` returns `(texts, "llm" | "template")`.
    - It POSTs `{AI_SERVICE_URL}/agent/compose` with `json={"patient_id", "urgency", "roles"}`, header `X-Internal-Key`, and `timeout=COMPOSE_TIMEOUT[urgency]`, where `COMPOSE_TIMEOUT = {"urgent": 30.0, "digest": 60.0}` lives in `policy.py`.
    - It accepts the response only when status is 200, the requested roles (non-null) map to non-empty strings, and every other role is null.
    - Anything else, including an exception, falls back to `templates.render`, logs a warning with the reason (not the response body), and returns `"template"`.

- [ ] **Step 1: Write failing tests (`tests/test_compose.py`, patching `coordination.compose.httpx.post`)**

```python
def test_llm_text_is_used(self):          # 200 + valid body -> (body, "llm"); URL, header, timeout asserted
def test_timeout_falls_back_to_templates(self):   # side_effect httpx.ReadTimeout -> source == "template", texts non-empty for requested roles
def test_503_falls_back_to_templates(self):
def test_invalid_response_falls_back_to_templates(self):  # 200 with {"patient": ""} or an extra "doctor" text when doctor=None
def test_urgent_timeout_is_30_and_digest_60(self):
def test_crisis_template_text(self):
    texts = templates.render("urgent", {"patient": [{"kind": "crisis", "facts": {}}], "caregiver": None, "doctor": None})
    assert texts["patient"].startswith("You are not alone.") and texts["doctor"] is None
```

- [ ] **Step 2: Run, expect failure** — `manage.py test coordination.tests.test_compose`
- [ ] **Step 3: Implement `templates.py` and `compose.py`.**
- [ ] **Step 4: Run, expect pass.**
- [ ] **Step 5: Commit** — `git commit -m "feat(coordination): compose client with template fallback"`

---

### Task 4: FastAPI `POST /agent/compose`

**Files:**
- Create: `backend/fastapi_ai/agent/compose.py`, `backend/fastapi_ai/tests/test_agent_compose.py`
- Modify: `backend/fastapi_ai/agent/schemas.py` (add the new models; old ones stay until Task 7), `backend/fastapi_ai/agent/router.py` (add the route)

**Interfaces:**
- Produces:
  - `schemas.SignalIn(kind: str, facts: dict)`
  - `schemas.ComposeRequest(patient_id: int, urgency: Literal["urgent", "digest"], roles: dict[Literal["patient", "caregiver", "doctor"], list[SignalIn] | None])`
  - `schemas.ComposeResponse(patient: str | None = None, caregiver: str | None = None, doctor: str | None = None)`
  - `compose.ComposeInvalid(Exception)`
  - `async def compose.compose(req: ComposeRequest) -> ComposeResponse`. It makes one `llm.achat("large", [system, user], user_id=None if req.urgency == "urgent" else req.patient_id, feature="care_compose", temperature=0.3, max_tokens=1024, response_format={"type": "json_object"})` call. The system prompt states:
    - the per-role tone: patient up to 2 sentences, caregiver up to 3, doctor up to 4;
    - "use only the facts given", "do not diagnose or invent values", "caregiver text speaks only of themes";
    - output JSON with exactly the requested role keys.

    It raises `ComposeInvalid` when the JSON is invalid, a requested role is missing or empty, a non-requested role has text, or any text is over 1,200 characters.
  - Route: `@router.post("/compose", response_model=ComposeResponse)` on the existing `router` (already `Depends(require_internal_key)`). It maps `ComposeInvalid` to `HTTPException(502)`. `AIUnavailable` and `AIQuotaExceeded` go through the existing handlers in `core/llm_http.py` (503, 429).

- [ ] **Step 1: Write failing tests (`test_agent_compose.py`)**, using `TestClient(app)` with `settings.internal_api_key` monkeypatched to `"k"` and `llm.achat` faked:

```python
def test_returns_only_requested_roles(...):     # roles patient+doctor -> 200, caregiver is None
def test_urgent_skips_daily_cap(...):           # captured kwargs user_id is None; digest -> 5
def test_missing_role_is_502(...):              # LLM omits "doctor"
def test_extra_role_is_502(...):                # LLM writes caregiver text when caregiver=None
def test_over_long_text_is_502(...):            # 1201 chars
def test_gateway_down_is_503(...):              # achat raises llm.AIUnavailable
def test_requires_internal_key(...):            # no header -> 401
def test_prompt_carries_only_role_facts(...):   # caregiver facts {"themes": ["sleep"]}; doctor facts {"score": 0.91}; the caregiver block of the user prompt does not contain "0.91"
```

- [ ] **Step 2: Run, expect failure** — `pytest -q tests/test_agent_compose.py`
- [ ] **Step 3: Implement the schemas, `compose.py` and the route.** The user prompt lists each requested role with its own signals' JSON under a `ROLE: <name>` heading, so the last test can check the caregiver block.
- [ ] **Step 4: Run, expect pass.** Also run `pytest -q tests/test_event_loop.py`: the new async route must only await `llm.achat`.
- [ ] **Step 5: Commit** — `git commit -m "feat(agent): stateless compose endpoint"`

---

### Task 5: `evaluate` service, Celery tasks, beat and command

**Files:**
- Create: `coordination/service.py`, `coordination/tasks.py`, `coordination/management/commands/run_care_digest.py` (plus the package `__init__.py` files), `tests/test_service.py`, `tests/test_tasks.py`
- Modify: `backend/django_app/core/settings.py` (`CELERY_BEAT_SCHEDULE`: add `"care-digest-daily": {"task": "coordination.digest_all", "schedule": crontab(hour=8, minute=0)}`; leave `coordinate-all-nightly` until Task 7)

**Interfaces:**
- Consumes: `detectors.detect_all`, `policy.select / roles_payload / urgent_title / LEVELS / DIGEST_TITLE`, `compose.compose`.
- Produces:
  - `service.Superseded(Exception)`
  - `service.evaluate(patient_id: int, reason: str, *, now: datetime | None = None) -> CoordinationRun`:
    1. Create a run with status `running`.
    2. For each `Detected`, call `CoordinationSignal.objects.get_or_create(patient, kind, key, defaults={level: LEVELS[kind], facts})`.
    3. Load the unsent signals and `select` them by reason. If both lists are empty, the run is `nothing_to_send`: no HTTP call.
    4. Care team:
       - the doctor is the first `PatientDoctorLink.doctor`;
       - caregivers are `PatientCaregiverLink` rows with `status="accepted"`.
    5. Compose `urgent` and `notable` separately (each only if non-empty).
    6. Inside `transaction.atomic()`:
       - `select_for_update()` the chosen signal ids. If any has `sent_at`, raise `Superseded` after marking the run `superseded` (outside the rolled-back block).
       - Write one `HealthAlert` per text for the patient and the doctor: `severity="critical"`, title `urgent_title(...)` for urgent; `severity="info"`, title `DIGEST_TITLE` for digest. All have `status="active"`, `triggered_at=now` and `agent_audience` set.
       - Write one `FamilyUpdate(source="agent")` per accepted caregiver per caregiver text.
       - Write one `CrisisEscalation(status="open", physician=doctor or None, summary=<doctor urgent text, or the crisis doctor template if there is no doctor>)` per `crisis` signal.
       - Set `sent_at=now, run=run` and finish the run: `sent`, `messages_sent=<rows written, escalations excluded>`. `composed_by` is `template` if any compose returned `template`, else `llm`.
    7. Any other exception: mark the run `failed` with `error=type(exc).__name__` and re-raise.
  - Task `coordination.evaluate`: `@shared_task(name="coordination.evaluate", **AI_TASK_OPTIONS) def evaluate_task(self, patient_id: int, reason: str = "event") -> None`. On `Superseded`: `raise self.retry(countdown=60)`. It does not catch other exceptions (Celery logs them).
  - Task `coordination.digest_all`: `@shared_task(name="coordination.digest_all") def digest_all() -> int` calls `evaluate_task.delay(pk, "digest")` for every `User` with `role="patient", is_active=True` and returns the count.
  - Command `run_care_digest [--patient ID]`: with `--patient`, `evaluate_task.delay(ID, "digest")`; otherwise `digest_all.delay()`.

- [ ] **Step 1: Write failing tests**
  - `tests/test_service.py`, patching `coordination.service.compose` to return per-role text and `"llm"`:

```python
def test_crisis_event_messages_everyone_and_escalates(self):
    # patient + linked doctor + accepted caregiver + unacknowledged crisis event
    run = evaluate(p.pk, "event")
    assert run.status == "sent"
    assert HealthAlert.objects.filter(patient=p, agent_audience="patient", severity="critical").count() == 1
    assert HealthAlert.objects.filter(patient=p, agent_audience="doctor").count() == 1
    assert FamilyUpdate.objects.filter(patient=p, caregiver=cg, source="agent").count() == 1
    assert CrisisEscalation.objects.get(patient=p).physician == doc

def test_event_run_leaves_notable_for_digest(self):      # risk_up only -> nothing_to_send, signal saved with sent_at None
def test_digest_sends_notable_once_per_role(self):        # adherence_drop + lab_out_of_range -> one patient alert, title "Daily care summary", severity "info"
def test_second_run_sends_nothing(self):                  # evaluate twice; compose called once; second run nothing_to_send
def test_no_signals_makes_no_http_call(self):
def test_crisis_without_care_team_still_escalates(self):  # no doctor/caregiver: patient alert + escalation physician None
def test_pending_caregiver_is_not_a_recipient(self):      # link status "pending" -> no FamilyUpdate
def test_template_source_is_recorded(self):               # compose returns "template" -> run.composed_by == "template"
def test_concurrent_send_is_superseded(self):
    # patch compose so that, while it runs, the same signals get sent_at set (simulating another run's commit)
    with self.assertRaises(Superseded): evaluate(p.pk, "event")
    assert CoordinationRun.objects.latest("started_at").status == "superseded"
    assert HealthAlert.objects.filter(patient=p).count() == 0
def test_detector_error_marks_run_failed(self):           # patch detect_all to raise -> run.status == "failed", error == "RuntimeError"
```

  - `tests/test_tasks.py`:
    - `test_superseded_retries_after_60s`: patch `service.evaluate` to raise `Superseded`, assert `retry` is called with `countdown=60`.
    - `test_digest_all_enqueues_each_active_patient`: 2 active patients, 1 inactive, 1 doctor; expect `delay` called twice with `"digest"`.
    - `test_beat_schedule_has_daily_digest`: `CELERY_BEAT_SCHEDULE["care-digest-daily"]` has task `coordination.digest_all` and `crontab(hour=8, minute=0)`.
    - `test_command_one_patient` and `test_command_all`.

- [ ] **Step 2: Run, expect failure** — `manage.py test coordination`
- [ ] **Step 3: Implement `service.py`, `tasks.py`, the command and the beat entry.**
- [ ] **Step 4: Run, expect pass** — `manage.py test coordination`, then `make contract` (the beat task must be registered).
- [ ] **Step 5: Commit** — `git commit -m "feat(coordination): evaluate service, tasks, daily digest"`

---

### Task 6: Switch the publishers

**Files:**
- Modify:
  - `backend/fastapi_ai/core/jobs.py` (replace `COORDINATE_PATIENT` with `COORDINATION_EVALUATE = "coordination.evaluate"` in `PUBLISHED_TASKS`)
  - `backend/fastapi_ai/psychology/repositories.py` (crisis: `enqueue(COORDINATION_EVALUATE, event.patient_id, "event")`; delete `spawn_therapy_session_coordination`; update the module docstring)
  - `backend/fastapi_ai/psychology/session_memory.py` (delete `_schedule_post_therapy_coordination` and its two calls)
  - `backend/fastapi_ai/monitoring/services/fusion_service.py:196` (after `persist_risk_assessment` returns an id: `enqueue(COORDINATION_EVALUATE, user_id, "event")`)
  - `backend/django_app/nutrition/views.py` (delete `_maybe_trigger_agent_on_skip`, its two calls and the `coordinate_patient` import)
- Test: `backend/fastapi_ai/tests/test_jobs.py`, `backend/django_app/monitoring/tests/test_tasks.py` (delete `NutritionSkipEnqueueTests`), a new fusion-service test in `backend/fastapi_ai/tests/test_jobs.py`

**Interfaces:**
- Consumes: the task name `coordination.evaluate` (Task 5).
- Produces: `core.jobs.COORDINATION_EVALUATE`.

- [ ] **Step 1: Update and write tests**
  - `test_jobs.py`:
    - replace `COORDINATE_PATIENT` with `COORDINATION_EVALUATE` and `"crisis"` with `"event"`;
    - delete `test_therapy_session_coordination_enqueues`;
    - add `test_risk_assessment_enqueues_evaluate`: patch `fusion_service.predict_for_patient` → `{}`, `fetch_previous_tier` → `"low"`, `persist_risk_assessment` → `42`, `persist_health_alert` → `None` and `fusion_service.enqueue` → `MagicMock`; call `refresh_tier_for_patient(7)`; expect `enqueue.assert_called_once_with("coordination.evaluate", 7, "event")`;
    - add `test_no_enqueue_when_assessment_not_saved` (persist returns `None`).
  - `test_session_memory`, if it asserts on the therapy hook: remove that assertion.
  - A Django test: a skipped meal no longer enqueues anything. Add `test_skip_enqueues_nothing` to `nutrition`'s tests, or keep it in `monitoring/tests/test_tasks.py`, patching `core.ai_tasks.transaction.on_commit` and asserting it is not called.
- [ ] **Step 2: Run, expect failure** — `pytest -q tests/test_jobs.py` and `manage.py test monitoring nutrition`.
- [ ] **Step 3: Make the code changes above.**
- [ ] **Step 4: Run, expect pass** — the same commands, then `make contract` (`test_task_names.py` must find `coordination.evaluate` registered).
- [ ] **Step 5: Commit** — `git commit -m "feat: crisis and risk assessments publish coordination.evaluate; skips and therapy end no longer trigger runs"`

---

### Task 7: Remove the old pipeline

**Files:**
- Delete: `backend/fastapi_ai/agent/orchestrator.py`, `data_access.py`, `cooldown.py`, `agents/` (whole folder), `backend/django_app/monitoring/management/commands/run_coordination_agent.py`
- Modify:
  - `backend/fastapi_ai/agent/router.py`: only the compose route remains; update the module docstring.
  - `backend/fastapi_ai/agent/schemas.py`: only `SignalIn`, `ComposeRequest`, `ComposeResponse`.
  - `backend/django_app/monitoring/tasks.py`: delete `run_coordinate_all`, `coordinate_patient`, `coordinate_all`. Delete the file if nothing else is left in it, and check that `core/celery.py` autodiscovery does not require it.
  - `backend/django_app/monitoring/models.py`: delete `AgentCoordinationRun`, then `makemigrations monitoring` (a new `0009_delete_agentcoordinationrun.py`).
  - `backend/django_app/core/settings.py`: delete the `coordinate-all-nightly` beat entry.
  - `backend/fastapi_ai/tests/test_event_loop.py:36-37,121`: remove `"data_access"` from `BLOCKING_ROOTS`, `BLOCKING_DOTTED` (set to `set()`), and `ROOT / "agent" / "orchestrator.py"` from the scanned files.
  - `backend/fastapi_ai/tests/test_alert_agent_gateway.py`: delete the risk-reasoner tests (from `_ctx` through the crisis test); keep the alert-generator tests and drop the now-unused imports.
  - `backend/django_app/monitoring/tests/test_tasks.py`: delete `CoordinationTaskTests` and `CoordinationCommandTests`; keep `EnqueueAfterCommitTests` and the `is_transient` test.
  - `frontend/lib/api/schema/fastapi.json`, `frontend/lib/api/fastapi.d.ts`: regenerate with `make api-schema`.

- [ ] **Step 1: Delete and edit as listed.**
- [ ] **Step 2: Check nothing still refers to the removed names** — `git grep -n -e "coordinate_patient" -e "coordinate_all" -e "AgentCoordinationRun" -e "run_coordination" -e "data_access" -e "risk_reasoner" -- backend frontend ':!docs'` prints only migration files (`0007_agentcoordinationrun.py` and the new `0009`).
- [ ] **Step 3: Run the full suites**
  - `cd backend/django_app && ../.venv/Scripts/python.exe manage.py test` → OK
  - `cd backend/django_app && ../.venv/Scripts/python.exe manage.py makemigrations --check --dry-run` → "No changes detected"
  - `cd backend/fastapi_ai && ../.venv/Scripts/python.exe -m pytest -q` → all pass
  - `make contract` → all pass. The SQL contract no longer sees the removed statements.
  - `cd backend && .venv/Scripts/python.exe -m ruff check .` → clean
  - `make api-schema`, then `git status` shows only the two regenerated frontend files changed, and `cd frontend && pnpm exec tsc --noEmit && pnpm test` passes.
- [ ] **Step 4: Commit** — `git commit -m "refactor: remove the old coordination orchestrator, cooldown table and /coordinate routes"`

---

### Task 8: Docs

**Files:**
- Modify:
  - `backend/fastapi_ai/agent/agent_architecture.md`: rewrite as a short page covering the compose endpoint contract, the role-scoped facts rule and the `user_id` rule, with a pointer to `django_app/coordination/`.
  - `backend/ARCHITECTURE.md`: lines 28, 64, 79, 90, 129, 196, 207. The agent is now Django `coordination` plus FastAPI `agent` (compose only). Remove "agent dispatch" from the raw-psycopg debt row.
  - `AGENTS.md`, "Where things are going": add a line for the care-coordination redesign with links to the spec and plan, marked implemented.
- Create: `backend/django_app/coordination/README.md`: the flow diagram from the spec §1, the signal table from §2, and how to run `run_care_digest`.

- [ ] **Step 1: Make the edits.** Every repo path cited in a non-`docs/superpowers` Markdown file must exist.
- [ ] **Step 2: Run the docs guard** — `cd backend/fastapi_ai && ../.venv/Scripts/python.exe -m pytest -q tests/test_doc_paths.py` → pass.
- [ ] **Step 3: Commit** — `git commit -m "docs: care coordination runs in Django; the agent only composes"`
