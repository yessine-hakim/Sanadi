import logging
import smtplib

from celery import shared_task

from notifications.tasks import _is_connection_error
from users.account_content import build_account_email
from users.models import User

log = logging.getLogger("users")


@shared_task(name="users.send_account_email", bind=True, acks_late=True, max_retries=3, default_retry_delay=60)
def send_account_email(self, user_id: int, kind: str) -> None:
    user = User.objects.filter(pk=user_id).first()
    if user is None:
        return
    if kind == "verify":
        to = user.pending_email or user.email
    else:
        to = user.email if user.email_verified else ""
    if not to:
        return
    try:
        build_account_email(user, kind, to).send()
    except Exception as exc:
        if not (isinstance(exc, smtplib.SMTPException) or _is_connection_error(exc)):
            raise
        log.info("account email %s failed %s", kind, type(exc).__name__)
        raise self.retry(exc=exc)
