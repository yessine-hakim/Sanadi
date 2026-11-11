from django.conf import settings
from django.db import models
from django.db.models import Q


class EmailNotification(models.Model):
    """Outbox row: one detail-free email, sent by a Celery task."""

    class Audience(models.TextChoices):
        PATIENT = "patient", "Patient"
        DOCTOR = "doctor", "Doctor"
        CAREGIVER = "caregiver", "Caregiver"

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        SENT = "sent", "Sent"
        FAILED = "failed", "Failed"

    recipient = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="email_notifications_sent"
    )
    audience = models.CharField(max_length=16, choices=Audience.choices)
    title_key = models.CharField(max_length=32)
    language = models.CharField(max_length=2)
    # A doctor's crisis or review email is sent whatever their email_notifications switch says.
    required = models.BooleanField(default=False)
    run = models.ForeignKey("coordination.CoordinationRun", on_delete=models.SET_NULL, null=True, blank=True)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.PENDING)
    attempts = models.PositiveIntegerField(default=0)
    last_error = models.CharField(max_length=64, blank=True)
    next_attempt_at = models.DateTimeField(null=True, blank=True)
    # Set for care circle events (appt:<id>:booked, update:<id>); blank for coordination rows.
    event_key = models.CharField(max_length=64, blank=True)
    # Dashboard path to link to; blank means the audience default in content.PATHS.
    link_path = models.CharField(max_length=64, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    sent_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        indexes = [models.Index(fields=["status", "created_at"])]
        constraints = [
            models.UniqueConstraint(fields=["run", "recipient", "title_key"], name="uniq_email_per_run_recipient_title"),
            models.UniqueConstraint(
                fields=["event_key", "recipient", "title_key"],
                condition=~Q(event_key=""),
                name="uniq_email_per_event_recipient_title",
            ),
        ]
