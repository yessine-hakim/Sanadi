import time
from unittest import mock

from django.test import Client, TestCase
from django.utils.html import escape
from rest_framework.test import APIClient

from coordination.tests.factories import make_patient
from notifications.content import TEXT
from notifications.tokens import make_token

URL = "/api/v1/notifications/unsubscribe"
PREFS = "/api/v1/me/notifications"


class UnsubscribeTests(TestCase):
    def setUp(self):
        self.u = make_patient()
        self.client = Client(enforce_csrf_checks=True)

    def _on(self):
        self.u.refresh_from_db()
        return self.u.email_notifications

    def test_get_shows_button_and_changes_nothing(self):
        r = self.client.get(URL, {"token": make_token(self.u.pk)})
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, TEXT["page_button"]["en"])
        self.assertIn("text/html", r["Content-Type"])
        self.assertTrue(self._on())

    def test_post_turns_email_off(self):
        r = self.client.post(URL, {"token": make_token(self.u.pk)})
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, TEXT["page_done"]["en"])
        self.assertFalse(self._on())

    def test_doctor_page_notes_required_emails(self):
        note = TEXT["page_doctor_note"]["en"]
        self.assertNotContains(self.client.post(URL, {"token": make_token(self.u.pk)}), note)
        self.u.role = "doctor"
        self.u.save()
        self.assertContains(self.client.post(URL, {"token": make_token(self.u.pk)}), note)

    def test_one_click_post_with_token_in_query(self):
        r = self.client.post(f"{URL}?token={make_token(self.u.pk)}", "List-Unsubscribe=One-Click",
                             content_type="application/x-www-form-urlencoded")
        self.assertEqual(r.status_code, 200)
        self.assertFalse(self._on())

    def test_forged_or_expired_token_is_400_and_changes_nothing(self):
        for token in ("forged", make_token(self.u.pk) + "x", ""):
            self.assertEqual(self.client.get(URL, {"token": token}).status_code, 400)
            r = self.client.post(URL, {"token": token})
            self.assertEqual(r.status_code, 400)
            for lang in ("en", "fr", "ar"):
                self.assertContains(r, escape(TEXT["page_invalid"][lang]), status_code=400)
        self.assertTrue(self._on())

    def test_expired_token_is_400_and_changes_nothing(self):
        token = make_token(self.u.pk)
        with mock.patch("django.core.signing.time.time", return_value=time.time() + 366 * 86400):
            self.assertEqual(self.client.get(URL, {"token": token}).status_code, 400)
            self.assertEqual(self.client.post(URL, {"token": token}).status_code, 400)
        self.assertTrue(self._on())

    def test_arabic_page_is_rtl(self):
        self.u.preferred_language = "ar"
        self.u.save(update_fields=["preferred_language"])
        r = self.client.get(URL, {"token": make_token(self.u.pk)})
        self.assertContains(r, 'dir="rtl"')
        self.assertContains(r, TEXT["page_button"]["ar"])


class PreferencesTests(TestCase):
    def setUp(self):
        self.u = make_patient()
        self.c = APIClient()
        self.c.force_authenticate(self.u)

    def test_preferences_get_and_patch(self):
        d = self.c.get(PREFS).data
        self.assertEqual(set(d), {"email_notifications", "preferred_language", "has_email"})
        self.assertEqual(d["has_email"], bool(self.u.email))
        r = self.c.patch(PREFS, {"email_notifications": False, "preferred_language": "fr", "has_email": not d["has_email"]}, format="json")
        self.assertEqual(r.status_code, 200)
        self.u.refresh_from_db()
        self.assertFalse(self.u.email_notifications)
        self.assertEqual(self.u.preferred_language, "fr")
        self.assertEqual(r.data["has_email"], bool(self.u.email))

    def test_preferences_invalid_language_is_400(self):
        self.assertEqual(self.c.patch(PREFS, {"preferred_language": "xx"}, format="json").status_code, 400)

    def test_preferences_anonymous_is_401(self):
        self.assertEqual(APIClient().get(PREFS).status_code, 401)
