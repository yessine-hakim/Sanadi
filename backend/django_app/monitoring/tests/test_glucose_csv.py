# The fixture layouts (LibreView patient export, Dexcom Clarity export) come from the University of
# Michigan example page (https://teamdynamix.umich.edu/TDClient/210/DepressionCenter/Questions/Details/100073),
# not vendor documentation; check them against a real export.
from datetime import datetime
from pathlib import Path

from django.test import SimpleTestCase

from monitoring.glucose_csv import (
    MAX_ROWS,
    AmbiguousDateOrder,
    CsvTooLarge,
    CsvUnreadable,
    parse_glucose_csv,
)

FIXTURES = Path(__file__).parent / "fixtures"


def _parse(text: str, **kw):
    return parse_glucose_csv(text.encode("utf-8"), **kw)


class FixtureTests(SimpleTestCase):
    def test_libreview_patient_export(self):
        parsed = parse_glucose_csv((FIXTURES / "libreview_patient.csv").read_bytes())
        self.assertEqual((len(parsed.rows), parsed.rejected), (6, 0))
        # month-first is inferred from 10-14-2026; record type 1 rows use the scan column
        self.assertEqual(parsed.rows[0], (datetime(2026, 10, 14, 8, 0), 112))
        self.assertEqual(parsed.rows[3], (datetime(2026, 10, 14, 8, 41), 140))
        self.assertEqual(parsed.errors, [])  # ketone, insulin, food and note rows (types 3-6) are not readings

    def test_libreview_unparseable_glucose_is_still_rejected(self):
        parsed = _parse(
            "Device,Serial Number,Device Timestamp,Record Type,Historic Glucose mg/dL,Scan Glucose mg/dL\n"
            "Libre,1,10-14-2026 08:00,0,HI,\n"
            "Libre,1,10-14-2026 08:15,0,700,\n"
            "Libre,1,10-14-2026 08:30,4,,\n"
            "Libre,1,10-14-2026 08:45,0,110,\n"
        )
        self.assertEqual(parsed.rows, [(datetime(2026, 10, 14, 8, 45), 110)])
        self.assertEqual(parsed.errors, ["row 2: value not numeric", "row 3: value out of range"])

    def test_dexcom_clarity_export(self):
        parsed = parse_glucose_csv((FIXTURES / "dexcom_clarity.csv").read_bytes())
        # 5 EGV rows, the Low one is rejected; calibration, alert and patient-info rows are not readings
        self.assertEqual([v for _, v in parsed.rows], [120, 124, 129, 58])
        self.assertEqual(parsed.rejected, 1)
        self.assertEqual(parsed.errors, ["row 10: value not numeric"])


