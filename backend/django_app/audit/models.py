from django.db import models
from django.db.models.functions import Now


class AuditEvent(models.Model):
    class Action(models.TextChoices):
        VIEW = "view"
        CHANGE = "change"
        DELETE = "delete"
        DOWNLOAD = "download"

    class Outcome(models.TextChoices):
        ALLOWED = "allowed"
        DENIED = "denied"

    occurred_at = models.DateTimeField(db_default=Now())
    # Plain integers, not foreign keys: the log must outlive the users it describes.
    actor_id = models.IntegerField()
    actor_role = models.CharField(max_length=16)
    patient_id = models.IntegerField(null=True, blank=True)
    action = models.CharField(max_length=16, choices=Action.choices)
    resource = models.CharField(max_length=64)
    outcome = models.CharField(max_length=8, choices=Outcome.choices)
    request_id = models.CharField(max_length=64, null=True, blank=True)  # filled once request ids exist (phase 2)

    class Meta:
        ordering = ["-occurred_at", "-id"]
        indexes = [
            models.Index(fields=["patient_id", "occurred_at"], name="audit_patient_time_idx"),
            models.Index(fields=["actor_id", "occurred_at"], name="audit_actor_time_idx"),
        ]

    # App-level append-only: a queryset update()/delete() is not blocked.
    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise RuntimeError("AuditEvent is append-only")
        kwargs["force_insert"] = True  # a manually set pk must never overwrite an existing row
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise RuntimeError("AuditEvent is append-only")
