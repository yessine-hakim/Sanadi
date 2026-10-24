from datetime import date, timedelta

from django.test import SimpleTestCase

from monitoring import glycemic as g
from monitoring.glycemic import Category, Kind, Source

TODAY = date(2026, 10, 24)


def t(kind, value, days_ago=0, source=Source.LAB, dated=True):
    return g.Test(kind, value, TODAY - timedelta(days=days_ago), source, dated)


class BandTests(SimpleTestCase):
    def test_boundaries(self):
        cases = [
            (Kind.HBA1C, 5.6, "normal"), (Kind.HBA1C, 5.7, "prediabetes"),
            (Kind.HBA1C, 6.4, "prediabetes"), (Kind.HBA1C, 6.5, "diabetes"),
            (Kind.FPG, 99, "normal"), (Kind.FPG, 100, "prediabetes"),
            (Kind.FPG, 125, "prediabetes"), (Kind.FPG, 126, "diabetes"),
            (Kind.OGTT2H, 139, "normal"), (Kind.OGTT2H, 140, "prediabetes"),
            (Kind.OGTT2H, 199, "prediabetes"), (Kind.OGTT2H, 200, "diabetes"),
        ]
        for kind, value, expected in cases:
            with self.subTest(kind=kind, value=value):
                self.assertEqual(g.band(t(kind, value)), expected)


class NearCutoffTests(SimpleTestCase):
    def test_top_of_the_prediabetes_band(self):
        cases = [
            (Kind.HBA1C, 6.1, False), (Kind.HBA1C, 6.2, True), (Kind.HBA1C, 6.45, True), (Kind.HBA1C, 6.5, False),
            (Kind.FPG, 119, False), (Kind.FPG, 120, True), (Kind.FPG, 125.9, True), (Kind.FPG, 126, False),
            (Kind.OGTT2H, 189, False), (Kind.OGTT2H, 190, True), (Kind.OGTT2H, 199, True), (Kind.OGTT2H, 200, False),
        ]
        for kind, value, expected in cases:
            with self.subTest(kind=kind, value=value):
                self.assertEqual(g.near_cutoff(t(kind, value)), expected)


