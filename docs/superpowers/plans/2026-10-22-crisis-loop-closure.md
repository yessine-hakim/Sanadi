# Crisis Loop Closure Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Doctors see, claim and close crisis and review-requested cases; closing a patient's last case lifts the therapy lock.

**Architecture:** `clinical.CrisisEscalation` becomes the case record. Coordination opens cases (crisis and the new `review_requested` signal), a 5-minute beat sweep re-enqueues lost urgent work, and a Django `PATCH` closes a case and does every side effect in one transaction. FastAPI only raises the lock and enqueues; its `crisis/ack` and `clear-gate` routes are removed.

**Tech Stack:** Django 5 + DRF + drf-spectacular, Celery beat, FastAPI + psycopg pool, Next.js 16 + TanStack Query + next-intl, Vitest.

**Spec:** [docs/superpowers/specs/2026-10-22-crisis-loop-closure-design.md](../specs/2026-10-22-crisis-loop-closure-design.md)

## Global Constraints

- Branch `feat/crisis-loop-closure`. Commit messages carry no AI attribution.
- Never run tests or migrations against the dev database. Django tests create their own test DB; contract tests use `sanadi_contract`.
- Do not paste raw pytest failure output into reports; summarise.
- FastAPI SQL is literal (`DYNAMIC_SQL` stays empty); `contract_tests/test_sql_schema_contract.py` checks it against the migrated schema.
- FastAPI publishes only through `core/jobs.enqueue`; task name `coordination.evaluate` is already in `PUBLISHED_TASKS`.
- Patient access for doctors goes through `users/access.py` (`can_access_patient_documents`, `patient_ids_for_doctor` + `record_scope_access`) so it is audited.
- A doctor counts only when `DoctorProfile.is_verified` is true (`users/doctor_scope.py`).
- Resolution note: required to close, at most 2000 characters after `strip()`.
- Sweep schedule: every 5 minutes. Lookback: `coordination.policy.LOOKBACK_DAYS` (7).
- Fixed copy (exact):
  - `("review_requested", "patient")`: "A member of your care team will look at your recent sessions before your next one."
  - `("review_requested", "doctor")`: "The session summary asked for a clinician review before this patient's next AI session."
  - `("no_doctor", "patient")`: "You don't have a doctor linked yet. Link one in Care Circle so someone can follow up."
  - `URGENT_TITLES["review_requested"]`: "Urgent: clinician review requested"
- New frontend screens read through `frontend/lib/queries/` hooks; query keys include the resource owner id.

## Review Focus

- An unverified doctor (linked, `is_verified=False`) must see an empty case list and get 403 on `PATCH`. Test in Task 4.
- A whitespace-only note must be rejected with 400, not stored as an empty close. Test in Task 4.
- A patient with both a crisis case and a review case stays locked after only one closes. Test in Task 4.
- The sweep must skip acknowledged events and events older than the lookback, or it enqueues forever. Test in Task 3.
- A lock raised again after a close (new `physician_review_requested_at`) must open a new case even though an old sent signal exists. Test in Task 2.

## Spec deviations found while planning

- **The therapy screen does not show `block_reason`.** `ensureSessionStarted` returns `null` and `beginSession` shows "Session could not start. Please try again." Task 7 adds a patient notice. The spec's "No patient-side UI" line is corrected in Task 8.
- **No component test harness exists** (`frontend/**/*.test.tsx` is empty; query tests target option builders). Panel behaviour is tested through `updateCaseOptions` and a pure `caseActions(status)` helper; the rest is the manual check.

## File map

| File | Responsibility |
|---|---|
| `backend/django_app/clinical/models.py` | case fields |
| `backend/django_app/clinical/cases.py` (new) | `update_case`: the transition and close side effects |
| `backend/django_app/clinical/api_schemas.py` (new) | `ClinicalCaseSerializer`, `ClinicalCaseListSerializer`, `ClinicalCaseUpdateSerializer` |
| `backend/django_app/clinical/views_cases.py` (new) | `ClinicalCaseListView`, `ClinicalCaseDetailView` |
| `backend/django_app/clinical/admin.py` | `CrisisEscalationAdmin` filters |
| `backend/django_app/monitoring/models.py` | `HealthAlert.run` |
| `backend/django_app/psychology/models.py` + migrations | `physician_review_requested_at`, backfill |
| `backend/django_app/coordination/{models,policy,templates,detectors,service,tasks}.py` | new kind, detector, case fields, no-doctor line, sweep |
| `backend/fastapi_ai/psychology/{repositories,session_memory,router,schemas,service}.py` | `request_physician_review`; removals |
| `frontend/lib/clinical-cases-api.ts` (new) | typed client calls |
| `frontend/lib/queries/{keys,clinical}.ts` | `clinicalKeys`, hooks, options |
| `frontend/components/clinical/open-cases-panel.tsx` (new) | the panel |
| `frontend/app/[locale]/dashboard/{clinical,psychology}/page.tsx` | wiring; blocked notice |

