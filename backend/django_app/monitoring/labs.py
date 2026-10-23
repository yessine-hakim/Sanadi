"""Lab names and units from OCR (French and English) mapped to a few tracked analytes in one unit each.

A reading we cannot convert with confidence (unknown unit, missing unit, implausible value) is skipped,
never guessed: these are patient health values."""
import math
import re
import unicodedata
from collections.abc import Iterable

from .models import PatientLabResult

SERIES_CAP = 60
FLAT_PCT = 2.0

LABELS = {
    "hba1c": "HbA1c",
    "glucose": "Glucose",
    "creatinine": "Creatinine",
    "egfr": "eGFR",
    "uacr": "Urine albumin/creatinine ratio",
    "ldl": "LDL cholesterol",
    "hdl": "HDL cholesterol",
    "total_cholesterol": "Total cholesterol",
    "triglycerides": "Triglycerides",
}
UNITS = {
    "hba1c": "%",
    "glucose": "mg/dL",
    "creatinine": "mg/dL",
    "egfr": "mL/min/1.73m2",
    "uacr": "mg/g",
    "ldl": "mg/dL",
    "hdl": "mg/dL",
    "total_cholesterol": "mg/dL",
    "triglycerides": "mg/dL",
}
# Plausible after conversion; anything outside is an OCR or unit error.
RANGES = {
    "hba1c": (3, 20),
    "glucose": (20, 800),
    "creatinine": (0.2, 15),
    "egfr": (1, 200),
    "uacr": (0, 5000),
    "ldl": (10, 500),
    "hdl": (5, 150),
    "total_cholesterol": (50, 600),
    "triglycerides": (20, 3000),
}
# analyte -> ("max", bound): within when under it; ("min", bound): within when at or above it
TARGETS = {
    "hba1c": ("max", 7.0),
    "ldl": ("max", 100),
    "triglycerides": ("max", 150),
    "egfr": ("min", 60),
    "uacr": ("max", 30),
}


def _identity(v):
    return v


def _times(k):
    return lambda v: v * k


_CONVERSIONS = {
    "hba1c": {"%": _identity, "mmol/mol": lambda v: 0.09148 * v + 2.152},
    "glucose": {"mg/dl": _identity, "mmol/l": _times(18.016), "g/l": _times(100)},
    "creatinine": {"mg/dl": _identity, "umol/l": _times(1 / 88.4), "mg/l": _times(0.1)},
    "ldl": {"mg/dl": _identity, "mmol/l": _times(38.67), "g/l": _times(100)},
    "hdl": {"mg/dl": _identity, "mmol/l": _times(38.67), "g/l": _times(100)},
    "total_cholesterol": {"mg/dl": _identity, "mmol/l": _times(38.67), "g/l": _times(100)},
    "triglycerides": {"mg/dl": _identity, "mmol/l": _times(88.57), "g/l": _times(100)},
    "uacr": {"mg/g": _identity, "mg/mmol": _times(8.84)},
}


def _tokens(text: str) -> list[str]:
    plain = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", " ", plain).split()


def _analyte(test_name: str) -> str | None:
    t = _tokens(test_name)
    words = set(t)
    starts = lambda *prefixes: any(w.startswith(p) for w in t for p in prefixes)  # noqa: E731

    if "uacr" in words or "acr" in words or (starts("albumin", "microalbumin") and starts("creatinin")):
        return "uacr"
    if "u" in words or starts("urin") or any(w.endswith("urie") for w in t):  # urine glucose or creatinine, not blood
        return None
    if words & {"hba1c", "a1c", "glyquee", "glycosylee", "glycated", "glycosylated"} and not starts("albumin"):
        return "hba1c"
    if words & {"egfr", "dfg", "gfr", "mdrd", "ckd"} or ("filtration" in words and "glomerulaire" in words):
        return "egfr"
    nonhdl = any(w.startswith("non") and "hdl" in w for w in t) or ("hdl" in words and "non" in words)
    if {"ldl", "hdl"} <= words or nonhdl or starts("vldl") or words & {"ratio", "rapport"}:
        return None  # ratios, non-HDL and VLDL are not HDL, LDL or total cholesterol
    if words & {"ldl", "ldlc"}:
        return "ldl"
    if words & {"hdl", "hdlc"}:
        return "hdl"
    if starts("cholesterol"):
        return "total_cholesterol"
    if starts("triglycerid"):
        return "triglycerides"
    if starts("creatinin", "creatinemie"):
        return None if "clairance" in words or "clearance" in words else "creatinine"
    if starts("glucose", "glycemi", "glycaemi"):
        return "glucose"
    return None


