from django.core.exceptions import ImproperlyConfigured
from django.test import SimpleTestCase

from core.settings import load_secret_key


class LoadSecretKeyTests(SimpleTestCase):
    def test_placeholder_or_missing_key_without_debug_raises(self) -> None:
        for environ in ({}, {"DJANGO_SECRET_KEY": "dev-secret"}, {"DJANGO_SECRET_KEY": "change-me-in-production"}):
            with self.subTest(environ=environ), self.assertRaises(ImproperlyConfigured):
                load_secret_key(environ, False)

    def test_debug_falls_back_to_the_dev_key(self) -> None:
        self.assertEqual(load_secret_key({}, True), "dev-secret")

    def test_real_key_is_used(self) -> None:
        self.assertEqual(load_secret_key({"DJANGO_SECRET_KEY": "k3y"}, False), "k3y")
