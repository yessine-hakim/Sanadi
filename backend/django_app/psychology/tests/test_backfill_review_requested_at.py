import importlib

from django.apps import apps
from django.test import TestCase

from coordination.tests.factories import make_patient
from psychology.models import PsychologyProfile

backfill = importlib.import_module("psychology.migrations.0008_backfill_review_requested_at").backfill


class BackfillTests(TestCase):
    def test_sets_request_time_only_on_locked_profiles(self):
        locked = PsychologyProfile.objects.create(user=make_patient(), physician_review_required=True)
        free = PsychologyProfile.objects.create(user=make_patient())
        backfill(apps, None)
        locked.refresh_from_db()
        free.refresh_from_db()
        assert locked.physician_review_requested_at == locked.updated_at
        assert free.physician_review_requested_at is None