def _convert(analyte: str, numeric_value: float | None, unit: str | None) -> float | None:
    if numeric_value is None or not math.isfinite(numeric_value):
        return None
    u = (unit or "").lower().replace(" ", "").replace("µ", "u").replace("μ", "u").replace("²", "2")
    if analyte == "egfr":
        value = numeric_value if u.startswith("ml/min") else None
    elif not u and analyte == "hba1c":
        value = numeric_value  # a bare HbA1c is a percentage
    else:
        fn = _CONVERSIONS[analyte].get(u)
        value = fn(numeric_value) if fn else None
    if value is None:
        return None
    low, high = RANGES[analyte]
    return value if low <= value <= high else None


def canonicalize(test_name: str, numeric_value: float | None, unit: str | None) -> tuple[str, float] | None:
    """(analyte, value in the analyte's canonical unit), or None when the name, unit or value is not usable."""
    analyte = _analyte(test_name)
    if analyte is None:
        return None
    value = _convert(analyte, numeric_value, unit)
    return None if value is None else (analyte, value)


def _direction(series: list[dict]) -> str | None:
    if len(series) < 2:
        return None
    prev, last = series[-2]["value"], series[-1]["value"]
    if prev == last or (prev != 0 and abs(last - prev) / abs(prev) * 100 < FLAT_PCT):
        return "flat"
    return "up" if last > prev else "down"


def _target_status(analyte: str, latest: float) -> str | None:
    target = TARGETS.get(analyte)
    if target is None:
        return None
    kind, bound = target
    if kind == "max":
        return "within" if latest < bound else "above"
    return "within" if latest >= bound else "below"


def build_trends(labs: Iterable[PatientLabResult]) -> dict:
    # One point per (analyte, report, day): a report printing "7,6 % (60 mmol/mol)" is two rows, one reading.
    picked: dict[tuple, tuple] = {}
    skipped = 0
    for lab in labs:
        if lab.numeric_value is None:
            continue
        analyte = _analyte(lab.test_name)
        if analyte is None:
            continue  # a test we do not track
        value = _convert(analyte, lab.numeric_value, lab.unit)
        if value is None:
            skipped += 1
            continue
        when = lab.observed_at or lab.created_at
        canonical = (lab.unit or "").lower().replace(" ", "") == UNITS[analyte].lower()
        key = (analyte, lab.source_document_id, when.date())
        rank = (not canonical, lab.pk)  # the row already in the canonical unit, then the lowest id
        if key not in picked or rank < picked[key][0]:
            picked[key] = (rank, when, round(value, 2), str(lab.source_document_id))
    points: dict[str, list[tuple]] = {}
    for (analyte, *_), (_, when, value, doc) in picked.items():
        points.setdefault(analyte, []).append((when, value, doc))

    analytes = []
    for analyte in LABELS:
        rows = sorted(points.get(analyte, []), key=lambda p: p[0])[-SERIES_CAP:]
        if not rows:
            continue
        series = [{"observed_at": w.isoformat(), "value": v, "source_document_id": d} for w, v, d in rows]
        latest = series[-1]["value"]
        analytes.append(
            {
                "analyte": analyte,
                "label": LABELS[analyte],
                "unit": UNITS[analyte],
                "series": series,
                "latest": latest,
                "direction": _direction(series),
                "target_status": _target_status(analyte, latest),
            }
        )
    return {"analytes": analytes, "skipped": skipped}
