from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase

User = get_user_model()
_PASSWORD = "correct-horse-battery-9"


class AuthCookieTests(TestCase):
    def setUp(self) -> None:
        cache.clear()
        User.objects.create_user(username="pat", password=_PASSWORD, role="patient")

    def _login(self):
        return self.client.post(
            "/api/auth/token/", {"username": "pat", "password": _PASSWORD}, content_type="application/json"
        )

    def test_login_sets_lax_httponly_cookies(self) -> None:
        response = self._login()
        self.assertEqual(response.status_code, 200)
        for name in ("access_token", "refresh_token"):
            self.assertEqual(response.cookies[name]["samesite"], "Lax")
            self.assertTrue(response.cookies[name]["httponly"])

    def test_login_body_carries_no_tokens(self) -> None:
        body = self._login().json()
        self.assertNotIn("access", body)
        self.assertNotIn("refresh", body)

    def test_refresh_from_cookie_rotates_and_hides_tokens(self) -> None:
        self._login()
        response = self.client.post("/api/auth/token/refresh/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.cookies["access_token"]["samesite"], "Lax")
        self.assertNotIn("access", response.json())
        self.assertNotIn("refresh", response.json())

    def test_session_works_from_cookie_alone(self) -> None:
        self._login()
        self.assertEqual(self.client.get("/api/v1/users/me").status_code, 200)
