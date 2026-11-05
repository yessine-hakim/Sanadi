import logging
import smtplib
from datetime import timedelta

from celery import shared_task
from celery.exceptions import SoftTimeLimitExceeded
from django.core.mail import get_connection
from django.db import transaction
from django.db.models import Q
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


def _is_connection_error(exc) -> bool:
    # SMTPException is an OSError, so per-recipient errors are excluded explicitly.
    if isinstance(exc, (smtplib.SMTPServerDisconnected, smtplib.SMTPConnectError)):
        return True
    return isinstance(exc, OSError) and not isinstance(exc, smtplib.SMTPException)


def _send_one(row, connection) -> str:
    """Returns "sent", "done" (settled without sending), "retry" or "stop" (connection problem)."""
    user = row.recipient
    if not user.email:
        row.status, row.last_error = "failed", "no_address"
    elif not user.email_notifications and not row.required:
        row.status, row.last_error = "failed", "opted_out"
    else:
        msg = build_message(row)
        msg.connection = connection
        try:
            msg.send()
        except SoftTimeLimitExceeded:
            raise
        except Exception as exc:
            row.attempts += 1
            row.last_error = type(exc).__name__[:64]
            row.next_attempt_at = timezone.now() + timedelta(minutes=5 * row.attempts)
            if row.attempts >= MAX_ATTEMPTS:
                row.status = "failed"
            row.save(update_fields=["attempts", "last_error", "status", "next_attempt_at"])
            log.info("email %s %s %s", row.pk, row.status, row.last_error)
            return "stop" if _is_connection_error(exc) else "retry"
        row.status, row.sent_at, row.last_error = "sent", timezone.now(), ""
    row.save(update_fields=["status", "last_error", "sent_at"])
    log.info("email %s %s", row.pk, row.status)
    return row.status if row.status == "sent" else "done"


@shared_task(name="notifications.send_pending")
def send_pending() -> int:
    now = timezone.now()
    ids = list(
        EmailNotification.objects.filter(status="pending", attempts__lt=MAX_ATTEMPTS)
        .filter(Q(next_attempt_at__isnull=True) | Q(next_attempt_at__lte=now))
        .order_by("created_at", "pk")
        .values_list("pk", flat=True)[:BATCH]
    )
    if not ids:
        return 0
    connection = get_connection()
    try:
        connection.open()
    except Exception as exc:
        log.info("email connection failed %s", type(exc).__name__)
        return 0
    sent = 0
    try:
        for pk in ids:
            with transaction.atomic():
                row = _claim(pk)
                result = _send_one(row, connection) if row is not None else "done"
            sent += result == "sent"
            if result == "stop":
                break
    finally:
        connection.close()
    return sent
