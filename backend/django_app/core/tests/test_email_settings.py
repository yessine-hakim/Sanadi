from unittest import mock

from django.test import SimpleTestCase

from core.settings import env_bool, env_int


class BlankEmailSettingsTests(SimpleTestCase):
    def test_blank_values_fall_back_to_defaults(self):
        with mock.patch.dict("os.environ", {"EMAIL_USE_TLS": "", "EMAIL_PORT": ""}):
            self.assertTrue(env_bool("EMAIL_USE_TLS", True))
            self.assertEqual(env_int("EMAIL_PORT", 587), 587)

    def test_explicit_values_win(self):
        with mock.patch.dict("os.environ", {"EMAIL_USE_TLS": "false", "EMAIL_PORT": "25"}):
            self.assertFalse(env_bool("EMAIL_USE_TLS", True))
            self.assertEqual(env_int("EMAIL_PORT", 587), 25)
