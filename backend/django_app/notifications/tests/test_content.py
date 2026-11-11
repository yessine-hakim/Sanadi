import email
import email.policy
from unittest import mock

from django.test import TestCase, override_settings

from coordination.policy import DIGEST_TITLE, URGENT_TITLES
from coordination.tests.factories import make_patient
from notifications.content import TEXT, TITLES, build_message
from notifications.models import EmailNotification
from notifications.tokens import make_token, read_token, unsubscribe_url


def make_row(language="en", audience="patient"):
    u = make_patient()
    u.first_name, u.last_name, u.email = "Amina", "Ben Salah", "amina@example.com"
    u.save()
    return EmailNotification.objects.create(
        recipient=u, audience=audience, title_key="glucose_low", language=language
    )


@override_settings(FRONTEND_PUBLIC_URL="http://testserver-front")
class ContentTests(TestCase):
    def test_every_title_key_has_three_languages(self):
        self.assertEqual(set(TITLES), set(URGENT_TITLES) | {"digest", "visit_booked", "visit_cancelled", "family_update"})
        for key, by_lang in TITLES.items():
            self.assertEqual(set(by_lang), {"en", "fr", "ar"}, key)
        for key, by_lang in TEXT.items():
            self.assertEqual(set(by_lang), {"en", "fr", "ar"}, key)

    def test_link_path_overrides_audience_default(self):
        row = make_row(audience="doctor")
        row.link_path = "dashboard/appointments"
        body = build_message(row).body
        self.assertIn("http://testserver-front/en/dashboard/appointments", body)
        self.assertNotIn("dashboard/clinical", body)

    def test_care_circle_titles_in_every_language(self):
        for key in ("visit_booked", "visit_cancelled", "family_update"):
            self.assertEqual(set(TITLES[key]), {"en", "fr", "ar"})
        self.assertEqual(TITLES["visit_booked"]["en"], "A visit was booked")
        self.assertEqual(TITLES["visit_cancelled"]["en"], "A visit was cancelled")
        self.assertEqual(TITLES["family_update"]["en"], "New family update")

    def test_english_titles_match_coordination(self):
        for key, title in URGENT_TITLES.items():
            self.assertEqual(TITLES[key]["en"], title)
        self.assertEqual(TITLES["digest"]["en"], DIGEST_TITLE)

    def test_subject_body_and_link(self):
        paths = {"patient": "dashboard", "doctor": "dashboard/clinical", "caregiver": "dashboard/care-circle"}
        for language in ("en", "fr", "ar"):
            for audience, path in paths.items():
                with self.subTest(language=language, audience=audience):
                    row = make_row(language, audience)
                    msg = build_message(row)
                    self.assertEqual(msg.subject, f"Sanadi: {TITLES['glucose_low'][language]}")
                    self.assertIn(f"http://testserver-front/{language}/{path}", msg.body)
                    self.assertIn(TEXT["body"][language], msg.body)
                    self.assertEqual(msg.to, [row.recipient.email])

    def test_unsubscribe_headers(self):
        row = make_row()
        msg = build_message(row)
        self.assertEqual(msg.extra_headers["List-Unsubscribe"], f"<{unsubscribe_url(row.recipient_id)}>")
        self.assertEqual(msg.extra_headers["List-Unsubscribe-Post"], "List-Unsubscribe=One-Click")
        self.assertTrue(unsubscribe_url(1).startswith("http://testserver-front/api/v1/notifications/unsubscribe?token="))

    def test_no_personal_details(self):
        msg = build_message(make_row())
        text = msg.subject + msg.body
        for secret in ("Amina", "Ben Salah", "amina"):
            self.assertNotIn(secret, text.replace("amina@example.com", ""))

    def test_arabic_message_encodes(self):
        raw = build_message(make_row("ar")).message().as_bytes()
        parsed = email.message_from_bytes(raw, policy=email.policy.default)
        self.assertEqual(parsed["Subject"], "Sanadi: " + TITLES["glucose_low"]["ar"])
        self.assertIn(TEXT["body"]["ar"], parsed.get_body().get_content())

    @override_settings(DEFAULT_FROM_EMAIL="Sanadi <no-reply@sanadi.example>")
    def test_message_id_uses_sender_domain(self):
        msg = build_message(make_row())
        self.assertTrue(msg.extra_headers["Message-ID"].endswith("@sanadi.example>"))

    def test_token_round_trip_forged_and_expired(self):
        t = make_token(7)
        self.assertEqual(read_token(t), 7)
        self.assertIsNone(read_token(t + "x"))
        with mock.patch("django.core.signing.time.time", return_value=__import__("time").time() + 366 * 86400):
            self.assertIsNone(read_token(t))
