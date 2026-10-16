from __future__ import annotations

from django.contrib import admin
from django.contrib.auth import get_user_model
from django.test import RequestFactory, TestCase
from django.utils import timezone

from audit.models import AuditEvent

User = get_user_model()


def _event(**kw) -> AuditEvent:
    values = dict(actor_id=1, actor_role="doctor", patient_id=2, action="view", resource="documents-detail", outcome="allowed")
    values.update(kw)
    return AuditEvent.objects.create(**values)


class AuditEventTests(TestCase):
    def test_occurred_at_defaults_in_the_database(self):
        event = _event()
        event.refresh_from_db()
        self.assertLess(abs((timezone.now() - event.occurred_at).total_seconds()), 60)

    def test_columns_match_the_contract(self):
        names = {f.name for f in AuditEvent._meta.get_fields()}
        self.assertEqual(
            names,
            {"id", "occurred_at", "actor_id", "actor_role", "patient_id", "action", "resource", "outcome", "request_id"},
        )

    def test_an_existing_row_cannot_be_saved_again(self):
        event = _event()
        event.outcome = "denied"
        with self.assertRaises(RuntimeError):
            event.save()

    def test_a_row_cannot_be_deleted_through_the_instance(self):
        event = _event()
        with self.assertRaises(RuntimeError):
            event.delete()
        self.assertEqual(AuditEvent.objects.count(), 1)

    def test_default_ordering_is_newest_first(self):
        first, second = _event(resource="a"), _event(resource="b")
        self.assertEqual(list(AuditEvent.objects.values_list("id", flat=True)), [second.id, first.id])


class AuditAdminTests(TestCase):
    def setUp(self):
        self.admin_user = User.objects.create_superuser(username="audit-admin", password="x", email="a@example.com")
        self.model_admin = admin.site._registry[AuditEvent]
        self.request = RequestFactory().get("/admin/")
        self.request.user = self.admin_user

    def test_the_admin_is_read_only(self):
        self.assertFalse(self.model_admin.has_add_permission(self.request))
        self.assertFalse(self.model_admin.has_change_permission(self.request))
        self.assertFalse(self.model_admin.has_delete_permission(self.request))
        self.assertTrue(self.model_admin.has_view_permission(self.request))

    def test_filters_and_search_are_configured(self):
        self.assertIn("outcome", self.model_admin.list_filter)
        self.assertIn("action", self.model_admin.list_filter)
        self.assertIn("actor_role", self.model_admin.list_filter)
        self.assertTrue(self.model_admin.search_fields)
