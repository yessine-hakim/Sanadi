"""Nightly management command — trigger care coordination for all patients with active alerts.

Usage:
    python manage.py run_coordination_agent
    python manage.py run_coordination_agent --trigger nightly

Designed to be called by a cron job or Celery beat scheduler once per night.
"""

from __future__ import annotations

import logging

import httpx
from django.core.management.base import BaseCommand

from monitoring.tasks import run_coordinate_all

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    help = "Trigger the care coordination agent for all patients with active alerts in the last 24 hours."

    def add_arguments(self, parser):
        parser.add_argument(
            "--trigger",
            default="cron",
            help="Trigger label sent to the agent (default: cron; must match "
            "CoordinateAllRequest.trigger's Literal['cron', 'manual'] on the FastAPI side)",
        )

    def handle(self, *args, **options):
        trigger = options["trigger"]

        self.stdout.write(f"[run_coordination_agent] POST /agent/coordinate/all trigger={trigger}")
        logger.info("[run_coordination_agent] POST /agent/coordinate/all trigger=%s", trigger)

        try:
            data = run_coordinate_all(trigger)
            self.stdout.write(
                self.style.SUCCESS(
                    f"[run_coordination_agent] done — "
                    f"patients={data.get('patients_processed', '?')} "
                    f"dispatched={data.get('messages_dispatched', '?')} "
                    f"errors={data.get('errors', [])}"
                )
            )
        except httpx.HTTPStatusError as exc:
            self.stderr.write(
                self.style.ERROR(
                    f"[run_coordination_agent] HTTP {exc.response.status_code}: {exc.response.text}"
                )
            )
            raise SystemExit(1)
        except Exception as exc:
            self.stderr.write(self.style.ERROR(f"[run_coordination_agent] failed: {exc}"))
            raise SystemExit(1)
