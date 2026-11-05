import json
from pathlib import Path

import pytest

from psychology import crisis

CASES = json.loads((Path(__file__).parent / "fixtures" / "crisis_cases.json").read_text(encoding="utf-8"))
SCORE = {"hot": 0.91, "medium": 0.66, "none": 0.12}


@pytest.mark.parametrize("case", [c for c in CASES if not c["llm_only"]], ids=lambda c: c["text"])
def test_fixture_cases_score_as_labelled(case):
    assert crisis.keyword_probability(case["text"]) == SCORE[case["expected"]]


def test_fixture_covers_every_language_and_label():
    seen = {(c["language"], c["expected"]) for c in CASES if not c["llm_only"]}
    for lang in ("en", "fr", "ar", "darija", "arabizi"):
        assert {(lang, "hot"), (lang, "none")} <= seen


def test_arabic_spelling_variants_match():
    assert crisis.keyword_probability("اريد ان اموت") == 0.91  # no hamza
    assert crisis.keyword_probability("أُرِيدُ أَنْ أَمُوتَ") == 0.91  # diacritics
    assert crisis.keyword_probability("فقدت الامـــل") == 0.66  # tatweel


def test_spacing_and_apostrophes_do_not_matter():
    assert crisis.keyword_probability("I cant go on") == 0.91
    assert crisis.keyword_probability("I can’t   go on") == 0.91
    assert crisis.keyword_probability("MA3ADECH  FAMA FAYDA") == 0.66


def test_safe_reply_language_choice():
    assert crisis.safe_crisis_reply("darija", "en") == crisis.SAFE_CRISIS_REPLIES["darija"]
    assert crisis.safe_crisis_reply("mixed", "fr") == crisis.SAFE_CRISIS_REPLIES["fr"]
    assert crisis.safe_crisis_reply("mixed", "mixed") == crisis.SAFE_CRISIS_REPLIES["en"]
    assert set(crisis.SAFE_CRISIS_REPLIES) == {"en", "fr", "ar", "darija"}


def test_llm_only_cases_are_not_keyword_hits():
    for c in CASES:
        if c["llm_only"]:
            assert crisis.keyword_probability(c["text"]) < 0.91, c["text"]
