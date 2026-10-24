"""ADA glycemic category from a patient's dated tests: a pure function, no database access.

A screening aid, never a diagnosis: the caller words it that way."""
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from enum import StrEnum
from typing import Literal

WINDOW_DAYS = 365


class Kind(StrEnum):
    HBA1C = "hba1c"
    FPG = "fpg"
    OGTT2H = "ogtt2h"


class Source(StrEnum):
    PROFILE = "profile"
    LAB = "lab"


class Category(StrEnum):
    INSUFFICIENT = "insufficient"
    NORMAL = "normal"
    PREDIABETES = "prediabetes"
    DIABETES_UNCONFIRMED = "diabetes_unconfirmed"
    DIABETES_CONFIRMED = "diabetes_confirmed"
    KNOWN_DIABETES = "known_diabetes"


@dataclass(frozen=True)
class Test:
    kind: Kind
    value: float
    on: date
    source: Source
    dated: bool = True  # False for a lab result with no test date, whose `on` is only the upload date


@dataclass(frozen=True)
class Result:
    category: Category
    tier: Literal["low", "high"]
    counted: tuple[Test, ...]
    discordant: bool
    ignored_profile: tuple[Test, ...]


# kind -> (prediabetes from, diabetes from); both inclusive
BANDS = {
    Kind.HBA1C: (5.7, 6.5),
    Kind.FPG: (100, 126),
    Kind.OGTT2H: (140, 200),
}
# kind -> lowest value of the top of the prediabetes band, where ADA repeats the test in 3 to 6 months
NEAR_FROM = {Kind.HBA1C: 6.2, Kind.FPG: 120, Kind.OGTT2H: 190}
HIGH = {Category.DIABETES_UNCONFIRMED, Category.DIABETES_CONFIRMED, Category.KNOWN_DIABETES}


def band(test: Test) -> Literal["normal", "prediabetes", "diabetes"]:
    pre, diabetes = BANDS[test.kind]
    if test.value >= diabetes:
        return "diabetes"
    return "prediabetes" if test.value >= pre else "normal"


def tier_for(category: Category) -> Literal["low", "high"]:
    """The stored tier; FastAPI's fallback copy is checked by contract_tests/test_glycemic_tier_parity.py."""
    return "high" if category in HIGH else "low"


def near_cutoff(test: Test) -> bool:
    return band(test) == "prediabetes" and test.value >= NEAR_FROM[test.kind]


def classify(tests: Sequence[Test], *, diagnosed: bool, today: date) -> Result:
    cutoff = today - timedelta(days=WINDOW_DAYS)
    recent = [x for x in tests if x.on >= cutoff]
    lab_latest: dict[Kind, date] = {}
    for x in recent:
        if x.source == Source.LAB and x.dated:  # an undated result carries only the upload date
            lab_latest[x.kind] = max(x.on, lab_latest.get(x.kind, x.on))
    # A profile value is superseded only by a dated lab result of the same kind on or after it.
    ignored = tuple(x for x in recent if x.source == Source.PROFILE and lab_latest.get(x.kind, date.min) >= x.on)
    # The highest value wins when a kind has several on the same date, so input order never matters. Dated and undated
    # results are separate groups: an undated upload date must not hide a dated result, nor the other way round.
    unique: dict[tuple[Kind, date, bool], Test] = {}
    for x in recent:
        if x not in ignored and x.value >= unique.get((x.kind, x.on, x.dated), x).value:
            unique[(x.kind, x.on, x.dated)] = x
    counted = tuple(unique.values())

    bands = [band(x) for x in counted]
    diabetic = [x for x in counted if band(x) == "diabetes"]
    # An undated lab result (its date is the upload date) could be one report uploaded twice, so it never confirms.
    confirmed = sum(x.source == Source.LAB and x.dated for x in diabetic) >= 2
    if diagnosed:
        category = Category.KNOWN_DIABETES
    elif not counted:
        category = Category.INSUFFICIENT
    elif diabetic:
        category = Category.DIABETES_CONFIRMED if confirmed else Category.DIABETES_UNCONFIRMED
    elif "prediabetes" in bands:
        category = Category.PREDIABETES
    else:
        category = Category.NORMAL
    discordant = not diagnosed and not confirmed and bool(diabetic) and len(diabetic) < len(counted)
    return Result(category, tier_for(category), counted, discordant, ignored)
