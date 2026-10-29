# Care Circle Gaps Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Close the care circle gaps: doctors see and close out their visits, one booking path, cancellations are attributed, the caregiver directory goes, links can recover, and family updates flow both ways.

**Architecture:** All backend work is in the Django `carecircle` app (views stay hand-built dicts; new endpoints get declared serializers in `carecircle/api_schemas.py` and join `ALLOWED_OPERATIONS`). The new doctor agenda uses the typed client and a TanStack Query hook in `frontend/lib/queries/carecircle.ts`; the existing care-circle and appointments pages keep their `useEffect` loaders.

**Tech Stack:** Django + DRF + drf-spectacular, Next.js 16, TanStack Query 5, openapi-fetch typed client, Vitest, next-intl.

**Spec:** [docs/superpowers/specs/2026-10-29-care-circle-gaps-design.md](../specs/2026-10-29-care-circle-gaps-design.md)

## Global Constraints

- Branch `care-circle-gaps`. Commits carry no AI attribution (no `Co-Authored-By` for an AI, no "Generated with").
- Django tests: `cd backend/django_app && ../.venv/Scripts/python.exe manage.py test carecircle` against a `pgvector/pgvector:pg16` Postgres; never migrate or test against the dev database.
- After any change to an endpoint in `ALLOWED_OPERATIONS`: `make api-schema` from the repo root, commit `frontend/lib/api/schema/django.json` and `frontend/lib/api/django.d.ts`.
- `cd backend && .venv/Scripts/python.exe -m ruff check .` clean; `cd backend/django_app && ../.venv/Scripts/python.exe manage.py makemigrations --check --dry-run` clean after each migration task.
- Every new UI string goes in `frontend/messages/en.json`, `fr.json` and `ar.json` under `careCircle` (or the schedule page's existing namespace).
- Doctor PATCH error copy, verbatim: `"Only scheduled appointments can be changed."`, `"The visit has not started yet."`, `"A visit that has started cannot be cancelled."`. Invite lookup miss, verbatim: `"No caregiver found with that username or email."`.
- Do not paste raw pytest or Django test failure output into reports; summarise.

## Review Focus

- A doctor double-clicks Completed: the second PATCH must get 409, and the agenda must refetch rather than show an error on a row that is already done (Task 3 test `test_second_outcome_is_409`; Task 4 test that the mutation invalidates on error).
- A visit whose `starts_at` equals now: the backend treats it as started, and so must the agenda helper (Task 3 boundary test; Task 4 `agendaGroups` test at `now`).
- An invite typed with different case or surrounding spaces must still match; an email shared by two caregivers must match nobody (Task 5 tests `test_invite_identifier_is_trimmed_and_case_insensitive`, `test_invite_ambiguous_email_matches_nobody`).
- A patient unlinks a doctor who has both a past and a future visit: only the future scheduled one is cancelled (Task 2 `test_unlink_doctor_cancels_only_future_scheduled`).
- A note made only of spaces, or longer than 1000 characters, is refused with 400 (Task 6 `test_post_update_validation`).

---

### Task 1: Remove the explicit-slot booking system

**Files:**
- Modify: `backend/django_app/carecircle/models.py` (delete `AppointmentSlot`, `Appointment.booking_slot`)
- Create: `backend/django_app/carecircle/migrations/0007_remove_appointment_slots.py` (via `makemigrations carecircle --name remove_appointment_slots`)
- Modify: `backend/django_app/carecircle/views/appointments.py` (keep only `CancelAppointmentView`, drop `booking_slot` handling and the module docstring's slot text), `views/__init__.py`, `urls.py`, `views/common.py` (`_appointment_api_dict` drops `booking_slot_id`)
- Modify: `backend/django_app/carecircle/admin.py` if it registers `AppointmentSlot`
- Modify: `backend/django_app/clinical/management/commands/generate_synthetic_datasets.py:206-220` (create the `Appointment` without a slot)
- Modify: `backend/django_app/carecircle/tests/test_appointments.py` (delete slot tests; keep `FeedTests`; move the cancel coverage to a direct-booked appointment)
- Modify: `frontend/lib/carecircle-api.ts` (delete `DoctorAppointmentSlot`, `BookableSlot`, `booking_slot_id`, `listMyAppointmentSlots`, `createAppointmentSlot`, `bulkCreateAppointmentSlots`, `deleteAppointmentSlot`, `listBookableSlots`, `bookAppointment`)

**Interfaces:**
- Produces: `Appointment` without `booking_slot`; `_appointment_api_dict(appt) -> dict` without `booking_slot_id`. Routes `my-appointment-slots*`, `bookable-slots`, `book-appointment` return 404.

- [ ] **Step 1: Write the failing test** in `test_appointments.py`, class `RemovedRoutesTests(CareCircleTestCase)`:

```python
def test_slot_routes_are_gone(self):
    for path in ("my-appointment-slots", "bookable-slots", "book-appointment"):
        self.assertEqual(self.get(self.doctor, path).status_code, 404)

def test_cancel_scheduled_visit(self):
    start = timezone.now() + timedelta(days=1)
    appt = Appointment.objects.create(patient=self.patient, doctor=self.doctor, title="Visit", starts_at=start, ends_at=start + timedelta(minutes=30))
    r = self.post(self.patient, f"appointments/{appt.pk}/cancel")
    self.assertEqual((r.status_code, r.data["status"]), (200, "cancelled"))
    self.assertNotIn("booking_slot_id", r.data)
```

- [ ] **Step 2: Run** `manage.py test carecircle.tests.test_appointments` — Expected: FAIL (routes return 405/200, `booking_slot_id` present).
- [ ] **Step 3: Delete the slot model, views, routes, tests, seed slot rows and frontend functions listed above; generate migration 0007.** Grep `AppointmentSlot|booking_slot|bookable|bookAppointment\b` across `backend/django_app` and `frontend/{app,components,lib}` and leave no hits outside migrations.
- [ ] **Step 4: Run** `manage.py test carecircle clinical`, `makemigrations --check --dry-run`, ruff, and `cd frontend && pnpm exec tsc --noEmit` — Expected: all pass.
- [ ] **Step 5: Commit** `refactor(carecircle): remove the unused explicit-slot booking system`

---

### Task 2: Appointment outcome fields and cancel attribution

**Files:**
- Modify: `backend/django_app/carecircle/models.py` (`Status.NO_SHOW = "no_show", "No-show"`; `cancelled_by` FK `SET_NULL` null/blank `related_name="cancelled_appointments"`; `cancelled_at` nullable `DateTimeField`)
- Create: `backend/django_app/carecircle/migrations/0008_appointment_outcome.py`
- Modify: `views/common.py` (`_appointment_api_dict` adds `cancelled_at` ISO or `None`, `cancelled_by_name` via `_user_display` or `None` when unset); `views/appointments.py` (`CancelAppointmentView` sets both fields, selects `cancelled_by` in its refresh); `views/updates.py` (`CareCircleAppointmentsView` `select_related` adds `cancelled_by`); `views/team.py` (`MyDoctorDetailView.delete`)
- Modify: `frontend/lib/carecircle-api.ts` (`CareCircleAppointment.status` adds `'no_show'`; add `cancelled_at: string | null`, `cancelled_by_name: string | null`)
- Test: `backend/django_app/carecircle/tests/test_appointments.py`, `test_links.py`

**Interfaces:**
- Produces: `Appointment.Status.NO_SHOW`, `Appointment.cancelled_by`, `Appointment.cancelled_at`; item dict keys `cancelled_at`, `cancelled_by_name` (used by Tasks 3 and 4).

- [ ] **Step 1: Write the failing tests:**
  - `test_cancel_records_who_and_when` (test_appointments): caregiver cancels the patient's visit → `cancelled_by_name` is the caregiver's display name, `cancelled_at` is not None; a scheduled visit's item has both `None`.
  - `test_unlink_doctor_cancels_only_future_scheduled` (test_links): patient has a past scheduled visit, a future scheduled visit and a future completed visit with `self.doctor`, plus a future visit with another doctor; after `DELETE my-doctor/<link pk>` only the future scheduled visit with `self.doctor` is `cancelled` with `cancelled_by == self.patient`.
- [ ] **Step 2: Run** them — Expected: FAIL (`KeyError: 'cancelled_by_name'`, visit still scheduled).
- [ ] **Step 3: Implement.** In `MyDoctorDetailView.delete`, wrap the link delete and `Appointment.objects.filter(patient=request.user, doctor_id=link.doctor_id, status=SCHEDULED, starts_at__gt=now).update(status=CANCELLED, cancelled_by=request.user, cancelled_at=now)` in one `transaction.atomic()`. Generate migration 0008.
- [ ] **Step 4: Run** `manage.py test carecircle`, migrations check, ruff, `pnpm exec tsc --noEmit` — Expected: pass.
- [ ] **Step 5: Commit** `feat(carecircle): record who cancelled a visit; unlinking a doctor cancels future visits`

---

### Task 3: Doctor appointments API (typed)

**Files:**
- Create: `backend/django_app/carecircle/api_schemas.py` (`AppointmentSerializer`, `AppointmentListSerializer`, `DoctorAppointmentUpdateSerializer`, following `clinical/api_schemas.py`)
- Create: `backend/django_app/carecircle/views/doctor.py` (`DoctorAppointmentListView`, `DoctorAppointmentDetailView`)
- Modify: `views/__init__.py`, `urls.py` (`care-circle/doctor-appointments`, `care-circle/doctor-appointments/<int:pk>`), `backend/django_app/core/api_schema.py`
- Create: `backend/django_app/carecircle/tests/test_doctor_appointments.py`
- Regenerate: `frontend/lib/api/schema/django.json`, `frontend/lib/api/django.d.ts`
- Modify: `AGENTS.md` audit bullet ("Doctor scope reads in the clinical views, the dashboard overview and the doctor appointments list are also recorded")

**Interfaces:**
- Consumes: Task 2 fields and dict keys.
- Produces: `GET /api/v1/care-circle/doctor-appointments` → `{items: Appointment[], total}`; `PATCH /api/v1/care-circle/doctor-appointments/{id}` body `{status: "completed" | "no_show" | "cancelled"}` → `Appointment`. Schema component names `Appointment`, `AppointmentList`, `DoctorAppointmentUpdateRequest`.
- `AppointmentSerializer` fields mirror `_appointment_api_dict`: `id`, `patient_id`, `patient_name`, `doctor_name`, `caregiver_name`, `title`, `starts_at`, `ends_at`, `status` (choices `Appointment.Status.choices`), `reminder_sent`, `cancelled_at` (nullable), `cancelled_by_name` (nullable).

- [ ] **Step 1: Write the failing tests** (`DoctorAppointmentTests(CareCircleTestCase)`, with a helper `_visit(offset: timedelta, **kw)` creating an appointment for `self.patient` with `self.doctor`):
  - `test_list_is_doctor_only_and_own_visits`: patient/caregiver get 403; a second verified doctor's visit is absent; a visit 31 days ago is absent, one 29 days ago and one next week are present, ordered ascending.
  - `test_list_records_scope_access`: after the GET, `AuditEvent.objects.filter(actor_id=self.doctor.pk, patient_id=self.patient.pk, outcome="allowed").count() == 1`.
  - `test_outcome_rules`: future visit → `completed` 409 `"The visit has not started yet."`; `cancelled` 200 with `cancelled_by_name == "Dana Doc"`. Visit with `starts_at == now` (freeze with `unittest.mock.patch("django.utils.timezone.now")`) → `cancelled` 409 `"A visit that has started cannot be cancelled."`, `no_show` 200.
  - `test_second_outcome_is_409`: PATCH `completed` twice on a started visit → 200 then 409 `"Only scheduled appointments can be changed."`.
  - `test_other_doctors_visit_is_404` and `test_bad_status_is_400` (`"scheduled"` and `"bogus"`).
- [ ] **Step 2: Run** `manage.py test carecircle.tests.test_doctor_appointments` — Expected: FAIL (404 routes).
- [ ] **Step 3: Implement** both views with `permission_classes = [IsAuthenticated, IsDoctor]` and `@extend_schema` like `clinical/views_cases.py`. List: `record_scope_access(request.user, sorted({a.patient_id for a in rows}))`. Detail: `transaction.atomic()` + `select_for_update()` on `Appointment` filtered by `pk` and `doctor=request.user` (404 if missing), rules exactly as the spec, then `record_access(request.user, appt.patient_id, AuditEvent.Outcome.ALLOWED.value)`. Add the two operations to `ALLOWED_OPERATIONS`; run `make api-schema`.
- [ ] **Step 4: Run** the carecircle tests, `make contract`, ruff, and `git diff --stat frontend/lib/api` — Expected: tests pass; schema and types changed only by the new operations.
- [ ] **Step 5: Commit** `feat(carecircle): doctors list their visits and record outcomes`

---

### Task 4: Doctor agenda UI and outcome display

**Files:**
- Modify: `frontend/lib/carecircle-api.ts` (typed functions `listDoctorAppointments()` and `updateDoctorAppointment(id: number, status: DoctorAppointmentUpdate['status'])` using `djangoApi`/`unwrap` like `lib/clinical-cases-api.ts`; types `DoctorAppointment = components['schemas']['Appointment']`, `DoctorAppointmentUpdate = components['schemas']['DoctorAppointmentUpdateRequest']`)
- Modify: `frontend/lib/queries/keys.ts` (`appointmentKeys.doctor(doctorId: string) => ['appointments', 'doctor', doctorId]`)
- Create: `frontend/lib/queries/carecircle.ts`, `frontend/lib/queries/carecircle.test.ts`
- Create: `frontend/components/care-circle/doctor-agenda.tsx` (layout modelled on `components/clinical/open-cases-panel.tsx`)
- Modify: `frontend/app/[locale]/dashboard/schedule/page.tsx` (render `<DoctorAgenda />` above the availability form)
- Modify: `frontend/app/[locale]/dashboard/care-circle/page.tsx` and `appointments/page.tsx` (status badge variant and label for `no_show`; cancelled rows show "Cancelled by {name}" when `cancelled_by_name` is set)
- Modify: `frontend/messages/{en,fr,ar}.json`

**Interfaces:**
- Consumes: Task 3 operations and schema components.
- Produces in `lib/queries/carecircle.ts`:
  - `agendaGroups(items: DoctorAppointment[], now: Date): { needsOutcome: DoctorAppointment[]; upcoming: DoctorAppointment[]; recent: DoctorAppointment[] }` — started means `new Date(starts_at) <= now`; `recent` is every non-scheduled item, newest first; the other two keep ascending order.
  - `doctorAppointmentsQueryOptions(doctorId: string)`, `updateDoctorAppointmentOptions(client: QueryClient, doctorId: string)` (invalidates `appointmentKeys.doctor(doctorId)` in `onSettled`), `useDoctorAppointments(doctorId: string)`, `useUpdateDoctorAppointment(doctorId: string)`.

- [ ] **Step 1: Write the failing tests** in `carecircle.test.ts` (mock `@/lib/carecircle-api` as `clinical.test.ts` does): `appointmentKeys.doctor('5')` equals `['appointments', 'doctor', '5']`; `agendaGroups` puts a scheduled visit at exactly `now` in `needsOutcome`, one a minute later in `upcoming`, completed/no_show/cancelled in `recent` newest first; the update mutation invalidates the doctor key when it settles with an error.
- [ ] **Step 2: Run** `cd frontend && pnpm test lib/queries/carecircle.test.ts` — Expected: FAIL (module not found).
- [ ] **Step 3: Implement** the API functions, keys, query module and `DoctorAgenda` (three sections with empty states; Completed and No-show buttons on needs-outcome rows; Cancel on upcoming rows behind `window.confirm`; buttons disabled while the mutation is pending; errors through `lib/error-detail.ts`). Doctor id from `useAuth()` as the clinical panel does. Add the badge and "cancelled by" text and the i18n keys in all three locales.
- [ ] **Step 4: Run** `pnpm lint && pnpm test && pnpm exec tsc --noEmit && pnpm build` — Expected: pass. Open `/dashboard/schedule` as a seeded doctor and confirm the agenda lists the seeded visit.
- [ ] **Step 5: Commit** `feat(frontend): doctor agenda with visit outcomes; show no-shows and who cancelled`

---

### Task 5: Care team privacy and link recovery

**Files:**
- Modify: `backend/django_app/carecircle/views/team.py` (delete `AvailableCaregiversView`; `MyCaregiverView.post` takes `identifier`; re-invite after rejection; `AvailableDoctorsView` drops `license_number`; add `MyPatientLinkView`)
- Modify: `views/__init__.py`, `urls.py` (drop `available-caregivers`; add `care-circle/my-patients/<int:patient_id>`), `core/api_schema.py` (`("DELETE", "/api/v1/care-circle/my-patients/{patient_id}")`)
- Modify: `backend/django_app/carecircle/tests/test_links.py`
- Modify: `frontend/lib/carecircle-api.ts` (drop `AvailableCaregiver`, `listAvailableCaregivers`, `license_number`; `inviteCaregiver(identifier: string)`; typed `leaveCareCircle(patientId: number)` via `djangoApi.DELETE`)
- Modify: `frontend/app/[locale]/dashboard/care-circle/page.tsx` (`CaregiverTab` swaps the directory for an invite form: one `Input` + submit; caregiver header gets "Leave this care circle" behind `window.confirm`, then clears `patientId`)
- Modify: every `frontend/{app,components}` file with `api.dicebear.com` (delete the `AvatarImage` line, keep `AvatarFallback`)
- Modify: `frontend/messages/{en,fr,ar}.json`; regenerate API schema and types

**Interfaces:**
- Produces: `POST care-circle/my-caregiver {identifier}` → 201 new link, 200 re-invited link, 404 miss, 409 pending/accepted; `DELETE /api/v1/care-circle/my-patients/{patient_id}` → 204 or 404.

- [ ] **Step 1: Write the failing tests** in `test_links.py` (rewrite `test_invite_*` and `test_available_caregivers_excludes_any_link` to the new contract):
  - `test_invite_identifier_is_trimmed_and_case_insensitive`: `"  CC-CARE2 "` and the caregiver's email in upper case each invite `self.other_caregiver` (delete the link between the two calls).
  - `test_invite_ambiguous_email_matches_nobody`: two caregivers with `shared@example.com` → 404 `"No caregiver found with that username or email."`; a patient's username → 404; missing identifier → 400.
  - `test_reinvite_after_rejection`: rejected link → POST returns 200, status `pending`, `responded_at` None; POST again → 409.
  - `test_available_caregivers_route_is_gone` (404) and `test_available_doctors_hide_license_number`.
  - `test_caregiver_leaves`: `self.caregiver` DELETE `my-patients/<patient pk>` → 204 and the link is gone; again → 404; `self.patient` → 403; `self.other_caregiver` → 404.
- [ ] **Step 2: Run** `manage.py test carecircle.tests.test_links` — Expected: FAIL.
- [ ] **Step 3: Implement.** Lookup: `User.objects.filter(role=CAREGIVER).filter(Q(username__iexact=ident) | (Q(email__iexact=ident) & ~Q(email="")))[:2]`; anything but one row is the 404. `MyPatientLinkView` uses `IsCaregiver`, deletes `PatientCaregiverLink(caregiver=request.user, patient_id=patient_id, status=ACCEPTED)`, with `@extend_schema(responses={204: None})`. Run `make api-schema`. Then the frontend changes and i18n.
- [ ] **Step 4: Run** carecircle tests, `make contract`, ruff, and the full frontend command; `grep -r dicebear frontend/app frontend/components` returns nothing.
- [ ] **Step 5: Commit** `fix(carecircle): invite caregivers by username or email, allow re-invites and leaving, stop leaking names to dicebear`

---

### Task 6: Two-way family updates

**Files:**
- Modify: `backend/django_app/carecircle/api_schemas.py` (`FamilyUpdateSerializer` with `id`, `patient_id`, `patient_name`, `from_name`, `summary`, `created_at`, `source`; `FamilyUpdateCreateSerializer` with `patient_id` `IntegerField(min_value=1)`, `summary` `CharField(max_length=1000, trim_whitespace=True)`)
- Modify: `views/common.py` (move the GET item dict into `_update_api_dict(update: FamilyUpdate) -> dict`), `views/updates.py` (`CareCircleUpdatesView.post`), `core/api_schema.py` (`("POST", "/api/v1/care-circle/updates")`)
- Modify: `backend/django_app/carecircle/tests/test_appointments.py` (`FeedTests`)
- Modify: `frontend/lib/carecircle-api.ts` (typed `postCareCircleUpdate(patientId: number, summary: string)`), `frontend/app/[locale]/dashboard/care-circle/page.tsx` (load updates for patients too; caregiver note box with a 1000-character limit above the feed; prepend the returned item), `frontend/messages/{en,fr,ar}.json`
- Modify: `AGENTS.md` "Where things are going": care circle gaps implemented, with spec and plan links
- Regenerate API schema and types

**Interfaces:**
- Consumes: `can_access_patient_documents`, `IsCaregiver`.
- Produces: `POST /api/v1/care-circle/updates` → 201 `FamilyUpdate` item.

- [ ] **Step 1: Write the failing tests** in `FeedTests`:
  - `test_caregiver_posts_note`: 201, `source == "human"`, `from_name` is the caregiver's display name; the patient's GET then contains the summary.
  - `test_post_update_validation`: summary `"   "` → 400; 1001 characters → 400; missing `patient_id` → 400.
  - `test_post_update_permissions`: patient and doctor → 403; `self.other_caregiver` for `self.patient` → 403.
- [ ] **Step 2: Run** `manage.py test carecircle.tests.test_appointments` — Expected: FAIL (405).
- [ ] **Step 3: Implement** `post` with an inline role check like the GET's (non-caregivers get 403 `"Only caregivers can post updates."`), validation through `FamilyUpdateCreateSerializer`, access through `can_access_patient_documents`, and `@extend_schema(request=FamilyUpdateCreateSerializer, responses={201: FamilyUpdateSerializer})`. Run `make api-schema`. Then the frontend changes and i18n.
- [ ] **Step 4: Run** all Django tests for `carecircle`, `make contract`, ruff, and the full frontend command — Expected: pass. In the app, a caregiver posts a note and the patient sees it.
- [ ] **Step 5: Commit** `feat(carecircle): caregivers post notes to the care circle feed and patients see it`
