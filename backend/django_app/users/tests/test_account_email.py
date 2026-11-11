import smtplib
import time
from unittest import mock

from django.conf import settings
from django.core import mail
from django.core.mail import EmailMessage
from django.test import TestCase, override_settings

from users.account_tokens import make_reset_link_params, make_verify_token, read_reset_params, read_verify_token
from users.models import User
from users.tasks import send_account_email


def make_user(username, **fields):
    return User.objects.create_user(username, password="x-Strong-pass-1", **fields)


@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
class AccountEmailTests(TestCase):
    def test_verify_token_round_trip(self):
        u = make_user("a", email="a@x.com")
        self.assertEqual(read_verify_token(make_verify_token(u)), (u, "a@x.com"))

    def test_verify_token_dead_once_verified(self):
        u = make_user("a", email="a@x.com")
        t = make_verify_token(u)
        u.email_verified = True
        u.save()
        self.assertIsNone(read_verify_token(t))

    def test_verify_token_expires_after_3_days(self):
        u = make_user("a", email="a@x.com")
        t = make_verify_token(u)
        with mock.patch("time.time", return_value=time.time() + 3 * 24 * 3600 + 1):
            self.assertIsNone(read_verify_token(t))

    def test_verify_token_dead_after_pending_change(self):
        u = make_user("a", email="a@x.com")
        u.pending_email = "one@x.com"
        u.save()
        t = make_verify_token(u)
        u.pending_email = "two@x.com"
        u.save()
        self.assertIsNone(read_verify_token(t))

    def test_reset_token_round_trip_and_dies_after_password_change(self):
        u = make_user("a", email="a@x.com")
        p = make_reset_link_params(u)
        self.assertEqual(read_reset_params(p["uid"], p["token"]), u)
        u.set_password("Another-pass-9")
        u.save()
        self.assertIsNone(read_reset_params(p["uid"], p["token"]))
        self.assertIsNone(read_reset_params("!!", "x"))

    def test_reset_sends_only_to_verified(self):
        unverified = make_user("a", email="a@x.com")
        verified = make_user("b", email="b@x.com", email_verified=True)
        send_account_email(unverified.pk, "reset")
        self.assertEqual(len(mail.outbox), 0)
        send_account_email(verified.pk, "reset")
        self.assertEqual(mail.outbox[0].to, ["b@x.com"])

    def test_verify_goes_to_pending_email(self):
        u = make_user("a", email="a@x.com", email_verified=True, pending_email="new@x.com")
        send_account_email(u.pk, "verify")
        self.assertEqual(mail.outbox[0].to, ["new@x.com"])

    def test_body_has_link_and_language(self):
        u = make_user("a", email="a@x.com", preferred_language="fr")
        send_account_email(u.pk, "verify")
        self.assertIn(f"{settings.FRONTEND_PUBLIC_URL}/fr/verify-email?token=", mail.outbox[0].body)

    def test_password_changed_links_to_forgot(self):
        u = make_user("a", email="a@x.com", email_verified=True)
        send_account_email(u.pk, "password_changed")
        self.assertIn("/en/forgot-password", mail.outbox[0].body)

    def _fail(self, exc, retries=0):
        u = make_user("a", email="secret@x.com")
        send_account_email.push_request(retries=retries)
        self.addCleanup(send_account_email.pop_request)
        return u, mock.patch.object(EmailMessage, "send", side_effect=exc)

    def test_transient_error_retries_without_exc(self):
        u, send = self._fail(smtplib.SMTPServerDisconnected("secret@x.com"))
        with send, mock.patch.object(send_account_email, "retry", side_effect=RuntimeError("retried")) as retry,                 self.assertRaises(RuntimeError):
            send_account_email(u.pk, "verify")
        retry.assert_called_once_with()

    def test_exhausted_retries_return_quietly(self):
        u, send = self._fail(smtplib.SMTPServerDisconnected("secret@x.com"), retries=3)
        with send, mock.patch.object(send_account_email, "retry") as retry, self.assertLogs("users") as logs:
            send_account_email(u.pk, "verify")
        retry.assert_not_called()
        self.assertNotIn("secret@x.com", "\n".join(logs.output))

    def test_refused_recipient_does_not_retry(self):
        u, send = self._fail(smtplib.SMTPRecipientsRefused({"secret@x.com": (550, b"no")}))
        with send, mock.patch.object(send_account_email, "retry") as retry, self.assertLogs("users") as logs:
            send_account_email(u.pk, "verify")
        retry.assert_not_called()
        self.assertNotIn("secret@x.com", "\n".join(logs.output))
