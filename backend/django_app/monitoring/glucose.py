"""Glucose constants (integer mg/dL) and pure summary helpers."""

from collections import defaultdict
from collections.abc import Iterable, Sequence
from datetime import datetime
from statistics import mean, stdev

from django.utils import timezone

MIN_MG_DL = 20
MAX_MG_DL = 600
TARGET_LOW = 70
TARGET_HIGH = 180
SEVERE_LOW = 54
VERY_HIGH = 250


def summarize(values: Sequence[int]) -> dict:
    n = len(values)
    if n == 0:
        keys = ("mean_mg_dl", "cv_pct", "pct_in_range", "pct_below_70", "pct_below_54",
                "pct_above_180", "pct_above_250", "gmi")
        return {"count": 0, **dict.fromkeys(keys)}

    def pct(pred) -> float:
        return round(100 * sum(1 for v in values if pred(v)) / n, 1)

    avg = float(mean(values))
    return {
        "count": n,
        "mean_mg_dl": round(avg, 1),
        "cv_pct": round(100 * stdev(values) / avg, 1) if n > 1 else None,
        "pct_in_range": pct(lambda v: TARGET_LOW <= v <= TARGET_HIGH),
        "pct_below_70": pct(lambda v: v < TARGET_LOW),
        "pct_below_54": pct(lambda v: v < SEVERE_LOW),
        "pct_above_180": pct(lambda v: v > TARGET_HIGH),
        "pct_above_250": pct(lambda v: v > VERY_HIGH),
        "gmi": round(3.31 + 0.02392 * avg, 1) if n >= 10 else None,
    }


def daily(readings: Iterable[tuple[datetime, int]]) -> list[dict]:
    days: dict[str, list[int]] = defaultdict(list)
    for at, value in readings:
        days[timezone.localtime(at).date().isoformat()].append(value)
    return [
        {"date": d, "mean": float(round(mean(v), 1)), "min": min(v), "max": max(v), "count": len(v)}
        for d, v in sorted(days.items())
    ]
