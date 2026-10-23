from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from audit.models import AuditEvent
from coordination.tests.factories import (
    link_caregiver,
    link_doctor,
    make_caregiver,
    make_doctor,
    make_patient,
)
from core.schema_testing import assert_conforms
from monitoring.api_schemas import (
    GlucoseImportResultSerializer,
    GlucoseListResponseSerializer,
    GlucoseReadingSerializer,
)
from monitoring.models import GlucoseReading
from users.models import DoctorProfile, PatientProfile

URL = "/api/v1/glucose"


def _client(user):
    client = APIClient()
    client.force_authenticate(user)
    return client


def _reading(patient, minutes_ago, mg_dl=100, **kw):
    return GlucoseReading(
        patient=patient, mg_dl=mg_dl, measured_at=timezone.now() - timedelta(minutes=minutes_ago), **kw
    )


class GlucoseWriteTests(TestCase):
    def setUp(self):
        self.patient = make_patient()
        self.doctor = make_doctor()
        DoctorProfile.objects.create(user=self.doctor, is_verified=True)
        link_doctor(self.patient, self.doctor)
        self.caregiver = make_caregiver()
        link_caregiver(self.patient, self.caregiver)

    def test_patient_creates_own_reading(self):
        res = _client(self.patient).post(URL, {"mg_dl": 110, "context": "fasting"}, format="json")
        self.assertEqual(res.status_code, 201)
        row = GlucoseReading.objects.get()
        self.assertEqual((row.patient, row.mg_dl, row.context, row.source), (self.patient, 110, "fasting", "manual"))
        assert_conforms(self, GlucoseReadingSerializer, res.json())

    def test_other_roles_cannot_write(self):
        for user in (self.doctor, self.caregiver):
            res = _client(user).post(URL, {"mg_dl": 110, "patient_id": self.patient.pk}, format="json")
            self.assertEqual(res.status_code, 403)
        self.assertEqual(GlucoseReading.objects.count(), 0)

    def test_invalid_values_are_400(self):
        client = _client(self.patient)
        future = (timezone.now() + timedelta(minutes=10)).isoformat()
        for body in ({"mg_dl": 19}, {"mg_dl": 601}, {"mg_dl": "abc"}, {}, {"mg_dl": 100, "measured_at": future}):
            self.assertEqual(client.post(URL, body, format="json").status_code, 400, body)
        self.assertEqual(GlucoseReading.objects.count(), 0)

    def test_duplicate_reading_is_409(self):
        client = _client(self.patient)
        body = {"mg_dl": 110, "measured_at": "2026-10-20T08:00:00+01:00"}
        self.assertEqual(client.post(URL, body, format="json").status_code, 201)
        self.assertEqual(client.post(URL, body, format="json").status_code, 409)

    def test_delete_own_row(self):
        row = GlucoseReading.objects.create(patient=self.patient, mg_dl=100, measured_at=timezone.now())
        self.assertEqual(_client(self.patient).delete(f"{URL}/{row.pk}").status_code, 204)
        self.assertEqual(GlucoseReading.objects.count(), 0)

    def test_severe_low_enqueues_a_coordination_event(self):
        with patch("coordination.tasks.evaluate_task.delay") as delay, self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(_client(self.patient).post(URL, {"mg_dl": 50}, format="json").status_code, 201)
        delay.assert_called_once_with(self.patient.pk, "event")

    def test_normal_or_old_reading_does_not_enqueue(self):
        old = (timezone.now() - timedelta(hours=30)).isoformat()
        with patch("coordination.tasks.evaluate_task.delay") as delay, self.captureOnCommitCallbacks(execute=True):
            client = _client(self.patient)
            for body in ({"mg_dl": 110}, {"mg_dl": 54}, {"mg_dl": 50, "measured_at": old}):
                self.assertEqual(client.post(URL, body, format="json").status_code, 201, body)
        delay.assert_not_called()

    def test_delete_newest_fasting_restores_older_value_on_profile(self):
        profile = PatientProfile.objects.create(user=self.patient)
        now = timezone.now()
        GlucoseReading.objects.create(
            patient=self.patient, mg_dl=95, measured_at=now - timedelta(days=2), context="fasting"
        )
        newest = GlucoseReading.objects.create(
            patient=self.patient, mg_dl=130, measured_at=now - timedelta(days=1), context="fasting"
        )
        client = _client(self.patient)
        self.assertEqual(client.post(URL, {"mg_dl": 140, "context": "fasting"}, format="json").status_code, 201)
        profile.refresh_from_db()
        self.assertEqual(profile.blood_glucose_level, 140)
        latest = GlucoseReading.objects.get(mg_dl=140)
        self.assertEqual(client.delete(f"{URL}/{latest.pk}").status_code, 204)
        profile.refresh_from_db()
        self.assertEqual(profile.blood_glucose_level, 130)
        self.assertEqual(client.delete(f"{URL}/{newest.pk}").status_code, 204)
        profile.refresh_from_db()
        self.assertEqual(profile.blood_glucose_level, 95)

    def test_sync_error_does_not_fail_a_saved_reading(self):
        with patch("monitoring.glucose_views.sync_profile", side_effect=RuntimeError("boom")):
            res = _client(self.patient).post(URL, {"mg_dl": 110, "context": "fasting"}, format="json")
        self.assertEqual(res.status_code, 201)
        self.assertEqual(GlucoseReading.objects.count(), 1)

    def test_sync_error_does_not_fail_a_delete(self):
        row = GlucoseReading.objects.create(
            patient=self.patient, mg_dl=100, measured_at=timezone.now(), context="fasting"
        )
        with patch("monitoring.glucose_views.sync_profile", side_effect=RuntimeError("boom")):
            res = _client(self.patient).delete(f"{URL}/{row.pk}")
        self.assertEqual(res.status_code, 204)

    def test_delete_other_patients_row_is_404(self):
        other = make_patient()
        row = GlucoseReading.objects.create(patient=other, mg_dl=100, measured_at=timezone.now())
        self.assertEqual(_client(self.patient).delete(f"{URL}/{row.pk}").status_code, 404)
        self.assertEqual(GlucoseReading.objects.count(), 1)

    def test_doctor_cannot_delete(self):
        row = GlucoseReading.objects.create(patient=self.patient, mg_dl=100, measured_at=timezone.now())
        self.assertEqual(_client(self.doctor).delete(f"{URL}/{row.pk}").status_code, 403)
        self.assertEqual(GlucoseReading.objects.count(), 1)


