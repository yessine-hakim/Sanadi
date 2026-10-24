from datetime import date, datetime, timedelta
from decimal import Decimal

from django.test import SimpleTestCase, TestCase
from django.utils import timezone

from coordination.tests.factories import make_patient
from documents.models import MedicalDocument
from monitoring.glycemic import Category, Kind, Source, Test, band, classify
from monitoring.glycemic_inputs import gather_tests, glucose_kind, is_fasting_name, meter_nudge, screening_line
from monitoring.models import GlucoseReading, PatientLabResult
from users.models import PatientProfile

TODAY = date(2026, 10, 24)


def at(day: date, hour: int = 8) -> datetime:
    return timezone.make_aware(datetime(day.year, day.month, day.day, hour))


class InputsBase(TestCase):
    def setUp(self):
        self.patient = make_patient()
        self.doc = MedicalDocument.objects.create(
            patient=self.patient, original_filename="l.pdf", mime_type="application/pdf", storage_path="l"
        )

    def lab(self, name, value, unit, day=date(2026, 10, 1)):
        return PatientLabResult.objects.create(
            patient=self.patient,
            source_document=self.doc,
            test_name=name,
            value=str(value),
            numeric_value=value,
            unit=unit,
            observed_at=at(day),
        )

    def profile(self, **fields):
        return PatientProfile.objects.create(user=self.patient, **fields)


class NameRuleTests(SimpleTestCase):
    def test_fasting_names(self):
        for name in ("Glycemie a jeun", "Fasting glucose", "FPG", "Glycémie À JEUN"):
            self.assertTrue(is_fasting_name(name), name)
        for name in (
            "Glucose, non-fasting", "Glycemie non a jeun", "Glucose not fasting", "Random glucose fasting",
            "Glucose postprandial", "Glycemie PP jeun", "Glucose post fasting",
        ):
            self.assertFalse(is_fasting_name(name), name)

    def test_glucose_kind(self):
        cases = [
            ("Glucose 2h OGTT 75g", Kind.OGTT2H), ("HGPO T120", Kind.OGTT2H), ("OGTT 120 min", Kind.OGTT2H),
            ("HGPO 2 heures", Kind.OGTT2H), ("OGTT 2 h", Kind.OGTT2H), ("OGTT 2hPG", Kind.OGTT2H),
            ("HGPO T0", Kind.FPG), ("OGTT 0 min", Kind.FPG), ("HGPO a jeun", Kind.FPG), ("OGTT T 0", Kind.FPG),
            ("HGPO 0,5 h", None), ("OGTT 0.5h", None), ("HGPO 2,0 h", Kind.OGTT2H),
            ("HGPO T60", None), ("OGTT 1h", None), ("HGPO T30", None), ("OGTT 90", None), ("OGTT 75g", None),
            ("Glucose a jeun", Kind.FPG), ("Glucose 2h", None), ("Glycemie", None),
            ("OGTT 2 hours", Kind.OGTT2H), ("OGTT 2hr", Kind.OGTT2H), ("OGTT 2-hour", Kind.OGTT2H),
            ("Glucose 2h 75 g", Kind.OGTT2H), ("Glucose 75 g", None),
            ("OGTT 2 hr", Kind.OGTT2H), ("OGTT 2-hr", Kind.OGTT2H),
            ("OGTT 1 hour", None), ("OGTT 12 hours", None), ("OGTT 1-hour", None),
        ]
        for name, kind in cases:
            self.assertEqual(glucose_kind(name), kind, name)