---

### Task 1: Schema changes

**Files:**
- Modify: `backend/django_app/clinical/models.py:5-36`, `backend/django_app/monitoring/models.py` (`HealthAlert`), `backend/django_app/psychology/models.py:10-27`, `backend/django_app/coordination/models.py:39-46`
- Create: migrations via `makemigrations` (clinical `0005`, monitoring `0010`, psychology `0007` + `0008_backfill_review_requested_at`, coordination `0002`)
- Test: `backend/django_app/psychology/tests/test_backfill_review_requested_at.py`

**Interfaces:**
- Produces:
  - `CrisisEscalation.Kind` (`CRISIS="crisis"`, `REVIEW_REQUESTED="review_requested"`); fields `kind` (max_length 24, default `crisis`), `crisis_event` (`OneToOneField("psychology.PsychologyCrisisEvent", null=True, blank=True, on_delete=SET_NULL, related_name="escalation")`), `run` (`ForeignKey("coordination.CoordinationRun", null=True, blank=True, on_delete=SET_NULL, related_name="escalations")`), `closed_by` (`ForeignKey(AUTH_USER_MODEL, null=True, blank=True, on_delete=SET_NULL, related_name="closed_crisis_escalations")`), `resolution_note` (`TextField(blank=True)`).
  - `HealthAlert.run` (`ForeignKey("coordination.CoordinationRun", null=True, blank=True, on_delete=SET_NULL, related_name="alerts")`).
  - `PsychologyProfile.physician_review_requested_at` (`DateTimeField(null=True, blank=True)`).
  - `CoordinationSignal.Kind.REVIEW_REQUESTED = "review_requested", "Review requested"`.
  - `backfill(apps, schema_editor)` in `psychology/migrations/0008_backfill_review_requested_at.py`.

- [ ] **Step 1: Write the failing backfill test**

```python
import importlib
from django.apps import apps
from django.test import TestCase
from coordination.tests.factories import make_patient
from psychology.models import PsychologyProfile

backfill = importlib.import_module("psychology.migrations.0008_backfill_review_requested_at").backfill


class BackfillTests(TestCase):
    def test_sets_request_time_only_on_locked_profiles(self):
        locked = PsychologyProfile.objects.create(user=make_patient(), physician_review_required=True)
        free = PsychologyProfile.objects.create(user=make_patient())
        backfill(apps, None)
        locked.refresh_from_db(); free.refresh_from_db()
        assert locked.physician_review_requested_at == locked.updated_at
        assert free.physician_review_requested_at is None
```

- [ ] **Step 2: Run it; expect an import error**

Run: `cd backend/django_app && ../.venv/Scripts/python.exe manage.py test psychology.tests.test_backfill_review_requested_at`
Expected: FAIL (`ModuleNotFoundError`).

- [ ] **Step 3: Add the fields, run `makemigrations clinical monitoring psychology coordination`, then `makemigrations psychology --empty -n backfill_review_requested_at`**

`backfill` filters `physician_review_required=True, physician_review_requested_at__isnull=True` and does `.update(physician_review_requested_at=F("updated_at"))` on the historical model; `RunPython(backfill, RunPython.noop)`.

- [ ] **Step 4: Run the test and the migrations check**

Run: `../.venv/Scripts/python.exe manage.py test psychology.tests.test_backfill_review_requested_at` → PASS
Run: `../.venv/Scripts/python.exe manage.py makemigrations --check --dry-run` → "No changes detected"

- [ ] **Step 5: Commit** — `feat(clinical): case fields on CrisisEscalation, alert run link, review request time`

