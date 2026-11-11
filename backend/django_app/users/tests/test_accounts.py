from django.conf import settings
from django.db import IntegrityError, transaction
from django.test import TestCase

from users.accounts import email_in_use
from users.models import User


def make_user(username, **fields):
    return User.objects.create_user(username, password="x-Strong-pass-1", **fields)


class EmailInUseTests(TestCase):
    def test_constraint_is_case_insensitive(self):
        make_user("a", email="A@x.com", email_verified=True)
        with self.assertRaises(IntegrityError), transaction.atomic():
            make_user("b", email="a@x.com", email_verified=True)

    def test_unverified_duplicates_allowed(self):
        make_user("a", email="a@x.com")
        make_user("b", email="a@x.com")

    def test_email_in_use_checks_email_and_pending(self):
        u = make_user("a", email="a@x.com", pending_email="new@x.com")
        self.assertTrue(email_in_use("A@X.com"))
        self.assertTrue(email_in_use("NEW@x.com"))
        self.assertFalse(email_in_use("a@x.com", exclude_user_id=u.pk))
        self.assertFalse(email_in_use(""))

    def test_settings(self):
        self.assertEqual(settings.PASSWORD_RESET_TIMEOUT, 3600)
        self.assertEqual(settings.REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"]["email_resend"], "3/hour")