class GatherTestsTests(InputsBase):
    def test_no_profile_gives_nothing(self):
        self.assertEqual(gather_tests(self.patient.pk, TODAY), ([], False))

    def test_lab_hba1c_in_mmol_mol_is_converted(self):
        self.lab("HbA1c", 48, "mmol/mol")
        tests, _ = gather_tests(self.patient.pk, TODAY)
        self.assertEqual(tests, [Test(Kind.HBA1C, 6.54, date(2026, 10, 1), Source.LAB)])

    def test_hba1c_mmol_mol_band_edges(self):
        cases = [(38, "normal"), (39, "prediabetes"), (47, "prediabetes"), (48, "diabetes")]
        for i, (mmol, expected) in enumerate(cases):
            with self.subTest(mmol=mmol):
                PatientLabResult.objects.all().delete()
                self.lab("HbA1c", mmol, "mmol/mol", day=date(2026, 10, 1 + i))
                tests, _ = gather_tests(self.patient.pk, TODAY)
                self.assertEqual(band(tests[0]), expected)

    def test_dual_unit_report_is_not_diabetes_range(self):
        self.lab("HbA1c", 6.4, "%")
        self.lab("HbA1c", 47, "mmol/mol")  # the same reading printed as "6,4 % (47 mmol/mol)"
        tests, diagnosed = gather_tests(self.patient.pk, TODAY)
        self.assertEqual(classify(tests, diagnosed=diagnosed, today=TODAY).category, Category.PREDIABETES)

    def test_lab_glucose_mmol_l_matches_ada_mmol_l_cutoffs(self):
        # mg/dL kept to 1 decimal, so ADA's mmol/L cut-offs (5.6, 7.0, 7.8, 11.1) land in their own band
        cases = [
            ("Glucose a jeun", 5.6, 100.9, "prediabetes"), ("Glucose a jeun", 6.9, 124.3, "prediabetes"),
            ("Glucose a jeun", 6.99, 125.9, "prediabetes"), ("Glucose a jeun", 7.0, 126.1, "diabetes"),
            ("Glycemie HGPO 2h", 7.8, 140.5, "prediabetes"), ("Glycemie HGPO 2h", 11.1, 200.0, "diabetes"),
        ]
        for name, mmol, mg_dl, expected in cases:
            with self.subTest(mmol=mmol):
                PatientLabResult.objects.all().delete()
                self.lab(name, mmol, "mmol/L")
                tests, _ = gather_tests(self.patient.pk, TODAY)
                self.assertEqual((tests[0].value, band(tests[0])), (mg_dl, expected))
        self.assertEqual(tests[0].kind, Kind.OGTT2H)

    def test_lab_glucose_counts_only_when_name_marks_fasting(self):
        self.lab("Glucose a jeun", 130, "mg/dL")
        self.lab("Glycemie", 130, "mg/dL", day=date(2026, 10, 2))
        self.lab("FASTING GLUCOSE", 101, "mg/dL", day=date(2026, 10, 3))
        self.lab("Glycémie À JEUN", 102, "mg/dL", day=date(2026, 10, 4))
        tests, _ = gather_tests(self.patient.pk, TODAY)
        self.assertEqual(
            sorted((t.kind, t.value, t.on) for t in tests),
            [
                (Kind.FPG, 101, date(2026, 10, 3)),
                (Kind.FPG, 102, date(2026, 10, 4)),
                (Kind.FPG, 130, date(2026, 10, 1)),
            ],
        )

    def test_ogtt_name_gives_ogtt2h(self):
        self.lab("Glucose 2h OGTT 75g", 210, "mg/dL")
        tests, _ = gather_tests(self.patient.pk, TODAY)
        self.assertEqual(tests, [Test(Kind.OGTT2H, 210.0, date(2026, 10, 1), Source.LAB)])

    def test_only_the_two_hour_ogtt_point_is_ogtt2h(self):
        self.lab("Glycemie HGPO T0", 95, "mg/dL")
        self.lab("Glycemie HGPO T60", 220, "mg/dL")  # the 1-hour peak is not an ADA criterion
        self.lab("Glycemie HGPO T120", 150, "mg/dL")
        tests, diagnosed = gather_tests(self.patient.pk, TODAY)
        self.assertEqual(sorted((t.kind, t.value) for t in tests), [(Kind.FPG, 95.0), (Kind.OGTT2H, 150.0)])
        self.assertEqual(classify(tests, diagnosed=diagnosed, today=TODAY).category, Category.PREDIABETES)

    def test_one_ogtt_report_cannot_confirm_diabetes_by_itself(self):
        self.lab("Glycemie HGPO 0,5 h", 185, "mg/dL")  # the 30-minute point, not a fasting sample
        self.lab("Glycemie HGPO 2 h", 210, "mg/dL")
        tests, diagnosed = gather_tests(self.patient.pk, TODAY)
        self.assertEqual([(t.kind, t.value) for t in tests], [(Kind.OGTT2H, 210.0)])
        self.assertEqual(classify(tests, diagnosed=diagnosed, today=TODAY).category, Category.DIABETES_UNCONFIRMED)

    def test_lab_date_falls_back_to_created_at_and_future_is_dropped(self):
        PatientLabResult.objects.create(
            patient=self.patient, source_document=self.doc, test_name="HbA1c", value="7", numeric_value=7.0, unit="%"
        )
        self.lab("HbA1c", 9.0, "%", day=timezone.localdate() + timedelta(days=1))
        tests, _ = gather_tests(self.patient.pk, timezone.localdate())
        self.assertEqual([t.value for t in tests], [7.0])

    def test_lab_row_without_observed_at_is_marked_undated(self):
        def undated(day):
            row = PatientLabResult.objects.create(
                patient=self.patient, source_document=self.doc, test_name="HbA1c", value="6.6", numeric_value=6.6, unit="%"
            )
            PatientLabResult.objects.filter(pk=row.pk).update(created_at=at(day))  # the same report uploaded on another day

        undated(date(2026, 10, 1))
        undated(date(2026, 10, 8))
        self.lab("HbA1c", 6.0, "%", day=date(2026, 10, 15))
        tests, diagnosed = gather_tests(self.patient.pk, TODAY)
        self.assertEqual(
            sorted((t.on, t.dated) for t in tests),
            [(date(2026, 10, 1), False), (date(2026, 10, 8), False), (date(2026, 10, 15), True)],
        )
        undated_only = [t for t in tests if not t.dated]
        self.assertEqual(classify(undated_only, diagnosed=diagnosed, today=TODAY).category, Category.DIABETES_UNCONFIRMED)

    def _pipeline_lab(self, doc, value, day=None):
        """A lab row written the way documents/services/pipeline.py does: an undated report gets doc.created_at."""
        observed = at(day, 0) if day else doc.created_at
        return PatientLabResult.objects.create(
            patient=self.patient, source_document=doc, test_name="HbA1c", value=str(value), numeric_value=value,
            unit="%", observed_at=observed,
        )

    def _report(self, uploaded: date):
        doc = MedicalDocument.objects.create(
            patient=self.patient, original_filename="l.pdf", mime_type="application/pdf", storage_path="l"
        )
        MedicalDocument.objects.filter(pk=doc.pk).update(created_at=at(uploaded))
        doc.refresh_from_db()
        return doc

    def test_pipeline_fallback_date_is_undated_so_a_reupload_cannot_confirm(self):
        for uploaded in (date(2026, 10, 1), date(2026, 10, 8)):
            self._pipeline_lab(self._report(uploaded), 6.6)  # observed_at == document.created_at
        tests, diagnosed = gather_tests(self.patient.pk, TODAY)
        self.assertEqual([t.dated for t in tests], [False, False])
        self.assertEqual(classify(tests, diagnosed=diagnosed, today=TODAY).category, Category.DIABETES_UNCONFIRMED)

    def test_a_parsed_report_date_stays_dated_and_two_of_them_confirm(self):
        doc = self._report(date(2026, 10, 20))
        self._pipeline_lab(doc, 6.6, day=date(2026, 9, 1))
        self._pipeline_lab(doc, 6.7, day=date(2026, 10, 1))
        tests, diagnosed = gather_tests(self.patient.pk, TODAY)
        self.assertEqual([t.dated for t in tests], [True, True])
        self.assertEqual(classify(tests, diagnosed=diagnosed, today=TODAY).category, Category.DIABETES_CONFIRMED)

    def test_unconvertible_lab_is_skipped(self):
        self.lab("Glucose a jeun", 130, "furlongs")
        self.assertEqual(gather_tests(self.patient.pk, TODAY)[0], [])

    def test_profile_hba1c_uses_values_timestamp_date(self):
        self.profile(
            hba1c_level=Decimal("6.10"),
            diabetes_diagnosed=True,
            glycemic_values_updated_at=at(date(2026, 9, 1), 23),
        )
        tests, diagnosed = gather_tests(self.patient.pk, TODAY)
        self.assertEqual(tests, [Test(Kind.HBA1C, 6.1, date(2026, 9, 1), Source.PROFILE)])
        self.assertTrue(diagnosed)

    def test_profile_without_timestamp_gives_no_tests(self):
        self.profile(hba1c_level=Decimal("6.10"), blood_glucose_level=130, blood_glucose_context="fasting")
        self.assertEqual(gather_tests(self.patient.pk, TODAY), ([], False))

    def test_profile_glucose_context_unknown_or_random_yields_no_test(self):
        profile = self.profile(blood_glucose_level=130, glycemic_values_updated_at=at(date(2026, 9, 1)))
        for context in ("unknown", "random"):
            PatientProfile.objects.filter(pk=profile.pk).update(blood_glucose_context=context)
            self.assertEqual(gather_tests(self.patient.pk, TODAY)[0], [], context)

    def test_profile_glucose_fasting_yields_fpg(self):
        self.profile(
            blood_glucose_level=130, blood_glucose_context="fasting", glycemic_values_updated_at=at(date(2026, 9, 1))
        )
        self.assertEqual(
            gather_tests(self.patient.pk, TODAY)[0], [Test(Kind.FPG, 130.0, date(2026, 9, 1), Source.PROFILE)]
        )

    def test_profile_glucose_two_hour_ogtt_yields_ogtt2h(self):
        self.profile(
            blood_glucose_level=150,
            blood_glucose_context="two_hour_ogtt",
            glycemic_values_updated_at=at(date(2026, 9, 1)),
        )
        self.assertEqual(
            gather_tests(self.patient.pk, TODAY)[0], [Test(Kind.OGTT2H, 150.0, date(2026, 9, 1), Source.PROFILE)]
        )

    def test_meter_readings_never_become_tests(self):
        GlucoseReading.objects.create(
            patient=self.patient, mg_dl=200, measured_at=at(date(2026, 10, 20)), context="fasting"
        )
        self.assertEqual(gather_tests(self.patient.pk, TODAY)[0], [])