class TimestampTests(SimpleTestCase):
    def test_iso_time(self):
        parsed = _parse("Timestamp,Glucose mg/dL\n2026-10-01T08:30:00,110\n")
        self.assertEqual(parsed.rows, [(datetime(2026, 10, 1, 8, 30), 110)])

    def test_iso_with_zone_is_converted_to_local_time(self):
        parsed = _parse("Timestamp,Glucose mg/dL\n2026-10-01T07:30:00Z,110\n2026-10-01T09:45:00+02:00,111\n")
        self.assertEqual(parsed.rows, [(datetime(2026, 10, 1, 8, 30), 110), (datetime(2026, 10, 1, 8, 45), 111)])

    def test_day_first_is_inferred(self):
        parsed = _parse("Timestamp,Glucose mg/dL\n13-01-2026 08:00,110\n02-01-2026 09:00,120\n")
        self.assertEqual(
            parsed.rows, [(datetime(2026, 1, 13, 8, 0), 110), (datetime(2026, 1, 2, 9, 0), 120)]
        )

    def test_ambiguous_only_dates_need_an_order(self):
        text = "Timestamp,Glucose mg/dL\n03-04-2026 08:00,110\n"
        with self.assertRaises(AmbiguousDateOrder):
            _parse(text)
        self.assertEqual(_parse(text, date_order="dmy").rows, [(datetime(2026, 4, 3, 8, 0), 110)])
        self.assertEqual(_parse(text, date_order="mdy").rows, [(datetime(2026, 3, 4, 8, 0), 110)])

    def test_same_day_and_month_needs_no_order(self):
        self.assertEqual(
            _parse("Timestamp,Glucose mg/dL\n05-05-2026 08:00,110\n").rows, [(datetime(2026, 5, 5, 8, 0), 110)]
        )

    def test_contradicting_dates_are_ambiguous_until_an_order_is_given(self):
        text = "Timestamp,Glucose mg/dL\n13-01-2026 08:00,110\n01-14-2026 08:00,120\n"
        with self.assertRaises(AmbiguousDateOrder):
            _parse(text)
        parsed = _parse(text, date_order="dmy")
        self.assertEqual(parsed.rows, [(datetime(2026, 1, 13, 8, 0), 110)])
        self.assertEqual((parsed.rejected, parsed.errors), (1, ["row 3: unparseable time"]))

    def test_iso_and_day_first_mixed_in_one_file(self):
        parsed = _parse("Timestamp,Glucose mg/dL\n2026-01-02 08:00,110\n13/01/2026 08:00,120\n")
        self.assertEqual(
            parsed.rows, [(datetime(2026, 1, 2, 8, 0), 110), (datetime(2026, 1, 13, 8, 0), 120)]
        )

    def test_two_digit_years_am_pm_and_seconds(self):
        parsed = _parse(
            "Timestamp,Glucose mg/dL\n"
            "10-22-2026 8:30 PM,110\n"
            "10/22/26 12:15 AM,111\n"
            "10.22.2026 12:05:30 pm,112\n"
            "10-22-2026 07:00:15,113\n"
        )
        self.assertEqual(
            parsed.rows,
            [
                (datetime(2026, 10, 22, 20, 30), 110),
                (datetime(2026, 10, 22, 0, 15), 111),
                (datetime(2026, 10, 22, 12, 5, 30), 112),
                (datetime(2026, 10, 22, 7, 0, 15), 113),
            ],
        )

    def test_unparseable_future_and_ancient_times_are_rejected(self):
        parsed = _parse(
            "Timestamp,Glucose mg/dL\n"
            "yesterday,110\n"
            "2026-02-30 08:00,110\n"
            "2026-10-01 25:00,110\n"
            "10-22-2026 13:00 PM,110\n"
            ",110\n"
            "2099-01-01T08:00:00,110\n"
            "1999-12-31T08:00:00,110\n"
            "2026-10-01T08:00:00,110\n"
        )
        self.assertEqual(parsed.rows, [(datetime(2026, 10, 1, 8, 0), 110)])
        self.assertEqual(parsed.rejected, 7)
        self.assertEqual(
            parsed.errors,
            [
                "row 2: unparseable time",
                "row 3: unparseable time",
                "row 4: unparseable time",
                "row 5: unparseable time",
                "row 6: unparseable time",
                "row 7: time out of range",
                "row 8: time out of range",
            ],
        )


