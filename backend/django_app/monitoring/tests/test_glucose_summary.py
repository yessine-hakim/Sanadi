from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from django.test import SimpleTestCase

from monitoring.glucose import daily, summarize

TUNIS = ZoneInfo("Africa/Tunis")


class SummarizeTests(SimpleTestCase):
    def test_mixed_readings(self):
        self.assertEqual(
            summarize([60, 100, 100, 200, 300]),
            {
                "count": 5,
                "mean_mg_dl": 152.0,
                "cv_pct": 64.2,
                "pct_in_range": 40.0,
                "pct_below_70": 20.0,
                "pct_below_54": 0.0,
                "pct_above_180": 40.0,
                "pct_above_250": 20.0,
                "gmi": None,
            },
        )

    def test_gmi_needs_ten_readings(self):
        self.assertEqual(summarize([154] * 10)["gmi"], 7.0)
        self.assertIsNone(summarize([154] * 9)["gmi"])

    def test_empty(self):
        out = summarize([])
        self.assertEqual(out["count"], 0)
        self.assertTrue(all(v is None for k, v in out.items() if k != "count"))

    def test_single_reading_has_no_cv(self):
        out = summarize([100])
        self.assertIsNone(out["cv_pct"])
        self.assertEqual(out["mean_mg_dl"], 100.0)

    def test_edges(self):
        self.assertEqual(summarize([54])["pct_below_54"], 0.0)
        self.assertEqual(summarize([54])["pct_below_70"], 100.0)
        self.assertEqual(summarize([70])["pct_in_range"], 100.0)
        self.assertEqual(summarize([180])["pct_in_range"], 100.0)
        self.assertEqual(summarize([250])["pct_above_250"], 0.0)
        self.assertEqual(summarize([250])["pct_above_180"], 100.0)


class DailyTests(SimpleTestCase):
    def test_groups_by_local_day(self):
        out = daily(
            [
                (datetime(2026, 10, 22, 23, 30, tzinfo=UTC), 120),  # 00:30 on the 23rd in Tunis
                (datetime(2026, 10, 22, 22, 30, tzinfo=UTC), 110),  # 23:30 on the 22nd in Tunis
            ]
        )
        self.assertEqual([d["date"] for d in out], ["2026-10-22", "2026-10-23"])
        self.assertIsInstance(out[0]["mean"], float)

    def test_day_numbers(self):
        out = daily(
            [(datetime(2026, 10, 22, h, 0, tzinfo=TUNIS), v) for h, v in ((8, 100), (12, 150), (18, 200))]
        )
        self.assertEqual(out, [{"date": "2026-10-22", "mean": 150.0, "min": 100, "max": 200, "count": 3}])
