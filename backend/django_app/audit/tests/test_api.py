from __future__ import annotations

from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework.test import APIRequestFactory, force_authenticate

from audit.api_schemas import AccessEventListSerializer, AccessEventSerializer
from audit.labels import resource_label
from audit.models import AuditEvent
from audit.views import AuditAccessView
from core.schema_testing import assert_conforms

User = get_user_model()


class AuditAccessApiTests(TestCase):
    def setUp(self) -> None:
        self.factory = APIRequestFactory()
        self.patient = User.objects.create_user(username="aud-pat", password="x", role="patient")
        self.other = User.objects.create_user(username="aud-other", password="x", role="patient")
        self.doctor = User.objects.create_user(
            username="aud-doc", password="x", role="doctor", first_name="Dana", last_name="Reed"
        )
        self.caregiver = User.objects.create_user(username="aud-cg", password="x", role="caregiver")

    def _event(self, patient, actor=None, **kwargs):
        defaults = dict(
            actor_id=(actor or self.doctor).pk,
            actor_role=(actor or self.doctor).role,
            patient_id=patient.pk,
            action="view",
            resource="documents-detail",
            outcome="allowed",
        )
        defaults.update(kwargs)
        return AuditEvent.objects.create(**defaults)

    def _get(self, user, query=""):
        request = self.factory.get("/api/v1/audit/access" + query)
        if user is not None:
            force_authenticate(request, user=user)
        return AuditAccessView.as_view()(request)

    def test_only_own_events_newest_first_with_item_fields(self):
        first = self._event(self.patient, resource="documents-detail")
        second = self._event(self.patient, actor=self.caregiver, action="download", resource="documents-download")
        self._event(self.other)
        response = self._get(self.patient)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["total"], 2)
        items = response.data["items"]
        self.assertEqual([i["id"] for i in items], [second.pk, first.pk])
        self.assertEqual(
            items[1],
            {
                "id": first.pk,
                "occurred_at": first.occurred_at,
                "actor_name": "Dana Reed",
                "actor_role": "doctor",
                "action": "view",
                "resource_label": "Medical document",
                "outcome": "allowed",
            },
        )
        self.assertEqual(items[0]["actor_name"], "aud-cg")  # no full name: username

    def test_deleted_actor(self):
        self._event(self.patient, actor_id=999999, actor_role="doctor")
        response = self._get(self.patient)
        self.assertEqual(response.data["items"][0]["actor_name"], "Deleted user")

    def test_other_roles_and_anonymous_cannot_read(self):
        for user in (self.doctor, self.caregiver):
            with self.subTest(role=user.role):
                response = self._get(user)
                self.assertEqual(response.status_code, 403)
                self.assertEqual(response.data, {"detail": "Only patients can read their access log."})
        self.assertEqual(self._get(None).status_code, 401)

    def test_pagination(self):
        for _ in range(25):
            self._event(self.patient)
        data = self._get(self.patient, "?page_size=20").data
        self.assertEqual((len(data["items"]), data["total"]), (20, 25))
        self.assertEqual(len(self._get(self.patient, "?page_size=20&page=2").data["items"]), 5)
        for _ in range(30):
            self._event(self.patient)
        self.assertEqual(len(self._get(self.patient, "?page_size=500").data["items"]), 50)
        for query in ("?page=abc&page_size=xyz", "?page=0&page_size=-3"):
            with self.subTest(query=query):
                data = self._get(self.patient, query).data
                self.assertEqual(len(data["items"]), 20)
                self.assertEqual(data["total"], 55)

    def test_page_beyond_the_end_is_empty(self):
        self._event(self.patient)
        data = self._get(self.patient, "?page=9").data
        self.assertEqual((data["items"], data["total"]), ([], 1))

    def test_a_huge_page_is_clamped_not_a_server_error(self):
        self._event(self.patient)
        response = self._get(self.patient, "?page=99999999999999999999")
        self.assertEqual(response.status_code, 200)
        self.assertEqual((response.data["items"], response.data["total"]), ([], 1))

    def test_events_the_caller_caused_are_not_in_their_own_list(self):
        self._event(self.other, actor=self.patient, outcome="denied")  # the caller reached for someone else
        self.assertEqual(self._get(self.patient).data, {"items": [], "total": 0})
        theirs = self._get(self.other).data
        self.assertEqual(theirs["total"], 1)
        self.assertEqual(theirs["items"][0]["outcome"], "denied")

    def test_reading_writes_no_event(self):
        self._event(self.patient)
        before = AuditEvent.objects.count()
        self._get(self.patient)
        self._get(self.doctor)
        self.assertEqual(AuditEvent.objects.count(), before)

    def test_conforms(self):
        self._event(self.patient)
        response = self._get(self.patient)
        assert_conforms(self, AccessEventListSerializer, response.data)
        assert_conforms(self, AccessEventSerializer, response.data["items"], many=True)


class ResourceLabelTests(TestCase):
    def test_mapped_and_fallback(self):
        self.assertEqual(resource_label("documents-download"), "Document download")
        self.assertEqual(resource_label("emotion_frame"), resource_label("emotion_stream"))
        self.assertEqual(resource_label("emotion_stream"), "Wellbeing emotion check")
        self.assertEqual(resource_label("some-new_thing"), "Some new thing")
