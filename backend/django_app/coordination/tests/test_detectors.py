from datetime import timedelta

from django.test import TestCase
from django.utils import timezone

from coordination import detectors as d
from coordination.policy import AUDIENCES
from coordination.tests.factories import make_patient
from documents.models import MedicalDocument
from monitoring.models import GlucoseReading, PatientLabResult, RiskAssessment
from nutrition.models import ExerciseSession, Meal, WeeklyWellnessPlan
from psychology.models import EmotionAssessment, PsychologyCrisisEvent, PsychologyProfile, PsychologySession

CAREGIVER_KEYS = {"themes", "skips", "distress", "tier_label", "glucose"}


class Base(TestCase):
    def setUp(self):
        self.now = timezone.now()
        self.since = self.now - timedelta(days=7)
        self.patient = make_patient()

    def run_detector(self):
        return getattr(d, self.detector)(self.patient, self.since, self.now)

    def assert_facts_match_audience(self):
        found = self.run_detector()
        assert found
        for x in found:
            assert set(x.facts) == AUDIENCES[x.kind]


def risk(patient, tier, when, score=0.5):
    return RiskAssessment.objects.create(patient=patient, tier=tier, score=score, assessed_at=when)


class CrisisTests(Base):
    detector = "detect_crisis"

    def make(self, **kw):
        return PsychologyCrisisEvent.objects.create(patient=self.patient, probability=0.9, action_taken="hotline", **kw)

    def test_fires(self):
        e = self.make()
        out = self.run_detector()
        assert [(x.kind, x.key) for x in out] == [("crisis", str(e.id))]

    def test_does_not_fire(self):
        self.make(acknowledged_at=self.now)
        assert self.run_detector() == []

    def test_old_data_is_ignored(self):
        e = self.make()
        PsychologyCrisisEvent.objects.filter(pk=e.pk).update(created_at=self.now - timedelta(days=8))
        assert self.run_detector() == []

    def test_facts_only_for_audience(self):
        self.make()
        self.assert_facts_match_audience()

    def test_patient_facts_hold_no_probability(self):
        self.make()
        assert self.run_detector()[0].facts["patient"] == {"action_taken": "hotline"}


class RiskTests(Base):
    detector = "detect_risk"

    def test_fires_critical(self):
        risk(self.patient, "high", self.now - timedelta(days=10))
        new = risk(self.patient, "critical", self.now - timedelta(days=1), score=0.97)
        out = self.run_detector()
        assert [(x.kind, x.key) for x in out] == [("risk_critical", str(new.id))]

    def test_fires_up(self):
        new = risk(self.patient, "high", self.now - timedelta(days=1))
        out = self.run_detector()  # no previous counts as low
        assert [(x.kind, x.key) for x in out] == [("risk_up", str(new.id))]

    def test_moderate_to_high_fires_up(self):
        risk(self.patient, "moderate", self.now - timedelta(days=10))
        new = risk(self.patient, "high", self.now - timedelta(days=1))
        out = self.run_detector()
        assert [(x.kind, x.key) for x in out] == [("risk_up", str(new.id))]

    def test_repeated_critical_in_window_fires_once(self):
        risk(self.patient, "low", self.now - timedelta(days=3))
        first = risk(self.patient, "critical", self.now - timedelta(days=2))
        risk(self.patient, "critical", self.now - timedelta(days=1))
        out = self.run_detector()
        assert [(x.kind, x.key) for x in out] == [("risk_critical", str(first.id))]

    def test_every_step_in_window_fires(self):
        risk(self.patient, "low", self.now - timedelta(days=3))
        high = risk(self.patient, "high", self.now - timedelta(days=2))
        critical = risk(self.patient, "critical", self.now - timedelta(days=1))
        out = self.run_detector()
        assert [(x.kind, x.key) for x in out] == [("risk_up", str(high.id)), ("risk_critical", str(critical.id))]

    def test_does_not_fire(self):
        risk(self.patient, "low", self.now - timedelta(days=3))
        risk(self.patient, "low", self.now - timedelta(days=1))
        assert self.run_detector() == []

    def test_critical_after_older_critical_does_not_fire(self):
        risk(self.patient, "critical", self.now - timedelta(days=8))  # predecessor of any age counts
        risk(self.patient, "critical", self.now - timedelta(hours=1))
        assert self.run_detector() == []

    def test_old_data_is_ignored(self):
        risk(self.patient, "critical", self.now - timedelta(days=8))
        assert self.run_detector() == []

    def test_facts_only_for_audience(self):
        risk(self.patient, "critical", self.now - timedelta(days=1))
        self.assert_facts_match_audience()


