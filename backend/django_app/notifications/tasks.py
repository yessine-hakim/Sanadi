import logging

from celery import shared_task
from django.db import transaction
from django.utils import timezone

from notifications.content import build_message
from notifications.models import EmailNotification

log = logging.getLogger("notifications")
BATCH = 50
MAX_ATTEMPTS = 5


def _claim(pk):
    """Lock one pending row; None when another run holds or has finished it."""
    return (
        EmailNotification.objects.select_for_update(skip_locked=True, of=("self",))
        .filter(pk=pk, status="pending")
        .select_related("recipient")
        .first()
    )


def _send_one(row) -> bool:
    user = row.recipient
    if not user.email:
        row.status, row.last_error = "failed", "no_address"
    elif not user.email_notifications and not row.required:
        row.status, row.last_error = "failed", "opted_out"
    else:
        try:
            build_message(row).send()
        except Exception as exc:
            row.attempts += 1
            row.last_error = type(exc).__name__[:64]
            if row.attempts >= MAX_ATTEMPTS:
                row.status = "failed"
            row.save(update_fields=["attempts", "last_error", "status"])
            log.info("email %s %s %s", row.pk, row.status, row.last_error)
            return False
        row.status, row.sent_at = "sent", timezone.now()
    row.save(update_fields=["status", "last_error", "sent_at"])
    log.info("email %s %s", row.pk, row.status)
    return row.status == "sent"


@shared_task(name="notifications.send_pending")
def send_pending() -> int:
    ids = list(
        EmailNotification.objects.filter(status="pending", attempts__lt=MAX_ATTEMPTS)
        .order_by("created_at", "pk")
        .values_list("pk", flat=True)[:BATCH]
    )
    sent = 0
    for pk in ids:
        with transaction.atomic():
            row = _claim(pk)
            if row is not None:
                sent += _send_one(row)
    return sent
