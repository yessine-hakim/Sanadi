from rest_framework import serializers

from .models import CrisisEscalation


class ClinicalCaseSerializer(serializers.Serializer):
    """Documents one case; the views build plain dicts."""

    id = serializers.IntegerField()
    patient_id = serializers.IntegerField()
    patient_name = serializers.CharField()
    kind = serializers.ChoiceField(choices=CrisisEscalation.Kind.choices)
    status = serializers.ChoiceField(choices=CrisisEscalation.Status.choices)
    summary = serializers.CharField()
    physician_name = serializers.CharField(allow_null=True)
    created_at = serializers.DateTimeField()


class ClinicalCaseListSerializer(serializers.Serializer):
    items = ClinicalCaseSerializer(many=True)
    total = serializers.IntegerField()


class ClinicalCaseUpdateSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=["in_review", "closed"])
    note = serializers.CharField(required=False, allow_blank=True, trim_whitespace=True, max_length=2000)

    def validate(self, attrs):
        if attrs["status"] == "closed" and not attrs.get("note"):
            raise serializers.ValidationError({"note": "A note is required to close a case."})
        return attrs
