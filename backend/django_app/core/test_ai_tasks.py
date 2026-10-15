from __future__ import annotations

import httpx
from django.test import SimpleTestCase

from core.ai_tasks import _reason


def _status_error(code: int, **kw) -> httpx.HTTPStatusError:
    req = httpx.Request("POST", "http://ai.test/x")
    return httpx.HTTPStatusError("boom", request=req, response=httpx.Response(code, request=req, **kw))


class ReasonTests(SimpleTestCase):
    def test_exhausted_transient_errors_share_one_message(self) -> None:
        req = httpx.Request("POST", "http://ai.test/x")
        for exc in (httpx.ReadTimeout("t", request=req), httpx.ConnectError("c", request=req), _status_error(502)):
            self.assertEqual(_reason(exc), "AI service temporarily unavailable.")

    def test_passthrough_and_http_statuses(self) -> None:
        quota = _status_error(429, json={"detail": "Daily AI usage limit reached. Try again tomorrow."})
        self.assertEqual(_reason(quota), "Daily AI usage limit reached. Try again tomorrow.")
        self.assertEqual(_reason(_status_error(503, text="<html>")), "AI service temporarily unavailable.")
        self.assertEqual(_reason(_status_error(500)), "AI service error: HTTP 500")

    def test_other_exceptions_get_generic_text_and_log_the_class(self) -> None:
        with self.assertLogs("core.ai_tasks", level="WARNING") as logs:
            self.assertEqual(_reason(KeyError("http://ai.test/secret")), "Processing failed.")
        self.assertIn("KeyError", logs.output[0])