---

### Task 2: Coordination opens cases

**Files:**
- Modify: `backend/django_app/coordination/policy.py`, `templates.py`, `detectors.py`, `service.py`
- Test: `backend/django_app/coordination/tests/test_detectors.py`, `test_service.py`

**Interfaces:**
- Consumes: Task 1 fields.
- Produces:
  - `policy.LEVELS["review_requested"] = "urgent"`; `AUDIENCES["review_requested"] = frozenset({"patient", "doctor"})`; `URGENT_TITLES["review_requested"]` (Global Constraints). Keep `crisis` first in `URGENT_TITLES` so a mixed batch is titled as a crisis.
  - `templates.TEXT` entries for `("review_requested", "patient")`, `("review_requested", "doctor")`, `("no_doctor", "patient")`.
  - `detectors.detect_review_requested(patient, since, now) -> list[Detected]`, added to `DETECTORS`.
  - `service._run` sets `HealthAlert.run`, and on cases `kind`, `crisis_event_id` (crisis: `signal.key`), `run`, `physician`.

- [ ] **Step 1: Write the failing tests**

`test_detectors.py`:
```python
def test_review_requested_keyed_by_request_time(self):
    at = self.now - timedelta(days=30)  # no lookback window
    PsychologyProfile.objects.create(user=self.patient, physician_review_required=True, physician_review_requested_at=at)
    [found] = detect_review_requested(self.patient, self.now - timedelta(days=7), self.now)
    assert (found.kind, found.key) == ("review_requested", at.isoformat())
    assert found.facts == {"patient": {}, "doctor": {"source": "session_summary"}}

def test_review_not_requested_when_unlocked_or_no_time(self):
    PsychologyProfile.objects.create(user=self.patient, physician_review_required=True)
    assert detect_review_requested(self.patient, self.now, self.now) == []
```

`test_service.py` (`EvaluateTests`):
```python
def review(self, at=None):
    PsychologyProfile.objects.update_or_create(user=self.p, defaults={
        "physician_review_required": True, "physician_review_requested_at": at or self.now})

def test_crisis_case_links_event_and_run(self):
    self.team(); event = self.crisis()
    run = evaluate(self.p.pk, "event")
    esc = CrisisEscalation.objects.get(patient=self.p)
    assert (esc.kind, esc.crisis_event_id, esc.run_id) == ("crisis", event.id, run.pk)
    assert set(HealthAlert.objects.filter(patient=self.p).values_list("run_id", flat=True)) == {run.pk}

def test_review_request_opens_review_case_without_caregiver(self):
    self.team(); self.review()
    evaluate(self.p.pk, "event")
    esc = CrisisEscalation.objects.get(patient=self.p)
    assert (esc.kind, esc.crisis_event_id, esc.physician) == ("review_requested", None, self.doc)
    assert not FamilyUpdate.objects.filter(patient=self.p).exists()
    assert HealthAlert.objects.get(patient=self.p, agent_audience="patient").title == "Urgent: clinician review requested"

def test_new_request_time_opens_new_case(self):
    self.review(self.now - timedelta(days=2)); evaluate(self.p.pk, "event")
    self.review(self.now); evaluate(self.p.pk, "event")
    assert CrisisEscalation.objects.filter(patient=self.p, kind="review_requested").count() == 2

def test_no_doctor_line_for_crisis_and_review_only(self):
    self.crisis(); evaluate(self.p.pk, "event")
    msg = HealthAlert.objects.get(patient=self.p, agent_audience="patient").message
    assert msg.endswith(templates.TEXT[("no_doctor", "patient")])

def test_no_doctor_line_absent_when_doctor_linked(self):
    self.team(); self.crisis(); evaluate(self.p.pk, "event")
    msg = HealthAlert.objects.get(patient=self.p, agent_audience="patient").message
    assert templates.TEXT[("no_doctor", "patient")] not in msg

def test_no_doctor_line_absent_for_risk_critical(self):
    RiskAssessment.objects.create(patient=self.p, tier="critical", score=0.9, assessed_at=self.now)
    evaluate(self.p.pk, "event")
    msg = HealthAlert.objects.get(patient=self.p, agent_audience="patient").message
    assert templates.TEXT[("no_doctor", "patient")] not in msg
```

