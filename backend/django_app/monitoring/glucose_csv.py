"""Parse glucose CSV exports (LibreView, Dexcom Clarity) into naive local (time, mg/dL) rows.

Errors and exception messages carry only a row number and a reason code, never content from the file."""

import csv
import io
import math
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from django.utils import timezone

from .glucose import MAX_MG_DL, MIN_MG_DL

MAX_ROWS = 60_000
MAX_ERRORS = 10
MMOL_TO_MG_DL = 18.016
DATE_ORDERS = ("dmy", "mdy")
FUTURE_SLACK = timedelta(minutes=5)
MIN_YEAR = 2000  # older dates are a mangled year, not a reading

# D-M-Y, M-D-Y or Y-M-D with -, / or . and a time; seconds and AM/PM optional.
_DATE_TIME = re.compile(
    r"(\d{1,4})[-/.](\d{1,2})[-/.](\d{1,4})[ T]+(\d{1,2}):(\d{2})(?::(\d{2})(?:\.\d+)?)?\s*([ap]m)?", re.IGNORECASE
)


class CsvImportError(ValueError):
    """The message is the safe `detail` code the view answers with."""

    code = "unreadable_csv"

    def __init__(self):
        super().__init__(self.code)


class CsvUnreadable(CsvImportError):
    code = "unreadable_csv"


class CsvTooLarge(CsvImportError):
    code = "file_too_large"


class AmbiguousDateOrder(CsvImportError):
    code = "ambiguous_date_order"


class _Reject(Exception):
    pass


@dataclass
class ParsedCsv:
    rows: list[tuple[datetime, int]] = field(default_factory=list)
    rejected: int = 0
    errors: list[str] = field(default_factory=list)


def _is_glucose(header: str) -> bool:
    # "/min" leaves out Clarity's "Glucose Rate of Change (mg/dL/min)"
    return "glucose" in header and ("mg/dl" in header or "mmol" in header) and "/min" not in header


def _columns(cells: list[str]):
    """(timestamp column, glucose columns) when this row is the header, else None."""
    low = [c.strip().lower() for c in cells]
    ts = next((i for i, h in enumerate(low) if "timestamp" in h), None)
    glucose = [i for i, h in enumerate(low) if i != ts and _is_glucose(h)]
    return (ts, glucose) if ts is not None and glucose else None


def _decode(data: bytes) -> str:
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = data.decode("latin-1")
    if "\x00" in text:  # a binary file renamed .csv
        raise CsvUnreadable
    return text


def _delimiter(text: str) -> str:
    # Sniff the header line only: data rows with decimal commas would vote for ",".
    for line in io.StringIO(text, newline=None):
        low = line.lower()
        if "timestamp" in low and "glucose" in low and ("mg/dl" in low or "mmol" in low):
            try:
                return csv.Sniffer().sniff(line, delimiters=",;\t").delimiter
            except csv.Error:
                return ","
    raise CsvUnreadable


def _cell(cells: list[str], i: int) -> str:
    return cells[i].strip() if i < len(cells) else ""


def _mg_dl(raw: str, mmol: bool) -> int:
    if not raw:
        raise _Reject("value missing")
    try:
        value = float(raw.replace(",", "."))
    except ValueError:
        raise _Reject("value not numeric") from None
    if not math.isfinite(value):
        raise _Reject("value not numeric")
    mg = round(value * MMOL_TO_MG_DL if mmol else value)
    if not MIN_MG_DL <= mg <= MAX_MG_DL:
        raise _Reject("value out of range")
    return mg


def _date_order(stamps: list[str], date_order: str | None) -> str:
    if date_order:
        return date_order
    day_first = month_first = undecided = False
    for stamp in stamps:
        m = _DATE_TIME.fullmatch(stamp)
        if m is None or len(m[1]) == 4:  # ISO-like or not a date: no order needed
            continue
        a, b = int(m[1]), int(m[2])
        day_first |= a > 12
        month_first |= b > 12
        undecided |= a != b
    if day_first != month_first:
        return "dmy" if day_first else "mdy"
    if day_first or undecided:
        raise AmbiguousDateOrder
    return "dmy"  # every date reads the same both ways


def _time(stamp: str, order: str, latest: datetime) -> datetime:
    try:
        at = datetime.fromisoformat(stamp)
    except ValueError:
        m = _DATE_TIME.fullmatch(stamp)
        if m is None:
            raise _Reject("unparseable time") from None
        a, b, c, hour, minute, second, ampm = m.groups()
        if len(a) == 4:
            year, month, day = int(a), int(b), int(c)
        else:
            day, month = (int(a), int(b)) if order == "dmy" else (int(b), int(a))
            year = int(c) + (2000 if len(c) == 2 else 0)
        hour = int(hour)
        if ampm:
            if not 1 <= hour <= 12:
                raise _Reject("unparseable time") from None
            hour = hour % 12 + (12 if ampm.lower() == "pm" else 0)
        try:
            at = datetime(year, month, day, hour, int(minute), int(second or 0))
        except ValueError:
            raise _Reject("unparseable time") from None
    if at.tzinfo is not None:
        at = timezone.localtime(at).replace(tzinfo=None)
    if at > latest or at.year < MIN_YEAR:
        raise _Reject("time out of range")
    return at


def parse_glucose_csv(data: bytes, date_order: str | None = None) -> ParsedCsv:
    if date_order not in (None, *DATE_ORDERS):
        raise ValueError("date_order must be dmy or mdy")
    text = _decode(data)
    reader = csv.reader(io.StringIO(text, newline=None), delimiter=_delimiter(text))
    header = columns = event = None
    record_type = False
    count = 0
    stamps: list[str] = []  # every data row's time, for the day/month order
    pending: list[tuple[int, str, int]] = []
    bad: list[tuple[int, str]] = []
    try:
        for cells in reader:
            if header is None:
                columns = _columns(cells)
                if columns:
                    header = [c.strip().lower() for c in cells]
                    event = next((i for i, h in enumerate(header) if "event type" in h), None)
                    record_type = "record type" in header
                continue
            if not any(c.strip() for c in cells) or [c.strip().lower() for c in cells] == header:
                continue
            count += 1
            if count > MAX_ROWS:
                raise CsvTooLarge
            if event is not None and _cell(cells, event).upper() != "EGV":  # Clarity: only EGV rows are readings
                continue
            col = next((i for i in columns[1] if _cell(cells, i)), None)  # first non-empty glucose column
            if col is None and record_type:  # LibreView ketone, insulin, food and note rows are not readings
                continue
            stamp = _cell(cells, columns[0])
            stamps.append(stamp)
            col = columns[1][0] if col is None else col
            try:
                pending.append((reader.line_num, stamp, _mg_dl(_cell(cells, col), "mmol" in header[col])))
            except _Reject as exc:
                bad.append((reader.line_num, str(exc)))
    except csv.Error:
        raise CsvUnreadable from None
    if header is None:
        raise CsvUnreadable

    order = _date_order(stamps, date_order)
    latest = timezone.localtime().replace(tzinfo=None) + FUTURE_SLACK
    parsed = ParsedCsv()
    for line, stamp, mg in pending:
        try:
            parsed.rows.append((_time(stamp, order, latest), mg))
        except _Reject as exc:
            bad.append((line, str(exc)))
    bad.sort()
    parsed.rejected = len(bad)
    parsed.errors = [f"row {line}: {reason}" for line, reason in bad[:MAX_ERRORS]]
    return parsed
