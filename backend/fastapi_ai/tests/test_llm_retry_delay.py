import httpx
import openai

from core import llm


def test_retry_pauses_before_the_second_attempt(monkeypatch):
    slept: list[float] = []
    monkeypatch.setattr(llm, "_sleep", slept.append)
    attempts: list[int] = []

    def flaky(**_):
        attempts.append(1)
        if len(attempts) == 1:
            raise openai.APITimeoutError(request=httpx.Request("POST", "http://azure.test"))
        return "ok"

    assert llm._with_retry(flaky) == "ok"
    assert slept == [llm._RETRY_DELAY_S]


def test_no_pause_when_the_first_attempt_succeeds(monkeypatch):
    slept: list[float] = []
    monkeypatch.setattr(llm, "_sleep", slept.append)
    assert llm._with_retry(lambda **_: "ok") == "ok"
    assert slept == []