IMPORT_URL = f"{URL}/import"


def _csv(*rows: tuple[timedelta, int]) -> SimpleUploadedFile:
    """A CSV with one row per (age, mg/dL), times written in local time like a meter export."""
    lines = ["Timestamp,Glucose mg/dL"]
    lines += [f"{timezone.localtime(timezone.now() - age):%Y-%m-%dT%H:%M:00},{mg}" for age, mg in rows]
    return SimpleUploadedFile("export.csv", "\n".join(lines).encode(), content_type="text/csv")


def _upload(client, file, **data):
    return client.post(IMPORT_URL, {"file": file, **data}, format="multipart")


class GlucoseImportTests(TestCase):
    def setUp(self):
        self.patient = make_patient()
        self.client_ = _client(self.patient)
        self.rows = ((timedelta(days=3), 110), (timedelta(days=2), 120), (timedelta(days=1, hours=2), 130))

    def test_import_then_reimport_is_idempotent(self):
        res = _upload(self.client_, _csv(*self.rows))
        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertEqual(
            (body["imported"], body["skipped_duplicate"], body["rejected"], body["errors"]), (3, 0, 0, [])
        )
        assert_conforms(self, GlucoseImportResultSerializer, body)
        rows = GlucoseReading.objects.filter(patient=self.patient)
        self.assertEqual(set(rows.values_list("source", "context")), {("csv", "other")})
        self.assertEqual({str(b) for b in rows.values_list("import_batch", flat=True)}, {body["batch"]})

        again = _upload(self.client_, _csv(*self.rows)).json()
        self.assertEqual((again["imported"], again["skipped_duplicate"]), (0, 3))
        self.assertNotEqual(again["batch"], body["batch"])
        assert_conforms(self, GlucoseImportResultSerializer, again)
        self.assertEqual(GlucoseReading.objects.count(), 3)

    def test_libreview_non_glucose_rows_are_not_rejected(self):
        data = (Path(__file__).parent / "fixtures" / "libreview_patient.csv").read_bytes()
        body = _upload(self.client_, SimpleUploadedFile("libre.csv", data)).json()
        self.assertEqual((body["imported"], body["rejected"], body["errors"]), (6, 0, []))

    def test_rows_repeated_in_the_file_count_as_duplicates(self):
        body = _upload(self.client_, _csv(self.rows[0], self.rows[0], (timedelta(days=4), 15))).json()
        self.assertEqual((body["imported"], body["skipped_duplicate"], body["rejected"]), (1, 1, 1))
        self.assertEqual(body["errors"], ["row 4: value out of range"])

    def test_undo_removes_only_that_batch(self):
        manual = GlucoseReading.objects.create(patient=self.patient, mg_dl=100, measured_at=timezone.now())
        batch = _upload(self.client_, _csv(*self.rows)).json()["batch"]
        other = make_patient()
        other_batch = _upload(_client(other), _csv(*self.rows)).json()["batch"]

        self.assertEqual(self.client_.delete(f"{IMPORT_URL}/{other_batch}").status_code, 204)
        self.assertEqual(GlucoseReading.objects.filter(patient=other).count(), 3)
        self.assertEqual(self.client_.delete(f"{IMPORT_URL}/{batch}").status_code, 204)
        self.assertEqual(list(GlucoseReading.objects.filter(patient=self.patient)), [manual])

    def test_other_roles_cannot_import_or_undo(self):
        caregiver = make_caregiver()
        link_caregiver(self.patient, caregiver)
        batch = _upload(self.client_, _csv(*self.rows)).json()["batch"]
        for user in (caregiver, make_doctor()):
            self.assertEqual(_upload(_client(user), _csv(*self.rows)).status_code, 403)
            self.assertEqual(_client(user).delete(f"{IMPORT_URL}/{batch}").status_code, 403)
        self.assertEqual(GlucoseReading.objects.count(), 3)

    def test_file_over_the_limit_is_rejected(self):
        big = SimpleUploadedFile("big.csv", b"x" * (10 * 1024 * 1024 + 1), content_type="text/csv")
        res = _upload(self.client_, big)
        self.assertEqual((res.status_code, res.json()), (400, {"detail": "file_too_large"}))

    def test_too_many_rows_is_file_too_large(self):
        with patch("monitoring.glucose_csv.MAX_ROWS", 2):
            res = _upload(self.client_, _csv(*self.rows))
        self.assertEqual((res.status_code, res.json()), (400, {"detail": "file_too_large"}))

    def test_unreadable_and_ambiguous_files(self):
        png = SimpleUploadedFile("x.csv", b"\x89PNG\r\n\x1a\n\x00\x00", content_type="text/csv")
        res = _upload(self.client_, png)
        self.assertEqual((res.status_code, res.json()), (400, {"detail": "unreadable_csv"}))

        ambiguous = b"Timestamp,Glucose mg/dL\n03-04-2026 08:00,110\n"
        res = _upload(self.client_, SimpleUploadedFile("a.csv", ambiguous))
        self.assertEqual((res.status_code, res.json()), (400, {"detail": "ambiguous_date_order"}))
        res = _upload(self.client_, SimpleUploadedFile("a.csv", ambiguous), date_order="dmy")
        self.assertEqual(res.json()["imported"], 1)
        self.assertEqual(timezone.localtime(GlucoseReading.objects.get().measured_at).date().isoformat(), "2026-04-03")

    def test_bad_date_order_or_missing_file_is_400(self):
        self.assertEqual(_upload(self.client_, _csv(*self.rows), date_order="ymd").status_code, 400)
        self.assertEqual(self.client_.post(IMPORT_URL, {}, format="multipart").status_code, 400)
        self.assertEqual(GlucoseReading.objects.count(), 0)

    def test_naive_times_are_read_in_the_server_timezone(self):
        _upload(self.client_, SimpleUploadedFile("a.csv", b"Timestamp,Glucose mg/dL\n2026-10-01T08:30:00,110\n"))
        self.assertEqual(GlucoseReading.objects.get().measured_at.isoformat(), "2026-10-01T07:30:00+00:00")

    @override_settings(TIME_ZONE="Europe/Paris")
    def test_nonexistent_local_time_does_not_crash(self):
        data = b"Timestamp,Glucose mg/dL\n2026-03-29T02:30:00,110\n2025-10-26T02:30:00,111\n"  # gap, then fold
        res = _upload(self.client_, SimpleUploadedFile("a.csv", data))
        self.assertEqual((res.status_code, res.json()["imported"]), (200, 2))

    def test_recent_lows_enqueue_one_coordination_event(self):
        with patch("coordination.tasks.evaluate_task.delay") as delay, self.captureOnCommitCallbacks(execute=True):
            res = _upload(self.client_, _csv((timedelta(hours=3), 50), (timedelta(hours=2), 48), (timedelta(hours=1), 90)))
        self.assertEqual(res.json()["imported"], 3)
        delay.assert_called_once_with(self.patient.pk, "event")

    def test_old_low_does_not_enqueue(self):
        with patch("coordination.tasks.evaluate_task.delay") as delay, self.captureOnCommitCallbacks(execute=True):
            _upload(self.client_, _csv((timedelta(days=3), 50), (timedelta(hours=1), 90)))
        delay.assert_not_called()

    def test_import_with_a_fasting_row_syncs_the_profile(self):
        with patch("monitoring.glucose_views.sync_profile") as sync:
            _upload(self.client_, _csv(*self.rows))
            sync.assert_not_called()  # CSV rows are context "other"
            with patch("monitoring.glucose_views.IMPORT_CONTEXT", GlucoseReading.Context.FASTING):
                _upload(self.client_, _csv((timedelta(hours=5), 101)))
        sync.assert_called_once_with(self.patient.pk, hba1c=False, deleted_mg_dl=None)


