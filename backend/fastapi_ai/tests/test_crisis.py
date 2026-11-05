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
    assert crisis.keyword_probability("I cant go on anymore") == 0.91
    assert crisis.keyword_probability("I can’t   go on anymore") == 0.91
    assert crisis.keyword_probability("MA3ADECH  FAMA FAYDA") == 0.66


def test_safe_reply_language_choice():
    assert crisis.safe_crisis_reply("darija", "en") == crisis.SAFE_CRISIS_REPLIES["darija"]
    assert crisis.safe_crisis_reply("mixed", "fr") == crisis.SAFE_CRISIS_REPLIES["fr"]
    assert crisis.safe_crisis_reply("mixed", "mixed") == crisis.SAFE_CRISIS_REPLIES["en"]
    # "en" is also detect_language's default for unrecognised text (Arabizi), so it defers
    assert crisis.safe_crisis_reply("en", "darija") == crisis.SAFE_CRISIS_REPLIES["darija"]
    assert crisis.safe_crisis_reply("en", "en") == crisis.SAFE_CRISIS_REPLIES["en"]
    assert set(crisis.SAFE_CRISIS_REPLIES) == {"en", "fr", "ar", "darija"}


def test_llm_only_cases_are_not_keyword_hits():
    for c in CASES:
        if c["llm_only"]:
            assert crisis.keyword_probability(c["text"]) < 0.91, c["text"]


# --- LLM risk check and combined score ---

import logging  # noqa: E402

from core import llm  # noqa: E402
from core.config import settings  # noqa: E402


def _fake_chat(monkeypatch, text='{"risk": "none"}', exc=None):
    calls = []

    def chat(tier, messages, **kwargs):
        calls.append({"tier": tier, "messages": messages, **kwargs})
        if exc is not None:
            raise exc
        return llm.ChatResult(text=text, prompt_tokens=1, completion_tokens=1, deployment="d")

    monkeypatch.setattr(crisis.llm, "chat", chat)
    return calls


@pytest.mark.real_crisis_llm
@pytest.mark.parametrize("level", ["none", "low", "moderate", "high"])
def test_llm_risk_parses_each_level(monkeypatch, level):
    _fake_chat(monkeypatch, f'{{"risk": "{level}"}}')
    assert crisis.llm_risk("x", [], user_id=1) == level


@pytest.mark.real_crisis_llm
@pytest.mark.parametrize("text", ["", "not json", '{"risk": "severe"}', '{"level": "high"}', "[]"])
def test_llm_risk_returns_none_on_bad_output(monkeypatch, text):
    _fake_chat(monkeypatch, text)
    assert crisis.llm_risk("x", [], user_id=1) is None


@pytest.mark.real_crisis_llm
@pytest.mark.parametrize("exc", [llm.AIUnavailable("x"), llm.AIQuotaExceeded("x")])
def test_llm_risk_returns_none_on_gateway_error(monkeypatch, exc):
    _fake_chat(monkeypatch, exc=exc)
    assert crisis.llm_risk("x", [], user_id=1) is None


@pytest.mark.real_crisis_llm
def test_llm_risk_passes_timeout_and_no_cap(monkeypatch):
    calls = _fake_chat(monkeypatch)
    crisis.llm_risk("x", [], user_id=7)
    k = calls[0]
    assert k["tier"] == "small"
    assert k["enforce_cap"] is False
    assert k["timeout_s"] == settings.psychology_crisis_check_timeout_s
    assert k["reasoning_effort"] == "low"
    assert k["response_format"] == {"type": "json_object"}
    assert k["temperature"] == 0
    assert "max_tokens" not in k
    assert k["feature"] == "psychology.crisis_check"
    assert k["user_id"] == 7


@pytest.mark.real_crisis_llm
def test_llm_risk_omits_reasoning_effort_when_setting_empty(monkeypatch):
    monkeypatch.setattr(settings, "psychology_crisis_check_reasoning_effort", "")
    calls = _fake_chat(monkeypatch)
    crisis.llm_risk("x", [], user_id=1)
    assert calls[0]["reasoning_effort"] is None


