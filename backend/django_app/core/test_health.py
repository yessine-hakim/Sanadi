from unittest.mock import patch

from django.conf import settings
from django.db import OperationalError
from django.test import TestCase


class HealthzTests(TestCase):
    def test_healthz_ok(self) -> None:
        response = self.client.get("/healthz")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"status": "ok"})

    def test_healthz_reports_unreachable_db(self) -> None:
        with patch("core.health.connection.cursor", side_effect=OperationalError("down")):
            response = self.client.get("/healthz")
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json(), {"status": "db_unreachable"})


class DeploySettingsTests(TestCase):
    def test_database_settings_are_pooler_safe(self) -> None:
        db = settings.DATABASES["default"]
        self.assertIs(db["DISABLE_SERVER_SIDE_CURSORS"], True)
        self.assertIsNone(db["OPTIONS"]["prepare_threshold"])

    def test_whitenoise_follows_security_middleware(self) -> None:
        self.assertEqual(settings.MIDDLEWARE[0], "django.middleware.security.SecurityMiddleware")
        self.assertEqual(settings.MIDDLEWARE[1], "whitenoise.middleware.WhiteNoiseMiddleware")