- [ ] **Step 2: Run them; expect failures**

Run: `cd backend/django_app && ../.venv/Scripts/python.exe manage.py test coordination`
Expected: the new tests FAIL (`ImportError` for `detect_review_requested`, then assertion errors).

- [ ] **Step 3: Implement**

- `detect_review_requested`: read `PsychologyProfile.objects.filter(user=patient, physician_review_required=True, physician_review_requested_at__isnull=False).first()`; return `[]` when none.
- `service._run`, in the per-batch loop after the safety-line guard: if `doctor is None` and the batch has a `crisis` or `review_requested` signal and `texts["patient"]` lacks the no-doctor line, append it with a space (same guard shape as the safety line, applied to template and LLM text).
- In the send transaction: pass `run=run` to every `HealthAlert.objects.create`; create a case for every signal whose kind is `crisis` or `review_requested`, with `kind=s.kind`, `crisis_event_id=s.key if s.kind == "crisis" else None`, `run=run`, and summary `texts["doctor"] or templates.TEXT[(s.kind, "doctor")]`.

- [ ] **Step 4: Run the coordination tests**

Run: `../.venv/Scripts/python.exe manage.py test coordination` → all PASS (existing tests unchanged).

- [ ] **Step 5: Commit** — `feat(coordination): review-requested cases, case links, no-doctor line`

---

### Task 3: Urgent sweep

**Files:**
- Modify: `backend/django_app/coordination/tasks.py`, `backend/django_app/core/settings.py:170-173`
- Test: `backend/django_app/coordination/tests/test_tasks.py`

**Interfaces:**
- Consumes: Task 2 signal keys (crisis: `str(event.id)`; review: `physician_review_requested_at.isoformat()`).
- Produces: `@shared_task(name="coordination.urgent_sweep") def urgent_sweep() -> int` (number of patients enqueued); beat entry `"urgent-sweep": {"task": "coordination.urgent_sweep", "schedule": crontab(minute="*/5")}`.

- [ ] **Step 1: Write the failing tests**

```python
@patch("coordination.tasks.evaluate_task.delay")
def test_sweep_enqueues_unsent_crisis_and_review(self, delay):
    a, b, c = make_patient(), make_patient(), make_patient()
    PsychologyCrisisEvent.objects.create(patient=a, probability=0.9, action_taken="x")
    PsychologyProfile.objects.create(user=b, physician_review_required=True, physician_review_requested_at=timezone.now())
    PsychologyProfile.objects.create(user=c)  # unlocked
    assert urgent_sweep() == 2
    assert sorted(call.args for call in delay.call_args_list) == sorted([(a.pk, "event"), (b.pk, "event")])

@patch("coordination.tasks.evaluate_task.delay")
def test_sweep_skips_sent_acknowledged_and_old(self, delay):
    p = make_patient()
    sent = PsychologyCrisisEvent.objects.create(patient=p, probability=0.9, action_taken="x")
    CoordinationSignal.objects.create(patient=p, kind="crisis", level="urgent", key=str(sent.id), sent_at=timezone.now())
    PsychologyCrisisEvent.objects.create(patient=p, probability=0.9, action_taken="x", acknowledged_at=timezone.now())
    old = PsychologyCrisisEvent.objects.create(patient=p, probability=0.9, action_taken="x")
    PsychologyCrisisEvent.objects.filter(pk=old.pk).update(created_at=timezone.now() - timedelta(days=8))
    assert urgent_sweep() == 0
    delay.assert_not_called()

def test_sweep_is_scheduled_every_five_minutes(self):
    entry = settings.CELERY_BEAT_SCHEDULE["urgent-sweep"]
    assert entry["task"] == "coordination.urgent_sweep"
    assert entry["schedule"] == crontab(minute="*/5")
```

Also cover: a review profile whose key already has a sent `review_requested` signal is skipped.

- [ ] **Step 2: Run; expect `ImportError`**

Run: `../.venv/Scripts/python.exe manage.py test coordination.tests.test_tasks` → FAIL.

- [ ] **Step 3: Implement `urgent_sweep`**

Collect patient ids from the two queries in the spec ("Backstop sweep"); dedupe; `evaluate_task.delay(pk, "event")` for each; return the count. Sent-signal keys are fetched once per kind as a set and compared in Python.

