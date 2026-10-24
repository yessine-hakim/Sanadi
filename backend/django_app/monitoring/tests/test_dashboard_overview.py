from datetime import datetime, timezone as dt_tz

from django.test import TestCase
from rest_framework.test import APIClient

from coordination.tests.factories import link_caregiver, link_doctor, make_caregiver, make_doctor, make_patient
from monitoring.models import RiskAssessment
from users.models import DoctorProfile

URL = "/api/v1/dashboard/overview"
BANNED = {"avg_risk_score", "risk_score", "confidence"}


def _keys(node):
    if isinstance(node, dict):
        for k, v in node.items():
            yield k
            yield from _keys(v)
    elif isinstance(node, list):
        for v in node:
            yield from _keys(v)


def _at(day):
    return datetime(2026, 10, day, 12, tzinfo=dt_tz.utc)


def _assess(patient, tier, day):
    return RiskAssessment.objects.create(patient=patient, tier=tier, score=0.5, confidence=0.9, assessed_at=_at(day))


class DashboardOverviewTests(TestCase):
    def setUp(self):
        self.doctor = make_doctor()
        DoctorProfile.objects.create(user=self.doctor, is_verified=True)
        self.a = make_patient()
        self.b = make_patient()
        link_doctor(self.a, self.doctor)
        link_doctor(self.b, self.doctor)

    def _get(self, user=None):
        client = APIClient()
        client.force_authenticate(user or self.doctor)
        return client.get(URL)

    def test_overview_has_tier_counts_and_no_average_score(self):
        _assess(self.a, "low", 1)
        _assess(self.a, "critical", 2)  # latest for a
        _assess(self.b, "high", 1)
        res = self._get()
        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertEqual(body["stats"]["tier_counts"], {"low": 0, "high": 1, "critical": 1})
        self.assertEqual(body["stats"]["active_patients"], 2)
        self.assertFalse(BANNED & set(_keys(body)))

    def test_trend_points_count_patients_per_tier_per_day(self):
        _assess(self.a, "low", 1)
        _assess(self.a, "high", 2)
        _assess(self.a, "critical", 3)
        _assess(self.b, "low", 2)
        trend = self._get().json()["trend"]
        self.assertEqual(
            trend,
            [
                {"date": "Oct 01", "low": 1, "high": 0, "critical": 0},
                {"date": "Oct 02", "low": 1, "high": 1, "critical": 0},
                {"date": "Oct 03", "low": 1, "high": 0, "critical": 1},
            ],
        )

    def test_trend_window_is_the_last_seven_days_with_assessments(self):
        for day in range(1, 10):
            _assess(self.a, "low", day)
        trend = self._get().json()["trend"]
        self.assertEqual([p["date"] for p in trend], [f"Oct 0{d}" for d in range(3, 10)])

    def test_scope_is_unchanged_for_doctor_and_caregiver(self):
        outsider = make_patient()
        _assess(self.a, "high", 1)
        _assess(outsider, "critical", 1)
        body = self._get().json()
        self.assertEqual(body["stats"]["tier_counts"], {"low": 0, "high": 1, "critical": 0})
        self.assertEqual([p["id"] for p in body["recent_patients"]], [self.a.pk])

        other_doctor = make_doctor()
        DoctorProfile.objects.create(user=other_doctor, is_verified=True)
        res = self._get(other_doctor)
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()["recent_patients"], [])

        caregiver = make_caregiver()
        link_caregiver(self.a, caregiver)
        self.assertEqual(self._get(caregiver).status_code, 403)
        self.assertEqual(self._get(self.a).status_code, 403)

    def test_no_patients_returns_empty_overview(self):
        lonely = make_doctor()
        DoctorProfile.objects.create(user=lonely, is_verified=True)
        body = self._get(lonely).json()
        self.assertEqual(body["trend"], [])
        self.assertFalse(BANNED & set(_keys(body)))

    def test_empty_scope_overview_has_zeroed_stats(self):
        lonely = make_doctor()
        DoctorProfile.objects.create(user=lonely, is_verified=True)
        stats = self._get(lonely).json()["stats"]
        self.assertEqual(
            stats,
            {"active_patients": 0, "pending_screenings": 0, "alerts": 0, "tier_counts": {"low": 0, "high": 0, "critical": 0}},
        )

    def test_unknown_tier_is_skipped_not_a_500(self):
        _assess(self.a, "low", 1)
        _assess(self.b, "moderate", 1)  # the column has no DB constraint
        res = self._get()
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()["stats"]["tier_counts"], {"low": 1, "high": 0, "critical": 0})

    def test_same_timestamp_assessments_resolve_by_creation_order(self):
        _assess(self.a, "low", 1)
        _assess(self.a, "critical", 1)  # same assessed_at, created later: this one wins
        body = self._get().json()
        self.assertEqual(body["stats"]["tier_counts"], {"low": 0, "high": 0, "critical": 1})
        self.assertEqual(body["trend"], [{"date": "Oct 01", "low": 0, "high": 0, "critical": 1}])

    def test_state_from_before_the_window_is_carried_into_every_day(self):
        _assess(self.b, "high", 1)  # last assessment is before the 7-day window
        for day in range(2, 10):
            _assess(self.a, "low", day)
        trend = self._get().json()["trend"]
        self.assertEqual(len(trend), 7)
        self.assertTrue(all(p["high"] == 1 and p["low"] == 1 for p in trend))
