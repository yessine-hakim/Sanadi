import os
from unittest import mock

import httpx
from django.test import SimpleTestCase, override_settings

from kids import views


def _env(**kw):
    env = {k: v for k, v in os.environ.items() if k != "KIDS_MAIN_ASSISTANT_MODEL"}
    env.update(kw)
    return mock.patch.dict(os.environ, env, clear=True)


class KidsLlmProxyTests(SimpleTestCase):
    @override_settings(LLM_BASE_URL="http://litellm:4000/v1", LLM_API_KEY="mk")
    def test_posts_to_the_proxy_with_the_alias(self):
        with _env(), mock.patch("kids.views.httpx.Client") as client_cls:
            client = client_cls.return_value.__enter__.return_value
            client.post.return_value.json.return_value = {"choices": [{"message": {"content": " hi "}}]}
            result = views._call_kids_llm([{"role": "user", "content": "x"}])
        self.assertEqual(result, ("hi", "sanadi-groq"))
        args, kwargs = client.post.call_args
        self.assertEqual(args[0], "http://litellm:4000/v1/chat/completions")
        self.assertEqual(kwargs["headers"]["Authorization"], "Bearer mk")
        self.assertEqual(kwargs["json"]["model"], "sanadi-groq")

    def test_unconfigured_returns_empty_text_without_a_request(self):
        for base, key in (("", "mk"), ("http://litellm:4000/v1", "")):
            with self.subTest(base=base, key=key), override_settings(LLM_BASE_URL=base, LLM_API_KEY=key):
                with _env(), mock.patch("kids.views.httpx.Client") as client_cls:
                    self.assertEqual(views._call_kids_llm([]), ("", "sanadi-groq"))
                client_cls.assert_not_called()

    def test_kids_model_env_override(self):
        with _env(KIDS_MAIN_ASSISTANT_MODEL="custom-alias"):
            self.assertEqual(views._kids_llm_model(), "custom-alias")

    @override_settings(LLM_BASE_URL="http://litellm:4000/v1", LLM_API_KEY="mk")
    def test_http_error_propagates(self):
        with _env(), mock.patch("kids.views.httpx.Client") as client_cls:
            response = client_cls.return_value.__enter__.return_value.post.return_value
            response.raise_for_status.side_effect = httpx.HTTPStatusError(
                "boom", request=mock.Mock(), response=mock.Mock()
            )
            with self.assertRaises(httpx.HTTPStatusError):
                views._call_kids_llm([])