class MeterNudgeTests(InputsBase):
    def reading(self, mg_dl, day, context="fasting"):
        GlucoseReading.objects.create(patient=self.patient, mg_dl=mg_dl, measured_at=at(day), context=context)

    def test_meter_nudge_true_when_median_fasting_14d_at_least_126_and_false_otherwise(self):
        self.assertFalse(meter_nudge(self.patient.pk, TODAY))  # no readings
        self.reading(130, date(2026, 10, 24))
        self.assertTrue(meter_nudge(self.patient.pk, TODAY))  # today counts
        self.reading(100, date(2026, 10, 23))
        self.reading(90, date(2026, 10, 22))
        self.assertFalse(meter_nudge(self.patient.pk, TODAY))  # median 100
        self.reading(126, date(2026, 10, 21))
        self.reading(140, date(2026, 10, 20))
        self.assertTrue(meter_nudge(self.patient.pk, TODAY))  # median 126

    def test_nudge_ignores_non_fasting_old_and_future_readings(self):
        self.reading(200, date(2026, 10, 20), context="after_meal")
        self.reading(200, date(2026, 10, 10))  # 14 days ago: outside the window
        self.reading(200, date(2026, 10, 25))  # after today
        self.assertFalse(meter_nudge(self.patient.pk, TODAY))
        self.reading(200, date(2026, 10, 11))  # 13 days ago: inside
        self.assertTrue(meter_nudge(self.patient.pk, TODAY))

    def test_nudge_ignores_other_patients(self):
        other = make_patient()
        GlucoseReading.objects.create(patient=other, mg_dl=200, measured_at=at(TODAY), context="fasting")
        self.assertFalse(meter_nudge(self.patient.pk, TODAY))