class ValueTests(SimpleTestCase):
    def test_bom_crlf_semicolon_and_decimal_comma_mmol(self):
        data = "﻿Timestamp;Glucose mmol/L\r\n2026-10-01 08:00;5,6\r\n".encode("utf-8")
        self.assertEqual(parse_glucose_csv(data).rows, [(datetime(2026, 10, 1, 8, 0), 101)])

    def test_clarity_mmol_header(self):
        parsed = _parse(
            "Index,Timestamp (YYYY-MM-DDThh:mm:ss),Event Type,Glucose Value (mmol/L)\n1,2026-10-01T08:00:00,EGV,5.6\n"
        )
        self.assertEqual(parsed.rows, [(datetime(2026, 10, 1, 8, 0), 101)])

    def test_bad_values_are_rejected_without_their_content(self):
        parsed = _parse(
            "Timestamp,Glucose mg/dL\n"
            "2026-10-01 08:00,High\n"
            "2026-10-01 08:05,\n"
            "2026-10-01 08:10,15\n"
            "2026-10-01 08:15,700\n"
            "2026-10-01 08:20,1e400\n"
            "2026-10-01 08:25,nan\n"
            "2026-10-01 08:30,99999999999999999999\n"
            "2026-10-01 08:35,600\n"
            "2026-10-01 08:40,20\n"
        )
        self.assertEqual([v for _, v in parsed.rows], [600, 20])
        self.assertEqual(parsed.rejected, 7)
        self.assertEqual(
            parsed.errors,
            [
                "row 2: value not numeric",
                "row 3: value missing",
                "row 4: value out of range",
                "row 5: value out of range",
                "row 6: value not numeric",
                "row 7: value not numeric",
                "row 8: value out of range",
            ],
        )

    def test_at_most_ten_errors(self):
        rows = "".join(f"2026-10-01 08:{i:02d},High\n" for i in range(15))
        parsed = _parse("Timestamp,Glucose mg/dL\n" + rows)
        self.assertEqual((parsed.rejected, len(parsed.errors)), (15, 10))

    def test_rate_of_change_is_not_a_glucose_value(self):
        parsed = _parse(
            "Timestamp (YYYY-MM-DDThh:mm:ss),Event Type,Glucose Value (mg/dL),Glucose Rate of Change (mg/dL/min)\n"
            "2026-10-01T08:00:00,EGV,,2\n"
        )
        self.assertEqual((parsed.rows, parsed.errors), ([], ["row 2: value missing"]))


class ShapeTests(SimpleTestCase):
    def test_no_header_is_unreadable(self):
        for text in ("", "a,b\n1,2\n", "Time,Glucose mg/dL\n2026-10-01 08:00,110\n", "Timestamp,Value\n"):
            with self.subTest(text=text), self.assertRaises(CsvUnreadable):
                _parse(text)

    def test_binary_file_is_unreadable(self):
        png = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01" + bytes(range(256))
        with self.assertRaises(CsvUnreadable):
            parse_glucose_csv(png)

    def test_header_only(self):
        for text in ("Timestamp,Glucose mg/dL", "Timestamp,Glucose mg/dL\n\n\n"):
            parsed = _parse(text)
            self.assertEqual((parsed.rows, parsed.rejected, parsed.errors), ([], 0, []))

    def test_short_rows_blank_lines_quotes_and_repeated_header(self):
        parsed = _parse(
            "Device,Device Timestamp,Historic Glucose mg/dL,Notes\n"
            '"Libre, reader",2026-10-01 08:00,110\n'
            "\n"
            "Libre\n"
            "Device,Device Timestamp,Historic Glucose mg/dL,Notes\n"
            '"x;y",2026-10-01 08:05,120,"note, with comma"\n'
            ",,,\n"
        )
        self.assertEqual([v for _, v in parsed.rows], [110, 120])
        self.assertEqual((parsed.rejected, parsed.errors), (1, ["row 4: value missing"]))

    def test_provider_export_with_two_metadata_lines_and_latin1(self):
        data = (
            "Patient,Dossier é\nGlucose Data,Generated on,22-10-2026\n"
            "Device,Serial Number,Device Timestamp,Record Type,Historic Glucose mmol/L,Scan Glucose mmol/L\n"
            "Libre,1,22-10-2026 08:00,0,\"5,6\",\n"
        ).encode("latin-1")
        self.assertEqual(parse_glucose_csv(data).rows, [(datetime(2026, 10, 22, 8, 0), 101)])

    def test_tab_delimiter(self):
        parsed = _parse("Timestamp\tGlucose mg/dL\n2026-10-01 08:00\t110\n")
        self.assertEqual(parsed.rows, [(datetime(2026, 10, 1, 8, 0), 110)])

    def test_row_limit(self):
        header = "Timestamp,Glucose mg/dL\n"
        row = "2026-10-01 08:00,110\n"
        self.assertEqual(len(_parse(header + row * MAX_ROWS).rows), MAX_ROWS)
        with self.assertRaises(CsvTooLarge):
            _parse(header + row * (MAX_ROWS + 1))

    def test_bad_date_order_value(self):
        with self.assertRaises(ValueError):
            _parse("Timestamp,Glucose mg/dL\n", date_order="ymd")
