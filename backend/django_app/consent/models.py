from django.conf import settings
from django.db import models


class ConsentRecord(models.Model):
    """Append-only: a withdrawal is a new row with granted=False, never an update."""

    class Kind(models.TextChoices):
        AI_PROCESSING = "ai_processing"
        CAMERA = "camera"
        VOICE = "voice"
        PROFESSIONAL_TERMS = "professional_terms"

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="consent_records")
    kind = models.CharField(max_length=32, choices=Kind.choices)
    version = models.CharField(max_length=32)
    granted = models.BooleanField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [models.Index(fields=["user", "kind", "created_at"])]
