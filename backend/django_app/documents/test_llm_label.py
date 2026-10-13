from django.conf import settings
from django.test import SimpleTestCase

from core.settings import _clean_url


class LlmSettingsTests(SimpleTestCase):
    def test_default_small_alias(self):
        self.assertEqual(settings.LLM_MODEL_SMALL, "sanadi-small")

    def test_clean_url(self):
        self.assertEqual(_clean_url(" http://x/v1/ "), "http://x/v1")
        self.assertEqual(_clean_url(None), "")

    def test_azure_deployment_setting_removed(self):
        self.assertFalse(hasattr(settings, "AZURE_OPENAI_DEPLOYMENT_SMALL"))