- [ ] **Step 4: Run** — `manage.py test coordination` → PASS.

- [ ] **Step 5: Commit** — `feat(coordination): 5-minute urgent sweep backstop`

---

### Task 4: Case API

**Files:**
- Create: `backend/django_app/clinical/cases.py`, `api_schemas.py`, `views_cases.py`; `backend/django_app/clinical/tests/test_cases_api.py`
- Modify: `backend/django_app/clinical/urls.py`, `admin.py:5-8`, `backend/django_app/core/api_schema.py:7-21`

**Interfaces:**
- Consumes: Task 1 fields; `HealthAlert.run`.
- Produces:
  - `cases.InvalidTransition(Exception)`, `cases.AlreadyClosed(Exception)`.
  - `cases.update_case(case_id: int, user, status: str, note: str, *, now: datetime | None = None) -> CrisisEscalation`: locks the row, raises `AlreadyClosed` if closed, `InvalidTransition` for `in_review` from `in_review`; on `closed` runs the four side effects of the spec's "Closing a case".
  - `cases.case_payload(case) -> dict` with keys `id, patient_id, patient_name, kind, status, summary, physician_name, created_at` (`patient_name` = username, as the other clinical views; `physician_name` = `get_full_name() or username`, or `None`).
  - Routes: `path("clinical/cases", ClinicalCaseListView.as_view(), name="clinical-cases")`, `path("clinical/cases/<int:pk>", ClinicalCaseDetailView.as_view(), name="clinical-case-detail")`.
  - `ALLOWED_OPERATIONS` += `("GET", "/api/v1/clinical/cases")`, `("PATCH", "/api/v1/clinical/cases/{id}")`.
  - Serializers: `ClinicalCaseSerializer` (fields above; `kind`/`status` as `ChoiceField`, `physician_name` `allow_null`), `ClinicalCaseListSerializer` (`items`, `total`), `ClinicalCaseUpdateSerializer` (`status: ChoiceField(["in_review", "closed"])`, `note: CharField(required=False, allow_blank=True, trim_whitespace=True, max_length=2000)`); a `validate` that requires a non-empty note when `status == "closed"`.

- [ ] **Step 1: Write the failing tests**

Fixture: verified doctor (`DoctorProfile.objects.create(user=doc, is_verified=True)`), linked patient, a crisis event, a `CoordinationRun`, two active `HealthAlert`s with that run, and a case with `kind="crisis"`, `crisis_event`, `run`; profile locked. Use `APIRequestFactory` + `force_authenticate` as `test_medications_api.py`.

| Test | Assertion |
|---|---|
| `test_list_returns_open_and_in_review_for_scope` | closed and other-doctor cases absent; item keys equal the payload keys |
| `test_list_records_scope_access` | an `AuditEvent` with `patient_id=patient.pk`, `outcome="allowed"` exists |
| `test_list_forbidden_for_patient_and_caregiver` | 403 |
| `test_unverified_doctor_sees_nothing_and_cannot_patch` | list `items == []`; PATCH 403 |
| `test_mark_in_review` | 200, `status == "in_review"`, lock still set, alerts still active |
| `test_in_review_twice_is_400` | 400 |
| `test_close_requires_note` | `note` missing → 400; `note="   "` → 400; 2001 chars → 400 |
| `test_close_side_effects` | case closed with `closed_by`, `closed_at`, `resolution_note`; event `acknowledged_at` set; both alerts `resolved` with `resolved_at`; profile unlocked |
| `test_close_keeps_alerts_while_sibling_case_from_run_open` | second open case on the same run → alerts stay `active` |
| `test_close_keeps_lock_while_other_case_open` | an open `review_requested` case for the patient → lock stays |
| `test_close_twice_is_409` | 409 |
| `test_unknown_case_is_404` | 404 |
| `test_unlinked_doctor_is_403_and_audited` | 403; `AuditEvent` with `outcome="denied"` |
| `test_old_row_without_event_or_run_closes` | 200; lock cleared |
| `test_failure_while_unlocking_rolls_back` | call `update_case` directly with `clinical.cases.PsychologyProfile.objects.filter` patched to raise `RuntimeError`; `assertRaises(RuntimeError)`; case still `open`, event `acknowledged_at` still null, alerts still `active` |

