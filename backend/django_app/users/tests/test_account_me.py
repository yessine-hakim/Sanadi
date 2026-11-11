from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase
from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken, OutstandingToken
from rest_framework_simplejwt.tokens import RefreshToken

User = get_user_model()
PW, NEW_PW = "old-pass-123", "correct-horse-battery-9"
PASSWORD, EMAIL, RESEND, ME = "/api/v1/me/password", "/api/v1/me/email", "/api/v1/me/email/resend", "/api/v1/users/me"


def post(client, url, body=None):
    return client.post(url, body or {}, content_type="application/json")


class AccountMeTests(TestCase):
    def setUp(self):
        cache.clear()
        p = patch("users.account_views.enqueue_after_commit")
        self.enqueue = p.start()
        self.addCleanup(p.stop)
        self.user = User.objects.create_user("me", "me@x.com", PW, email_verified=True)
        r = post(self.client, "/api/auth/token/", {"username": "me", "password": PW})
        self.assertEqual(r.status_code, 200)

    def test_change_password_keeps_current_session(self):
        other = RefreshToken.for_user(self.user)
        r = post(self.client, PASSWORD, {"current_password": PW, "new_password": NEW_PW})
        self.assertEqual(r.status_code, 204)
        self.assertTrue(BlacklistedToken.objects.filter(token__jti=other["jti"]).exists())
        self.assertEqual(BlacklistedToken.objects.count(), 1)  # the cookie's own token survives
        self.assertEqual(OutstandingToken.objects.filter(user=self.user).count(), 2)
        self.enqueue.assert_called_once()
        self.assertEqual(self.enqueue.call_args.args[1:], (self.user.pk, "password_changed"))
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(NEW_PW))

    def test_change_password_wrong_current_is_400(self):
        r = post(self.client, PASSWORD, {"current_password": "nope", "new_password": NEW_PW})
        self.assertEqual((r.status_code, r.json()), (400, {"code": "wrong_password"}))

    def test_change_password_weak_is_400(self):
        r = post(self.client, PASSWORD, {"current_password": PW, "new_password": "123"})
        self.assertEqual(r.status_code, 400)
        self.assertIn("new_password", r.json())

    def test_change_email_sets_pending_and_queues_verify(self):
        r = post(self.client, EMAIL, {"current_password": PW, "new_email": "new@x.com"})
        self.assertEqual(r.status_code, 202)
        self.user.refresh_from_db()
        self.assertEqual((self.user.email, self.user.pending_email), ("me@x.com", "new@x.com"))
        self.assertEqual(self.enqueue.call_args.args[1:], (self.user.pk, "verify"))

    def test_change_email_mixed_case_in_use_is_409(self):
        User.objects.create_user("o", "Taken@x.com", PW, email_verified=True)
        r = post(self.client, EMAIL, {"current_password": PW, "new_email": "taken@X.com"})
        self.assertEqual((r.status_code, r.json()), (409, {"code": "email_in_use"}))

    def test_own_pending_address_is_not_in_use(self):
        self.user.pending_email = "new@x.com"
        self.user.save()
        self.assertEqual(post(self.client, EMAIL, {"current_password": PW, "new_email": "new@x.com"}).status_code, 202)

    def test_change_email_same_address_is_400(self):
        r = post(self.client, EMAIL, {"current_password": PW, "new_email": "ME@x.com"})
        self.assertEqual(r.status_code, 400)

    def test_change_email_wrong_password_is_400_and_changes_nothing(self):
        r = post(self.client, EMAIL, {"current_password": "nope", "new_email": "new@x.com"})
        self.assertEqual((r.status_code, r.json()), (400, {"code": "wrong_password"}))
        self.user.refresh_from_db()
        self.assertEqual(self.user.pending_email, "")
        self.enqueue.assert_not_called()

    def test_password_checks_are_throttled(self):
        for _ in range(10):
            self.assertEqual(post(self.client, PASSWORD, {"current_password": "nope", "new_password": NEW_PW}).status_code, 400)
        self.assertEqual(post(self.client, PASSWORD, {"current_password": "nope", "new_password": NEW_PW}).status_code, 429)

    def test_email_password_checks_are_throttled(self):
        for _ in range(10):
            self.assertEqual(post(self.client, EMAIL, {"current_password": "nope", "new_email": "n@x.com"}).status_code, 400)
        self.assertEqual(post(self.client, EMAIL, {"current_password": "nope", "new_email": "n@x.com"}).status_code, 429)

    def test_change_email_empty_is_400(self):
        self.assertEqual(post(self.client, EMAIL, {"current_password": PW, "new_email": ""}).status_code, 400)

    def test_resend_nothing_to_verify_is_400(self):
        r = post(self.client, RESEND)
        self.assertEqual((r.status_code, r.json()), (400, {"code": "nothing_to_verify"}))

    def test_resend_with_pending_queues_verify(self):
        self.user.pending_email = "new@x.com"
        self.user.save()
        self.assertEqual(post(self.client, RESEND).status_code, 202)
        self.assertEqual(self.enqueue.call_args.args[1:], (self.user.pk, "verify"))

    def test_resend_throttled_after_3(self):
        self.user.pending_email = "new@x.com"
        self.user.save()
        codes = [post(self.client, RESEND).status_code for _ in range(4)]
        self.assertEqual(codes, [202, 202, 202, 429])

    def test_me_get_has_verification_fields(self):
        d = self.client.get(ME).json()
        self.assertEqual((d["email_verified"], d["pending_email"]), (True, ""))

    def test_patch_me_ignores_email(self):
        r = self.client.patch(ME, {"first_name": "New", "email": "evil@x.com"}, content_type="application/json")
        self.assertEqual(r.status_code, 200)
        self.user.refresh_from_db()
        self.assertEqual((self.user.first_name, self.user.email), ("New", "me@x.com"))

    def test_anonymous_is_401(self):
        self.client.cookies.clear()
        for url in (PASSWORD, EMAIL, RESEND):
            self.assertEqual(post(self.client, url).status_code, 401, url)