class ScreeningLineTests(InputsBase):
    def born(self, age, days_younger=0):
        """Date of birth of someone who turns `age` today (or `days_younger` days later); safe on Feb 29."""
        today = timezone.now().date()  # the model's age property counts from now().date()
        day = today.replace(day=28) if (today.month, today.day) == (2, 29) else today
        return day.replace(year=today.year - age) + timedelta(days=days_younger)

    def test_screening_line(self):
        self.assertEqual(screening_line(self.patient.pk), {"suggested": False, "reasons": []})
        profile = self.profile(date_of_birth=self.born(36))
        self.assertEqual(screening_line(self.patient.pk), {"suggested": True, "reasons": ["age_35_plus"]})

        PatientProfile.objects.filter(pk=profile.pk).update(
            date_of_birth=self.born(30), height_cm=Decimal("170.0"), weight_kg=Decimal("78.0"), hypertension=True
        )
        self.assertEqual(
            screening_line(self.patient.pk), {"suggested": True, "reasons": ["bmi_25_plus_with_risk_factor"]}
        )

        PatientProfile.objects.filter(pk=profile.pk).update(hypertension=None, heart_disease=False)
        self.assertEqual(screening_line(self.patient.pk), {"suggested": False, "reasons": []})

    def test_both_reasons_and_heart_disease(self):
        self.profile(
            date_of_birth=self.born(50), height_cm=Decimal("170.0"), weight_kg=Decimal("78.0"), heart_disease=True
        )
        self.assertEqual(
            screening_line(self.patient.pk),
            {"suggested": True, "reasons": ["age_35_plus", "bmi_25_plus_with_risk_factor"]},
        )

    def test_age_boundary_is_exactly_35(self):
        profile = self.profile(date_of_birth=self.born(35))
        self.assertEqual(screening_line(self.patient.pk), {"suggested": True, "reasons": ["age_35_plus"]})
        PatientProfile.objects.filter(pk=profile.pk).update(date_of_birth=self.born(35, days_younger=1))
        self.assertEqual(screening_line(self.patient.pk), {"suggested": False, "reasons": []})

    def test_bmi_boundary_is_exactly_25_and_needs_a_risk_factor(self):
        profile = self.profile(date_of_birth=self.born(30), height_cm=Decimal("200.0"), weight_kg=Decimal("100.0"))
        self.assertEqual(screening_line(self.patient.pk), {"suggested": False, "reasons": []})  # BMI 25.0, no risk factor
        PatientProfile.objects.filter(pk=profile.pk).update(hypertension=True)
        self.assertEqual(
            screening_line(self.patient.pk), {"suggested": True, "reasons": ["bmi_25_plus_with_risk_factor"]}
        )
        PatientProfile.objects.filter(pk=profile.pk).update(weight_kg=Decimal("99.9"))  # BMI 24.98
        self.assertEqual(screening_line(self.patient.pk), {"suggested": False, "reasons": []})
