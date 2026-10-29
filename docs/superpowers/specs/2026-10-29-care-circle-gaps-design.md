# Care circle gaps: design

Date: 2026-10-29. Status: proposed. Plan: [2026-10-29-care-circle-gaps.md](../plans/2026-10-29-care-circle-gaps.md).

## Why

A review of the care circle module (`backend/django_app/carecircle/`, the care-circle, appointments and schedule pages) found gaps that break the demo story:

1. A doctor never sees the visits patients book with them. `CareCircleAppointmentsView` refuses doctors, and `/dashboard/schedule` only edits working hours.
2. Two booking systems exist. The explicit-slot one (`AppointmentSlot`, six endpoints, six frontend functions) has no UI caller. It also skips the overlap check against direct bookings, so a slot booking can double-book a doctor.
3. Nothing sets an appointment's outcome. `COMPLETED` is never set, doctors cannot cancel, and a cancellation does not say who cancelled.
4. Patients can browse every caregiver on the platform (name and username), and the doctor list exposes license numbers. Caregiver and doctor avatars are fetched from `api.dicebear.com` with the person's name in the URL, which sends names to a third party.
5. Links are hard to recover: a rejected invitation cannot be re-sent, a caregiver cannot leave a care circle, and unlinking a doctor leaves future visits with that doctor scheduled.
6. Family updates only flow one way. Caregivers cannot post one, and patients never see the feed.

## Goals

- A doctor sees their visits (recent and upcoming) and records the outcome of each: completed, no-show, or cancelled.
- One booking path: the availability-based one (`book-direct`). The explicit-slot system is deleted.
- Every cancellation records who cancelled and when; patients and caregivers see it.
- Patients invite a caregiver by exact username or email, never by browsing a directory.
- A rejected invitation can be re-sent; a caregiver can leave; unlinking a doctor cancels the future visits with that doctor.
- Caregivers post short notes to the patient's feed, and the patient sees the feed.

## Non-goals

- Appointment reminders. `reminder_sent` stays unused until gap B (notifications) gives reminders a channel.
- Rescheduling (cancel and book again).
- Notifying anyone of bookings, cancellations or invitations (gap B).
- Patients posting notes to the feed (needs an author field; `FamilyUpdate.caregiver` means the recipient for agent updates).
- Moving the care-circle and appointments pages to TanStack Query. Only the new doctor agenda uses `lib/queries/`.
- Per-doctor time zones. Slots stay in `TIME_ZONE` (`Africa/Tunis`).

## Anti-goals

- A doctor changing a visit that is not theirs, or a caregiver posting to a patient they are not an accepted caregiver of.
- An invite lookup that guesses: an identifier matching more than one caregiver matches none.
- Losing appointment history: removing the slot system drops `AppointmentSlot` rows and `Appointment.booking_slot`, never `Appointment` rows.

## Design

### Booking: one path

Delete `AppointmentSlot`, `Appointment.booking_slot`, the views `MyAppointmentSlotsView`, `MyAppointmentSlotDetailView`, `MyAppointmentSlotsBulkView`, `BookableSlotsView`, `BookAppointmentView`, their routes, their tests, the frontend functions and types for them, and the slot rows in `generate_synthetic_datasets`. `CancelAppointmentView` no longer clears `booking_slot`.

### Appointment outcome

`Appointment.Status` gains `NO_SHOW = "no_show"`. `Appointment` gains `cancelled_by` (FK to user, `SET_NULL`, nullable) and `cancelled_at` (nullable datetime). `_appointment_api_dict` adds `cancelled_at` (ISO or null) and `cancelled_by_name` (display name or null).

- Patient or caregiver cancel (existing endpoint): also sets `cancelled_by` and `cancelled_at`.
- Patient unlinks a doctor: in the same transaction, that patient's `scheduled` visits with that doctor that start after now become `cancelled`, `cancelled_by` the patient.

### Doctor appointments API (typed)

- `GET /api/v1/care-circle/doctor-appointments`: doctor only. The doctor's own appointments with `starts_at >= now - 30 days`, ordered by `starts_at` ascending, at most 200. Each item has the `_appointment_api_dict` shape. The distinct patient ids in the result are recorded with `record_scope_access` (as the clinical views do).
- `PATCH /api/v1/care-circle/doctor-appointments/{id}` with `{"status": "completed" | "no_show" | "cancelled"}`: doctor only; 404 unless the appointment's doctor is the caller. The row is locked. 409 unless it is `scheduled`. `completed` and `no_show` need `starts_at <= now` (409 "The visit has not started yet."). `cancelled` needs `starts_at > now` (409 "A visit that has started cannot be cancelled."), and sets `cancelled_by` and `cancelled_at`. Records `record_access(doctor, patient_id, allowed)`. Returns the updated item.
- Both go in `ALLOWED_OPERATIONS` with declared serializers, and `make api-schema` regenerates the types.

### Doctor agenda UI

The doctor's schedule page shows an agenda above the working-hours form, in three groups: **Needs an outcome** (scheduled, started), **Upcoming** (scheduled, not started), **Recent** (completed, no-show or cancelled). Rows show the patient, time and title. Needs-an-outcome rows offer Completed and No-show; upcoming rows offer Cancel (after a confirm). Data comes from a TanStack Query hook keyed by the doctor id; a mutation invalidates it on success and on error (a 409 means the row is stale). A visit "has started" when `starts_at <= now`, matching the backend.

Patients and caregivers see `no_show` with its own badge, and a cancelled visit shows who cancelled it.

### Care team

- `GET care-circle/available-caregivers` is deleted. `POST care-circle/my-caregiver` takes `{"identifier": "<username or email>"}`: trimmed, case-insensitive exact match on username or non-empty email among caregivers. Exactly one match is required; otherwise 404 "No caregiver found with that username or email."
- Inviting a caregiver whose link is `rejected` resets it to `pending` (`responded_at` cleared) and returns 200 with the link. A `pending` or `accepted` link still returns 409.
- `available-doctors` drops `license_number`.
- `DELETE /api/v1/care-circle/my-patients/{patient_id}` (typed): caregiver only; deletes the caller's `accepted` link to that patient; 204, or 404 if there is none.
- The patient's caregiver tab replaces the directory with an invite form (one text field). The caregiver's care-circle page gets a "Leave this care circle" action for the selected patient.
- Avatars stop using `api.dicebear.com` everywhere in the frontend; they show the initial (`AvatarFallback`).

### Family updates

- `POST /api/v1/care-circle/updates` (typed): caregiver only. Body `{"patient_id": int, "summary": str}`; `summary` is trimmed, required, at most 1000 characters. 403 unless `can_access_patient_documents(caregiver, patient_id)`. Creates a `human` update with `caregiver` = the caller and returns 201 with the same item shape the GET returns.
- The care-circle page loads the feed for patients too (the backend filter already hides other caregivers' agent updates), and caregivers get a note box above it.

## Calls I made (Claude), for review

- Deleting the slot system rather than fixing its overlap check: no UI uses it.
- `no_show` as a new status; the doctor window is the last 30 days plus everything upcoming, capped at 200.
- Doctors cannot cancel a visit that has started; patients keep the existing rule (any scheduled visit).
- Invite lookup reveals whether an identifier is a caregiver account. Accepted for a demo; the directory it replaces revealed more.
- Patients get no posting in the feed (non-goal above).
- The care-circle page stays on `useEffect` loaders; only the new agenda uses `lib/queries/`.