class LabTests(Base):
    detector = "detect_lab_out_of_range"

    def make(self, **kw):
        doc = MedicalDocument.objects.create(
            patient=self.patient, original_filename="a.pdf", mime_type="application/pdf", storage_path="a"
        )
        values = dict(patient=self.patient, source_document=doc, test_name="HbA1c", value="9.1",
                      unit="%", reference_range="4-6", is_out_of_range=True)
        values.update(kw)
        return PatientLabResult.objects.create(**values)

    def test_fires(self):
        lab = self.make()  # observed_at null: falls back to created_at
        out = self.run_detector()
        assert [(x.kind, x.key) for x in out] == [("lab_out_of_range", str(lab.id))]

    def test_does_not_fire(self):
        self.make(is_out_of_range=False)
        self.make(is_out_of_range=None)
        assert self.run_detector() == []

    def test_old_data_is_ignored(self):
        self.make(observed_at=self.now - timedelta(days=8))
        assert self.run_detector() == []

    def test_facts_only_for_audience(self):
        self.make()
        self.assert_facts_match_audience()


def glucose(patient, minutes_ago, mg_dl, now):
    return GlucoseReading(patient=patient, mg_dl=mg_dl, measured_at=now - timedelta(minutes=minutes_ago))


def hour_key(at):
    return timezone.localtime(at).strftime("%Y-%m-%dT%H")


class GlucoseLowTests(Base):
    detector = "detect_glucose_low"

    def test_fires_keyed_by_local_hour(self):
        row = glucose(self.patient, 60, 50, self.now)
        row.save()
        [found] = self.run_detector()
        assert (found.kind, found.key) == ("glucose_low", hour_key(row.measured_at))
        assert found.facts == {
            "patient": {"mg_dl": 50}, "doctor": {"mg_dl": 50}, "caregiver": {"glucose": "very_low"},
        }
        self.assert_facts_match_audience()

    def test_same_hour_gives_one_signal_with_the_lowest(self):
        base = (self.now - timedelta(hours=2)).replace(minute=10, second=0, microsecond=0)
        for offset, value in ((0, 50), (30, 45)):
            GlucoseReading.objects.create(
                patient=self.patient, mg_dl=value, measured_at=base + timedelta(minutes=offset))
        [found] = self.run_detector()
        assert found.facts["patient"] == {"mg_dl": 45} and found.key == hour_key(base)

    def test_different_hours_give_different_signals(self):
        glucose(self.patient, 60, 50, self.now).save()
        glucose(self.patient, 180, 48, self.now).save()
        assert len({x.key for x in self.run_detector()}) == 2

    def test_does_not_fire(self):
        glucose(self.patient, 60, 54, self.now).save()  # the threshold itself is not severe
        glucose(self.patient, 30 * 60, 50, self.now).save()  # older than 24 hours
        assert self.run_detector() == []