- [ ] **Step 2: Run; expect failures** — `manage.py test clinical.tests.test_cases_api` → FAIL (import errors).

- [ ] **Step 3: Implement `cases.py`, serializers, views, urls, admin, allowlist**

- List view: doctors only (`role != "doctor"` → 403); `_assigned_patient_ids` from `views_clinical_support.py`; `status__in=["open", "in_review"]`, `select_related("patient", "physician")`, `order_by("-created_at")[:100]`; `@extend_schema(responses=ClinicalCaseListSerializer)`.
- Detail view `patch`: doctors only; `get_object_or_404`; `can_access_patient_documents(user, case.patient_id)` → 403; validate with `ClinicalCaseUpdateSerializer` → 400; map `AlreadyClosed` → 409, `InvalidTransition` → 400; `@extend_schema(request=ClinicalCaseUpdateSerializer, responses=ClinicalCaseSerializer)`.
- `update_case` wraps everything in `transaction.atomic()` with `select_for_update()`.
- `CrisisEscalationAdmin`: `list_display = ("id", "patient", "kind", "status", "physician", "created_at")`, `list_filter = ("status", "kind", ("physician", admin.EmptyFieldListFilter))`; replace the bare `admin.site.register(CrisisEscalation)`.

- [ ] **Step 4: Run** — `manage.py test clinical coordination psychology` → PASS. Ruff: `cd backend && .venv/Scripts/python.exe -m ruff check .` → clean.

- [ ] **Step 5: Commit** — `feat(clinical): doctors list and close crisis cases`

---

### Task 5: FastAPI raises review requests; ack and clear-gate removed

**Files:**
- Modify: `backend/fastapi_ai/psychology/repositories.py:292-318,630-655`, `session_memory.py:63-68,129-132`, `router.py:16,23,234-253`, `schemas.py:108-116`, `service.py:342-354`
- Modify: `backend/fastapi_ai/tests/test_doctor_scope.py:57-60` (delete `test_crisis_ack_requires_patient_id` and its import)
- Test: `backend/fastapi_ai/tests/test_jobs.py`, `backend/fastapi_ai/tests/test_review_request.py` (new)

**Interfaces:**
- Produces: `repositories.request_physician_review(pool: Any, patient_id: int) -> None`. One literal `UPDATE psychology_psychologyprofile SET physician_review_required = true, physician_review_requested_at = NOW() AT TIME ZONE 'utc', updated_at = NOW() AT TIME ZONE 'utc' WHERE user_id = %s` after `ensure_psychology_profile`; commit; then `enqueue(COORDINATION_EVALUATE, patient_id, "event")`.
- Removed: `acknowledge_crisis_event`, `clear_physician_review_required`, `PsychologyService.acknowledge_crisis`, `PsychologyService.clear_physician_gate`, `CrisisAckRequest`, `PhysicianClearGateRequest`, routes `POST /crisis/ack` and `POST /physician/clear-gate`.

- [ ] **Step 1: Write the failing tests**

In `test_jobs.py`, same `_Pool`/`_Cursor` fakes as `test_crisis_store_enqueues_instead_of_thread`:
```python
def test_review_request_sets_time_and_enqueues(monkeypatch):
    enqueue = MagicMock()
    monkeypatch.setattr(repositories, "enqueue", enqueue)
    monkeypatch.setattr(repositories, "ensure_psychology_profile", lambda pool, pid: None)
    _Cursor.calls.clear()
    repositories.request_physician_review(_Pool(), 9)
    sql, params = _Cursor.calls[-1]
    assert "physician_review_requested_at" in sql and params == (9,)
    enqueue.assert_called_once_with(jobs.COORDINATION_EVALUATE, 9, "event")
```

`test_review_request.py`:
```python
@pytest.mark.parametrize("suffix", ["/crisis/ack", "/physician/clear-gate"])
def test_removed_routes_are_gone(suffix):
    from psychology.router import router
    assert not any(r.path.endswith(suffix) for r in router.routes)
```
Plus a test that `run_session_consolidation` returning `requires_physician_review=True` makes the deferred consolidation function call `request_physician_review(pool, patient_id)` (monkeypatch it in `psychology.repositories`, as `test_crisis_over_cap.py:49` does for the setter).

- [ ] **Step 2: Run; expect failures**