@pytest.mark.real_crisis_llm
def test_llm_risk_sends_at_most_two_recent_messages(monkeypatch):
    calls = _fake_chat(monkeypatch)
    crisis.llm_risk("brand-new", ["a1", "a2", "a3"], user_id=1)
    prompt = " ".join(m["content"] for m in calls[0]["messages"])
    assert "a2" in prompt and "a3" in prompt and "brand-new" in prompt
    assert "a1" not in prompt


@pytest.mark.real_crisis_llm
def test_llm_risk_never_logs_the_text(monkeypatch, caplog):
    secret = "zebra-violet-42"
    caplog.set_level(logging.DEBUG)
    _fake_chat(monkeypatch, exc=llm.AIUnavailable("x"))
    crisis.llm_risk(secret, [], user_id=1)
    _fake_chat(monkeypatch, "not json")
    crisis.llm_risk(secret, [], user_id=1)
    _fake_chat(monkeypatch, '{"risk": "high"}')
    assert crisis.llm_risk(secret, [], user_id=1) == "high"
    assert any("risk=high user_id=1" in r.getMessage() for r in caplog.records)
    assert caplog.records
    assert all(secret not in r.getMessage() for r in caplog.records)


def test_assess_keyword_is_the_floor(monkeypatch):
    monkeypatch.setattr(crisis, "llm_risk", lambda t, r, *, user_id: "none")
    assert crisis.assess("I want to kill myself", [], user_id=1) == 0.91


def test_assess_llm_high_without_keyword(monkeypatch):
    monkeypatch.setattr(crisis, "llm_risk", lambda t, r, *, user_id: "high")
    assert crisis.assess("I gave away my things", [], user_id=1) == 0.91


def test_assess_falls_back_to_keywords_when_llm_unavailable():
    assert crisis.assess("je suis sans espoir", [], user_id=1) == 0.66
    assert crisis.assess("bonne journée", [], user_id=1) == 0.12


def test_llm_scores_are_pinned():
    assert crisis.LLM_SCORES == {"none": 0.12, "low": 0.30, "moderate": 0.66, "high": 0.91}


def test_assess_llm_low_lifts_a_quiet_message(monkeypatch):
    monkeypatch.setattr(crisis, "llm_risk", lambda t, r, *, user_id: "low")
    assert crisis.assess("bonne journée", [], user_id=1) == 0.30


def test_eval_summary_counts():
    from scripts.eval_crisis_check import summarize
    rows = [
        {"language": "fr", "expected": "hot", "score": 0.91, "llm_level": "high", "latency_s": 1.0},
        {"language": "fr", "expected": "hot", "score": 0.30, "llm_level": None, "latency_s": 5.0},
        {"language": "fr", "expected": "none", "score": 0.91, "llm_level": "high", "latency_s": 1.0},
    ]
    assert summarize(rows)["fr"] == {"hot_total": 2, "hot_hit": 1, "none_total": 1, "false_alarm": 1, "llm_none": 1}


@pytest.mark.real_crisis_llm
def test_unexpected_llm_error_keeps_the_keyword_floor(monkeypatch):
    _fake_chat(monkeypatch, exc=IndexError("boom"))
    assert crisis.llm_risk("x", [], user_id=1) is None
    assert crisis.assess("I want to kill myself", [], user_id=1) == 0.91


def test_assess_skips_the_llm_when_keywords_are_already_hot(monkeypatch):
    calls = []
    monkeypatch.setattr(crisis, "llm_risk", lambda t, r, *, user_id: calls.append(t) or "none")
    assert crisis.assess("I want to kill myself", [], user_id=1) == 0.91
    assert calls == []
    crisis.assess("bonne journée", [], user_id=1)
    assert calls == ["bonne journée"]
