from django.conf import settings
from django.db import models


class CoordinationRun(models.Model):
    """One coordination pass for a patient: what triggered it and what it sent."""

    class Reason(models.TextChoices):
        EVENT = "event", "Event"
        DIGEST = "digest", "Digest"

    class Status(models.TextChoices):
        RUNNING = "running", "Running"
        SENT = "sent", "Sent"
        NOTHING_TO_SEND = "nothing_to_send", "Nothing to send"
        SUPERSEDED = "superseded", "Superseded"
        FAILED = "failed", "Failed"

    class ComposedBy(models.TextChoices):
        LLM = "llm", "LLM"
        TEMPLATE = "template", "Template"

    patient = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="coordination_runs")
    reason = models.CharField(max_length=16, choices=Reason.choices)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.RUNNING)
    composed_by = models.CharField(max_length=16, choices=ComposedBy.choices, blank=True)
    messages_sent = models.PositiveIntegerField(default=0)
    error = models.CharField(max_length=255, blank=True)
    started_at = models.DateTimeField(auto_now_add=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    def __str__(self) -> str:
        return f"CoordinationRun {self.pk} patient={self.patient_id} [{self.status}]"


class CoordinationSignal(models.Model):
    """Something a detector found about a patient; `key` makes detection idempotent."""

    class Kind(models.TextChoices):
        CRISIS = "crisis", "Crisis"
        RISK_CRITICAL = "risk_critical", "Risk critical"
        RISK_UP = "risk_up", "Risk up"
        LAB_OUT_OF_RANGE = "lab_out_of_range", "Lab out of range"
        ADHERENCE_DROP = "adherence_drop", "Adherence drop"
        HIGH_DISTRESS = "high_distress", "High distress"
        THERAPY_SUMMARY = "therapy_summary", "Therapy summary"
        REVIEW_REQUESTED = "review_requested", "Review requested"
        GLUCOSE_LOW = "glucose_low", "Glucose low"
        GLUCOSE_HIGH = "glucose_high", "Glucose high"

    class Level(models.TextChoices):
        URGENT = "urgent", "Urgent"
        NOTABLE = "notable", "Notable"

    patient = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="coordination_signals")
    kind = models.CharField(max_length=24, choices=Kind.choices)
    level = models.CharField(max_length=8, choices=Level.choices)
    facts = models.JSONField(default=dict)
    key = models.CharField(max_length=64)
    detected_at = models.DateTimeField(auto_now_add=True)
    sent_at = models.DateTimeField(null=True, blank=True)
    run = models.ForeignKey(CoordinationRun, null=True, blank=True, on_delete=models.SET_NULL, related_name="signals")

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["patient", "kind", "key"], name="uniq_coordination_signal"),
        ]

    def __str__(self) -> str:
        return f"CoordinationSignal {self.kind}/{self.level} patient={self.patient_id}"