Run: `cd backend/fastapi_ai && ../.venv/Scripts/python.exe -m pytest -q tests/test_jobs.py tests/test_review_request.py` → FAIL.

- [ ] **Step 3: Implement**

Add `request_physician_review`; `session_memory.py` calls it instead of `set_physician_review_required(pool, patient_id, True)` (the crisis path in `service.py:390-392` keeps `set_physician_review_required`, so a crisis opens only a crisis case). Delete the removed symbols; drop the `test_doctor_scope.py` test.

- [ ] **Step 4: Run all FastAPI tests and the contract tests**

Run: `../.venv/Scripts/python.exe -m pytest -q` → PASS.
Run (repo root, Docker up): `make contract` → PASS (the new `UPDATE` passes `test_sql_schema_contract.py` after Task 1's migration).

- [ ] **Step 5: Commit** — `feat(psychology): summary-raised review opens a case; remove crisis ack and clear-gate`

---

### Task 6: Regenerate API types; drop dead frontend calls

**Files:**
- Modify: `frontend/lib/api/schema/django.json`, `frontend/lib/api/schema/fastapi.json`, `frontend/lib/api/django.d.ts`, `frontend/lib/api/fastapi.d.ts` (generated)
- Modify: `frontend/lib/psychology-api.ts:201-219` (delete `acknowledgeCrisisEvent`, `clearPhysicianSessionGate`)

- [ ] **Step 1: Regenerate** — `make api-schema` (repo root). Expected: Django schema gains `/api/v1/clinical/cases` and `/api/v1/clinical/cases/{id}`; FastAPI schema loses the two routes.
- [ ] **Step 2: Delete the two functions; type-check** — `cd frontend && pnpm exec tsc --noEmit` → no errors.
- [ ] **Step 3: Commit** — `chore(api): regenerate schemas for clinical cases`

---

### Task 7: Doctor panel and patient notice

**Files:**
- Create: `frontend/lib/clinical-cases-api.ts`, `frontend/lib/queries/clinical.ts`, `frontend/lib/queries/clinical.test.ts`, `frontend/components/clinical/open-cases-panel.tsx`
- Modify: `frontend/lib/queries/keys.ts`, `frontend/app/[locale]/dashboard/clinical/page.tsx:40-68,82-126`, `frontend/app/[locale]/dashboard/psychology/page.tsx:61-76,241-248`, `frontend/messages/{en,fr,ar}.json`

**Interfaces:**
- Consumes: Task 6 types `components['schemas']['ClinicalCase']`, `['ClinicalCaseList']`, `['ClinicalCaseUpdate']`.
- Produces:
  - `clinical-cases-api.ts`: `listClinicalCases(): Promise<ClinicalCaseList>`, `updateClinicalCase(id: number, body: ClinicalCaseUpdate): Promise<ClinicalCase>` via `djangoApi` + `unwrap`, as `audit-api.ts`.
  - `keys.ts`: `clinicalKeys = { cases: (doctorId: string) => ['clinical', 'cases', doctorId] as const }`.
  - `clinical.ts`: `casesQueryOptions(doctorId)`, `updateCaseOptions(client: QueryClient, doctorId: string, onChanged?: () => void)` (`mutationFn: (v: { id: number; status: 'in_review' | 'closed'; note?: string }) => updateClinicalCase(...)`; `onSuccess` invalidates `clinicalKeys.cases(doctorId)` then calls `onChanged`), `useClinicalCases(doctorId)`, `useUpdateClinicalCase(doctorId, onChanged)`, `caseActions(status): { markInReview: boolean; close: boolean }` (`open` → both; `in_review` → close only).
  - `OpenCasesPanel({ doctorId, onChanged }: { doctorId: string; onChanged: () => void })`.

- [ ] **Step 1: Write the failing tests** (`clinical.test.ts`, style of `wellness.test.ts`)

```ts
it('keys cases by doctor', () => {
  expect(clinicalKeys.cases('5')).toEqual(['clinical', 'cases', '5'])
})
it('allows in-review only from open', () => {
  expect(caseActions('open')).toEqual({ markInReview: true, close: true })
  expect(caseActions('in_review')).toEqual({ markInReview: false, close: true })
})
it('invalidates the case list and calls onChanged after an update', async () => {
  const client = new QueryClient()
  const invalidate = vi.spyOn(client, 'invalidateQueries')
  const onChanged = vi.fn()
  await updateCaseOptions(client, '5', onChanged).onSuccess!()
  expect(invalidate).toHaveBeenCalledWith({ queryKey: ['clinical', 'cases', '5'] })
  expect(onChanged).toHaveBeenCalledOnce()
})
```

- [ ] **Step 2: Run** — `cd frontend && pnpm test -- lib/queries/clinical` → FAIL.

- [ ] **Step 3: Implement the API module, keys, hooks, panel, wiring, strings**

- Panel: `Card` titled `t('openCasesTitle')`; empty state `t('noOpenCases')`; per row: patient name, `Badge` with `t('caseKindCrisis')`/`t('caseKindReview')`, status `t('caseStatusOpen')`/`t('caseStatusInReview')`, summary, `toLocaleString()` time, `t('caseUnassigned')` when `physician_name` is null. Buttons from `caseActions`. "Close…" toggles an inline `Textarea` (`t('caseCloseNote')`, `maxLength={2000}`) with `t('caseConfirmClose')` (disabled while `note.trim()` is empty or the mutation is pending) and `t('caseCancel')`. Mutation errors show inline in `text-destructive`. No `window.confirm`.
- Clinical page: get `doctorId` from `useAuth()` (`String(user?.id ?? '')`); extract a `loadSummary` `useCallback` that calls `getClinicalSummary().then(setSummary)`; render `<OpenCasesPanel doctorId={doctorId} onChanged={loadSummary} />` after the stat cards grid.
- Psychology page: in `ensureSessionStarted`, when `payload.allowed === false && payload.physician_review_required`, set `blockedForReviewRef.current = true` (reset to `false` on every call); in `beginSession`, when `!sid`, show `t('reviewRequiredNotice')` if the ref is set, else the existing message.
- Strings — `clinical`: `openCasesTitle` "Open cases", `noOpenCases` "No open cases.", `caseKindCrisis` "Crisis", `caseKindReview` "Review requested", `caseStatusOpen` "Open", `caseStatusInReview` "In review", `caseUnassigned` "Unassigned", `caseMarkInReview` "Mark in review", `caseClose` "Close…", `caseCloseNote` "Resolution note", `caseConfirmClose` "Confirm close", `caseCancel` "Cancel". `psychology.reviewRequiredNotice` "Your care team needs to review your recent sessions before your next one. If you need help now, contact your doctor or emergency services." Translate each into `fr.json` and `ar.json` with identical keys.

- [ ] **Step 4: Run the frontend checks**

Run: `cd frontend && pnpm lint && pnpm test && pnpm exec tsc --noEmit && pnpm build` → all pass.

- [ ] **Step 5: Commit** — `feat(clinical): open cases panel; patient sees why therapy is paused`

---

### Task 8: Docs and the end-to-end check

**Files:**
- Modify: `backend/django_app/coordination/README.md` (signal table row for `review_requested`, the sweep, case fields), `backend/Psychology Architecture.md:200,225-226,240` (lock lifted by closing the Django case; routes removed), `docs/superpowers/specs/2026-10-22-crisis-loop-closure-design.md` ("Doctor screen" last line and Assumptions: the therapy screen now shows a notice), `AGENTS.md` (gap-fix line: A implemented, plan link)

- [ ] **Step 1: Update the docs as listed.**
- [ ] **Step 2: Full backend suite** — `cd backend/django_app && ../.venv/Scripts/python.exe manage.py test` → PASS; `cd backend/fastapi_ai && ../.venv/Scripts/python.exe -m pytest -q` → PASS; `make contract` → PASS; `cd backend && .venv/Scripts/python.exe -m ruff check .` → clean.
- [ ] **Step 3: Manual loop** (`make db-up`, `make backend-local`, worker, `pnpm dev`; demo accounts): as a patient, send a crisis message → session ends with the safety reply; starting again shows the review notice. As the linked verified doctor, the case appears in "Open cases" and the critical count is ≥ 1 → "Mark in review" → "Close…" with a note → the row disappears and the count drops. As the patient, a new session starts.
- [ ] **Step 4: Commit** — `docs: crisis loop closure in coordination and psychology docs`
