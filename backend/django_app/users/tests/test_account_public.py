from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase
from django.utils.http import urlsafe_base64_encode
from django.utils.encoding import force_bytes
from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken, OutstandingToken
from rest_framework_simplejwt.tokens import RefreshToken

from users.account_tokens import make_reset_link_params, make_verify_token

User = get_user_model()
RESET = "/api/auth/password-reset/"
CONFIRM = "/api/auth/password-reset/confirm/"
VERIFY = "/api/auth/verify-email/"
NEW_PW = "correct-horse-battery-9"


def post(client, url, body):
    return client.post(url, body, content_type="application/json")


class AccountPublicTests(TestCase):
    def setUp(self):
        cache.clear()
        p = patch("users.account_views.enqueue_after_commit")
        self.enqueue = p.start()
        self.addCleanup(p.stop)
        self.verified = User.objects.create_user("v", "verified@x.com", "old-pass-123", email_verified=True)
        self.unverified = User.objects.create_user("u", "unverified@x.com", "old-pass-123")

    def test_reset_request_same_response_for_all(self):
        rs = [post(self.client, RESET, {"email": e}) for e in ("verified@x.com", "unverified@x.com", "nobody@x.com")]
        self.assertEqual({r.status_code for r in rs}, {202})
        self.assertEqual(len({r.content for r in rs}), 1)
        self.enqueue.assert_called_once()
        self.assertEqual(self.enqueue.call_args.args[1:], (self.verified.pk, "reset"))

    def test_reset_request_case_insensitive(self):
        post(self.client, RESET, {"email": "VERIFIED@x.com"})
        self.enqueue.assert_called_once()

    def _confirm(self, pw=NEW_PW, **over):
        body = {**make_reset_link_params(self.verified), "new_password": pw, **over}
        return post(self.client, CONFIRM, body)

    def test_confirm_sets_password_revokes_and_notifies(self):
        RefreshToken.for_user(self.verified)
        RefreshToken.for_user(self.verified)
        self.assertEqual(self._confirm().status_code, 204)
        self.verified.refresh_from_db()
        self.assertTrue(self.verified.check_password(NEW_PW))
        self.assertEqual(BlacklistedToken.objects.filter(token__user=self.verified).count(), 2)
        self.assertEqual(OutstandingToken.objects.filter(user=self.verified).count(), 2)
        self.assertEqual(self.enqueue.call_args.args[1:], (self.verified.pk, "password_changed"))

    def test_confirm_twice_second_is_400(self):
        body = {**make_reset_link_params(self.verified), "new_password": NEW_PW}
        self.assertEqual(post(self.client, CONFIRM, body).status_code, 204)
        r = post(self.client, CONFIRM, {**body, "new_password": "another-pass-77"})
        self.assertEqual((r.status_code, r.json()), (400, {"code": "invalid_link"}))

    def test_confirm_bad_uid_is_400(self):
        r = self._confirm(uid=urlsafe_base64_encode(force_bytes(99999)))
        self.assertEqual(r.json(), {"code": "invalid_link"})

    def test_confirm_weak_password_is_400_with_field_errors(self):
        r = self._confirm(pw="12345678")
        self.assertEqual(r.status_code, 400)
        self.assertIn("new_password", r.json())

    def test_verify_sets_verified(self):
        r = post(self.client, VERIFY, {"token": make_verify_token(self.unverified)})
        self.assertEqual(r.status_code, 200)
        self.unverified.refresh_from_db()
        self.assertTrue(self.unverified.email_verified)

    def test_verify_moves_pending_into_email(self):
        self.verified.pending_email = "new@x.com"
        self.verified.save()
        self.assertEqual(post(self.client, VERIFY, {"token": make_verify_token(self.verified)}).status_code, 200)
        self.verified.refresh_from_db()
        self.assertEqual((self.verified.email, self.verified.pending_email), ("new@x.com", ""))

    def test_verify_conflict_is_409_and_user_unchanged(self):
        self.unverified.pending_email = "verified@x.com"
        self.unverified.save()
        r = post(self.client, VERIFY, {"token": make_verify_token(self.unverified)})
        self.assertEqual((r.status_code, r.json()), (409, {"code": "email_in_use"}))
        self.unverified.refresh_from_db()
        self.assertEqual(self.unverified.pending_email, "verified@x.com")
        self.assertFalse(self.unverified.email_verified)

    def test_verify_empty_address_is_400(self):
        blank = User.objects.create_user("b", "", "old-pass-123")
        r = post(self.client, VERIFY, {"token": make_verify_token(blank)})
        self.assertEqual(r.status_code, 400)
        blank.refresh_from_db()
        self.assertFalse(blank.email_verified)

    def test_verify_bad_token_is_400(self):
        self.assertEqual(post(self.client, VERIFY, {"token": "junk"}).json(), {"code": "invalid_link"})