class GlucoseHighTests(Base):
    detector = "detect_glucose_high"

    def fill(self, total, highs):
        # Distinct half-hour slots inside the 7-day window; the first len(highs) carry the high values.
        values = list(highs) + [120 + i % 40 for i in range(total - len(highs))]
        GlucoseReading.objects.bulk_create(
            glucose(self.patient, 30 * i + 10, v, self.now) for i, v in enumerate(values)
        )

    def test_fires_keyed_by_iso_week(self):
        self.fill(20, (251, 260, 300))
        [found] = self.run_detector()
        iso = self.now.isocalendar()
        assert (found.kind, found.key) == ("glucose_high", f"{iso.year}-W{iso.week:02d}")
        assert found.facts == {
            "patient": {"readings_over_250": 3, "pct_over_250": 15.0},
            "doctor": {"readings_over_250": 3, "pct_over_250": 15.0},
        }
        self.assert_facts_match_audience()

    def test_two_readings_do_not_fire(self):
        self.fill(20, (251, 260))
        assert self.run_detector() == []

    def test_exactly_250_does_not_fire(self):
        self.fill(20, (250, 250, 250))
        assert self.run_detector() == []

    def test_three_among_many_do_not_fire(self):
        self.fill(288, (251, 260, 300))  # about 1 percent
        assert self.run_detector() == []

    def test_exactly_five_percent_does_not_fire_but_just_over_does(self):
        self.fill(60, (251, 260, 300))
        assert self.run_detector() == []
        GlucoseReading.objects.all().delete()
        self.fill(59, (251, 260, 300))
        assert len(self.run_detector()) == 1

    def test_old_readings_are_ignored(self):
        GlucoseReading.objects.bulk_create(
            glucose(self.patient, 8 * 24 * 60 + i, 300, self.now) for i in range(5)
        )
        assert self.run_detector() == []


class AdherenceTests(Base):
    detector = "detect_adherence_drop"

    def skip_exercises(self, n, when=None):
        for _ in range(n):
            ExerciseSession.objects.create(
                patient=self.patient, title="Walk", intensity="low", duration_minutes=20,
                scheduled_for=when or self.now - timedelta(days=1), status="skipped",
            )

    def skip_meal(self, plan, day_index, meal_type):
        Meal.objects.create(
            wellness_plan=plan, day_index=day_index, meal_type=meal_type, name="m", description="d",
            calories_kcal=1, carbs_g=1, protein_g=1, fat_g=1, sugar_g=1,
            glycemic_index="low", glycemic_load="low", diabetes_rationale="r", status="skipped",
        )

    def test_fires_on_exercises_and_meals(self):
        self.skip_exercises(2)
        plan = WeeklyWellnessPlan.objects.create(patient=self.patient, week_start=self.now.date() - timedelta(days=2))
        self.skip_meal(plan, 1, "lunch")  # yesterday
        out = self.run_detector()
        iso = self.now.isocalendar()
        assert [(x.kind, x.key) for x in out] == [("adherence_drop", f"{iso.year}-W{iso.week:02d}")]
        assert out[0].facts["doctor"] == {"skipped_exercises": 2, "skipped_meals": 1}

    def test_does_not_fire(self):
        self.skip_exercises(2)
        assert self.run_detector() == []

    def test_old_data_is_ignored(self):
        self.skip_exercises(3, when=self.now - timedelta(days=8))
        plan = WeeklyWellnessPlan.objects.create(patient=self.patient, week_start=self.now.date() - timedelta(days=20))
        for i, t in enumerate(["breakfast", "lunch", "dinner"]):
            self.skip_meal(plan, i, t)
        assert self.run_detector() == []

    def test_facts_only_for_audience(self):
        self.skip_exercises(3)
        self.assert_facts_match_audience()


class DistressTests(Base):
    detector = "detect_high_distress"

    def make(self, level="high", when=None):
        return EmotionAssessment.objects.create(
            patient=self.patient, dominant_emotion="sad", distress_level=level,
            summary="secret feelings", assessed_at=when or self.now - timedelta(hours=1),
        )

    def test_fires(self):
        a = self.make("crisis")
        out = self.run_detector()
        assert [(x.kind, x.key) for x in out] == [("high_distress", str(a.id))]

    def test_does_not_fire(self):
        self.make("moderate")
        assert self.run_detector() == []

    def test_old_data_is_ignored(self):
        self.make(when=self.now - timedelta(days=8))
        assert self.run_detector() == []

    def test_latest_low_after_earlier_high_does_not_fire(self):
        self.make("high", when=self.now - timedelta(days=5))
        self.make("low", when=self.now - timedelta(days=1))
        assert self.run_detector() == []

    def test_facts_only_for_audience(self):
        self.make()
        self.assert_facts_match_audience()