class GlucoseListTests(TestCase):
    def setUp(self):
        self.patient = make_patient()
        self.doctor = make_doctor()
        DoctorProfile.objects.create(user=self.doctor, is_verified=True)

    def test_newest_first_with_summary_and_daily(self):
        GlucoseReading.objects.bulk_create(
            [_reading(self.patient, 120, 90), _reading(self.patient, 60, 110), _reading(self.patient, 5, 130)]
        )
        GlucoseReading.objects.create(  # outside the 14-day window
            patient=self.patient, mg_dl=300, measured_at=timezone.now() - timedelta(days=20)
        )
        res = _client(self.patient).get(URL)
        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertEqual([i["mg_dl"] for i in body["items"]], [130, 110, 90])
        self.assertEqual((body["total"], body["summary"]["count"]), (3, 3))
        self.assertEqual(body["summary"]["mean_mg_dl"], 110.0)
        self.assertEqual(sum(d["count"] for d in body["daily"]), 3)
        assert_conforms(self, GlucoseListResponseSerializer, body)

    def test_empty_list_conforms(self):
        body = _client(self.patient).get(URL).json()
        self.assertEqual((body["items"], body["total"], body["daily"]), ([], 0, []))
        assert_conforms(self, GlucoseListResponseSerializer, body)

    def test_items_capped_but_summary_covers_every_reading(self):
        GlucoseReading.objects.bulk_create([_reading(self.patient, i + 1, 100 + i % 50) for i in range(600)])
        body = _client(self.patient).get(URL, {"days": 7}).json()
        self.assertEqual(len(body["items"]), 500)
        self.assertEqual((body["total"], body["summary"]["count"]), (600, 600))

    def test_days_validation(self):
        client = _client(self.patient)
        self.assertEqual(client.get(URL, {"days": 5}).status_code, 400)
        self.assertEqual(client.get(URL, {"days": "x"}).status_code, 400)
        self.assertEqual(client.get(URL, {"days": 7}).status_code, 200)

    def test_linked_doctor_read_is_audited(self):
        link_doctor(self.patient, self.doctor)
        GlucoseReading.objects.bulk_create([_reading(self.patient, 5)])
        res = _client(self.doctor).get(URL, {"patient_id": self.patient.pk})
        self.assertEqual(res.status_code, 200)
        self.assertEqual(len(res.json()["items"]), 1)
        self.assertEqual(AuditEvent.objects.filter(actor_id=self.doctor.pk, patient_id=self.patient.pk).count(), 1)

    def test_unlinked_doctor_is_403(self):
        self.assertEqual(_client(self.doctor).get(URL, {"patient_id": self.patient.pk}).status_code, 403)

    def test_doctor_with_two_patients_must_pick_one(self):
        link_doctor(self.patient, self.doctor)
        link_doctor(make_patient(), self.doctor)
        res = _client(self.doctor).get(URL)
        self.assertEqual(res.status_code, 400)
        self.assertEqual(res.json(), {"detail": "patient_id is required"})

    def test_doctor_with_one_patient_defaults_to_that_patient(self):
        link_doctor(self.patient, self.doctor)
        GlucoseReading.objects.bulk_create([_reading(self.patient, 5)])
        self.assertEqual(len(_client(self.doctor).get(URL).json()["items"]), 1)

    def test_doctor_without_patients_gets_empty_list(self):
        res = _client(self.doctor).get(URL)
        self.assertEqual((res.status_code, res.json()["total"]), (200, 0))
