from rest_framework import serializers

from .models import AuditEvent


class AccessEventSerializer(serializers.Serializer):
    """Documents one row of the access log; the view builds plain dicts."""

    id = serializers.IntegerField()
    occurred_at = serializers.DateTimeField()
    actor_name = serializers.CharField()
    actor_role = serializers.CharField()
    action = serializers.ChoiceField(choices=AuditEvent.Action.choices)
    resource_label = serializers.CharField()
    outcome = serializers.ChoiceField(choices=AuditEvent.Outcome.choices)


class AccessEventListSerializer(serializers.Serializer):
    items = AccessEventSerializer(many=True)
    total = serializers.IntegerField()
