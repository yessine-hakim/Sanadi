"""Enqueue the care digest now, for every active patient or one.

Usage:
    python manage.py run_care_digest
    python manage.py run_care_digest --patient 42
"""
from __future__ import annotations

from django.core.management.base import BaseCommand

from coordination.tasks import digest_all, evaluate_task


class Command(BaseCommand):
    help = "Enqueue the daily care digest for every active patient, or one with --patient."

    def add_arguments(self, parser):
        parser.add_argument("--patient", type=int, help="Patient user id; omit for all active patients.")

    def handle(self, *args, **options):
        if options["patient"] is not None:
            evaluate_task.delay(options["patient"], "digest")
        else:
            digest_all.delay()
