from datetime import timedelta

from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from coordination.tests.factories import link_doctor, make_doctor, make_patient
from monitoring.models import GlucoseReading, RiskAssessment
from users.models import DoctorProfile

URL = "/api/v1/dashboard/overview"


def _add(patient, days_ago, values):
    now = timezone.now()
    GlucoseReading.objects.bulk_create(
        GlucoseReading(patient=patient, mg_dl=v, measured_at=now - timedelta(days=days_ago, minutes=i))
        for i, v in enumerate(values)
    )


class DashboardGlucoseTests(TestCase):
    def setUp(self):
        self.doctor = make_doctor()
        DoctorProfile.objects.create(user=self.doctor, is_verified=True)
        self.patient = make_patient()
        link_doctor(self.patient, self.doctor)
        RiskAssessment.objects.create(
            patient=self.patient, tier="low", score=0.2, confidence=0.9, assessed_at=timezone.now()
        )

    def _row(self):
        client = APIClient()
        client.force_authenticate(self.doctor)
        res = client.get(URL)
        self.assertEqual(res.status_code, 200)
        (row,) = res.json()["recent_patients"]
        return row

    def test_pct_in_range_over_14_days(self):
        _add(self.patient, 1, [100, 110, 120, 130, 140, 150, 180, 200, 250, 60])  # 7 of 10 in 70-180
        _add(self.patient, 20, [300])  # outside the 14-day window
        self.assertEqual(self._row()["glucose_pct_in_range"], 70.0)

    def test_lows_counted_over_7_days_only(self):
        _add(self.patient, 1, [50, 53, 54, 100])  # 54 is not strictly under 54
        _add(self.patient, 10, [40])
        self.assertEqual(self._row()["lows_7d"], 2)

    def test_no_readings(self):
        row = self._row()
        self.assertIsNone(row["glucose_pct_in_range"])
        self.assertEqual(row["lows_7d"], 0)