class TherapySummaryTests(Base):
    detector = "detect_therapy_summary"
    # The shape FastAPI psychology/session_memory.py build_summary_dict writes.
    SUMMARY = {
        "session_id": "s1", "last_state": "anxious", "last_patient_message_excerpt": "long private narrative",
        "risk_flags": ["hopeless"], "breakthroughs": [], "triggers": [],
        "emotions_trail": ["sad", None, "anxious", "sad", "angry", "calm"],
        "techniques_used": ["CBT"], "session_phases_seen": ["opening"],
    }

    def make(self, ended_at="default", summary="default"):
        return PsychologySession.objects.create(
            patient=self.patient, started_at=self.now - timedelta(hours=2),
            ended_at=self.now - timedelta(hours=1) if ended_at == "default" else ended_at,
            session_summary_json=TherapySummaryTests.SUMMARY if summary == "default" else summary,
        )

    def test_fires(self):
        s = self.make()
        out = self.run_detector()
        assert [(x.kind, x.key) for x in out] == [("therapy_summary", str(s.session_id))]
        themes = ["sad", "anxious", "angry"]  # up to 3 distinct labels, in order seen
        assert out[0].facts == {
            "caregiver": {"themes": themes},
            "doctor": {"last_state": "anxious", "techniques_used": ["CBT"], "risk_flags": ["hopeless"],
                       "themes": themes},
        }

    def test_malformed_trail_gives_no_themes(self):
        for trail in (None, "sad", [{"label": "sad"}, 3, ""]):
            PsychologySession.objects.all().delete()
            self.make(summary={**TherapySummaryTests.SUMMARY, "emotions_trail": trail})
            assert self.run_detector()[0].facts["caregiver"] == {"themes": []}
        PsychologySession.objects.all().delete()
        self.make(summary={"last_state": "neutral"})
        assert self.run_detector()[0].facts["caregiver"] == {"themes": []}

    def test_does_not_fire(self):
        self.make(ended_at=None)
        self.make(summary=None)
        assert self.run_detector() == []

    def test_old_data_is_ignored(self):
        self.make(ended_at=self.now - timedelta(days=8))
        assert self.run_detector() == []

    def test_facts_only_for_audience(self):
        self.make()
        self.assert_facts_match_audience()


class ReviewRequestedTests(Base):
    def test_review_requested_keyed_by_request_time(self):
        at = self.now - timedelta(days=30)  # no lookback window
        PsychologyProfile.objects.create(user=self.patient, physician_review_required=True, physician_review_requested_at=at)
        [found] = d.detect_review_requested(self.patient, self.now - timedelta(days=7), self.now)
        assert (found.kind, found.key) == ("review_requested", at.isoformat())
        assert found.facts == {"patient": {}, "doctor": {"source": "session_summary"}}

    def test_review_not_requested_without_request_time(self):
        PsychologyProfile.objects.create(user=self.patient, physician_review_required=True)
        assert d.detect_review_requested(self.patient, self.now, self.now) == []

    def test_review_detected_even_when_lock_already_cleared(self):
        # A doctor's close can clear the lock before evaluate runs; the request time alone identifies the request.
        PsychologyProfile.objects.create(user=self.patient, physician_review_requested_at=self.now)
        [found] = d.detect_review_requested(self.patient, self.now, self.now)
        assert found.key == self.now.isoformat()


class CaregiverFactsTests(Base):
    def test_caregiver_facts_are_restricted(self):
        TherapySummaryTests.make(self)
        DistressTests.make(self)
        risk(self.patient, "critical", self.now - timedelta(days=1), score=0.9731)
        LabTests.make(self, value="9.1234")
        AdherenceTests.skip_exercises(self, 3)
        PsychologyCrisisEvent.objects.create(patient=self.patient, probability=0.9, action_taken="hotline")
        PsychologyProfile.objects.create(
            user=self.patient, physician_review_required=True, physician_review_requested_at=self.now)
        glucose(self.patient, 60, 50, self.now).save()
        found = d.detect_all(self.patient, self.now)
        assert {x.kind for x in found} == set(AUDIENCES) - {"risk_up", "glucose_high"}
        for x in found:
            cg = x.facts.get("caregiver", {})
            assert set(cg) <= CAREGIVER_KEYS
            for secret in ("0.9731", "9.1234", "long private narrative", "secret feelings"):
                assert secret not in str(cg)