class ClassifyTests(SimpleTestCase):
    def run_it(self, tests, diagnosed=False):
        return g.classify(tests, diagnosed=diagnosed, today=TODAY)

    def test_categories(self):
        cases = [
            ([], Category.INSUFFICIENT, False),
            ([t(Kind.HBA1C, 5.4)], Category.NORMAL, False),
            ([t(Kind.HBA1C, 6.0)], Category.PREDIABETES, False),
            ([t(Kind.HBA1C, 6.6)], Category.DIABETES_UNCONFIRMED, False),
            ([t(Kind.HBA1C, 6.6), t(Kind.FPG, 130)], Category.DIABETES_CONFIRMED, False),
            ([t(Kind.HBA1C, 6.6), t(Kind.HBA1C, 6.6, 30)], Category.DIABETES_CONFIRMED, False),
            ([t(Kind.HBA1C, 6.6), t(Kind.FPG, 95)], Category.DIABETES_UNCONFIRMED, True),
            # confirmed by two lab results: a third, normal result does not ask for a repeat
            ([t(Kind.HBA1C, 6.6), t(Kind.FPG, 130), t(Kind.OGTT2H, 120)], Category.DIABETES_CONFIRMED, False),
            ([t(Kind.FPG, 138), t(Kind.HBA1C, 5.5, source=Source.PROFILE)], Category.DIABETES_UNCONFIRMED, True),
        ]
        for tests, category, discordant in cases:
            with self.subTest(tests=tests):
                r = self.run_it(tests)
                self.assertEqual(r.category, category)
                self.assertEqual(r.discordant, discordant)

    def test_undated_lab_results_never_confirm(self):
        r = self.run_it([t(Kind.HBA1C, 6.6, dated=False), t(Kind.HBA1C, 6.6, 3, dated=False)])
        self.assertEqual(r.category, Category.DIABETES_UNCONFIRMED)
        self.assertEqual(len(r.counted), 2)  # they still count for the category

    def test_one_dated_and_one_undated_lab_do_not_confirm(self):
        r = self.run_it([t(Kind.HBA1C, 6.6), t(Kind.FPG, 130, 3, dated=False)])
        self.assertEqual(r.category, Category.DIABETES_UNCONFIRMED)

    def test_two_dated_labs_still_confirm(self):
        r = self.run_it([t(Kind.HBA1C, 6.6), t(Kind.FPG, 130, 3), t(Kind.OGTT2H, 120, 1, dated=False)])
        self.assertEqual(r.category, Category.DIABETES_CONFIRMED)

    def test_a_dated_and_an_undated_result_on_one_date_both_count_in_any_order(self):
        dated, undated = t(Kind.HBA1C, 5.4), t(Kind.HBA1C, 6.9, dated=False)
        for tests in ([dated, undated], [undated, dated]):
            r = self.run_it(tests)
            self.assertEqual(r.category, Category.DIABETES_UNCONFIRMED)
            self.assertEqual(set(r.counted), {dated, undated})

    def test_highest_value_wins_within_the_undated_group_too(self):
        low, high = t(Kind.HBA1C, 6.4, dated=False), t(Kind.HBA1C, 6.6, dated=False)
        for tests in ([low, high], [high, low]):
            self.assertEqual(self.run_it(tests).counted, (high,))

    def test_profile_never_confirms(self):
        r = self.run_it([t(Kind.HBA1C, 6.6, source=Source.PROFILE), t(Kind.FPG, 130, source=Source.PROFILE)])
        self.assertEqual(r.category, Category.DIABETES_UNCONFIRMED)

    def test_profile_value_ignored_when_lab_of_same_kind_exists(self):
        profile = t(Kind.HBA1C, 6.6, source=Source.PROFILE)
        r = self.run_it([profile, t(Kind.HBA1C, 6.6)])
        self.assertEqual(r.category, Category.DIABETES_UNCONFIRMED)
        self.assertEqual(r.ignored_profile, (profile,))
        self.assertNotIn(profile, r.counted)

    def test_same_date_lab_and_profile_is_ignored(self):
        profile = t(Kind.HBA1C, 7.2, source=Source.PROFILE)
        r = self.run_it([profile, t(Kind.HBA1C, 5.4)])
        self.assertEqual(r.category, Category.NORMAL)
        self.assertEqual(r.ignored_profile, (profile,))

    def test_newer_profile_value_survives_older_lab(self):
        profile = t(Kind.HBA1C, 7.2, source=Source.PROFILE)
        r = self.run_it([profile, t(Kind.HBA1C, 5.4, 330)])
        self.assertEqual(r.category, Category.DIABETES_UNCONFIRMED)
        self.assertTrue(r.discordant)
        self.assertEqual(r.ignored_profile, ())
        self.assertIn(profile, r.counted)

    def test_older_profile_value_superseded_by_newer_lab(self):
        profile = t(Kind.HBA1C, 7.2, 20, Source.PROFILE)
        r = self.run_it([profile, t(Kind.HBA1C, 5.4, 10)])
        self.assertEqual(r.category, Category.NORMAL)
        self.assertEqual(r.ignored_profile, (profile,))

    def test_undated_lab_never_supersedes_a_profile_value(self):
        profile = t(Kind.HBA1C, 7.0, 4, Source.PROFILE)
        undated = t(Kind.HBA1C, 5.4, 2, dated=False)
        r = self.run_it([profile, undated])
        self.assertEqual(r.category, Category.DIABETES_UNCONFIRMED)
        self.assertEqual(r.ignored_profile, ())
        self.assertCountEqual(r.counted, (profile, undated))

    def test_dated_lab_on_or_after_the_profile_date_still_ignores_it(self):
        profile = t(Kind.HBA1C, 7.0, 4, Source.PROFILE)
        r = self.run_it([profile, t(Kind.HBA1C, 5.4, 4)])
        self.assertEqual(r.category, Category.NORMAL)
        self.assertEqual(r.ignored_profile, (profile,))

    def test_same_date_highest_value_wins_in_any_order(self):
        for source in (Source.LAB, Source.PROFILE):
            low, high = t(Kind.HBA1C, 6.4, source=source), t(Kind.HBA1C, 6.6, source=source)
            a, b = self.run_it([low, high]), self.run_it([high, low])
            with self.subTest(source=source):
                self.assertEqual(a, b)
                self.assertEqual(a.category, Category.DIABETES_UNCONFIRMED)
                self.assertEqual(a.counted, (high,))

    def test_window_edges(self):
        self.assertEqual(self.run_it([t(Kind.HBA1C, 5.4, g.WINDOW_DAYS)]).category, Category.NORMAL)
        self.assertEqual(self.run_it([t(Kind.HBA1C, 5.4, g.WINDOW_DAYS + 1)]).category, Category.INSUFFICIENT)
        r = self.run_it([t(Kind.HBA1C, 6.6, 10), t(Kind.FPG, 130, g.WINDOW_DAYS + 1)])
        self.assertEqual(r.category, Category.DIABETES_UNCONFIRMED)

    def test_diagnosed_overrides(self):
        r = self.run_it([t(Kind.HBA1C, 5.4)], diagnosed=True)
        self.assertEqual(r.category, Category.KNOWN_DIABETES)
        self.assertEqual(r.tier, "high")

    def test_same_kind_same_date_counts_once(self):
        r = self.run_it([t(Kind.HBA1C, 6.6), t(Kind.HBA1C, 6.8)])
        self.assertEqual(r.category, Category.DIABETES_UNCONFIRMED)
        self.assertEqual(len(r.counted), 1)

    def test_tier_mapping(self):
        low = [Category.INSUFFICIENT, Category.NORMAL, Category.PREDIABETES]
        high = [Category.DIABETES_UNCONFIRMED, Category.DIABETES_CONFIRMED, Category.KNOWN_DIABETES]
        samples = {
            Category.INSUFFICIENT: [],
            Category.NORMAL: [t(Kind.HBA1C, 5.4)],
            Category.PREDIABETES: [t(Kind.HBA1C, 6.0)],
            Category.DIABETES_UNCONFIRMED: [t(Kind.HBA1C, 6.6)],
            Category.DIABETES_CONFIRMED: [t(Kind.HBA1C, 6.6), t(Kind.FPG, 130)],
        }
        for c in low + high:
            r = self.run_it(samples.get(c, []), diagnosed=c == Category.KNOWN_DIABETES)
            self.assertEqual(r.category, c)
            self.assertEqual(r.tier, "low" if c in low else "high")
