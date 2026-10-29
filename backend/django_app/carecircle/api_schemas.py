from rest_framework import serializers

from .models import Appointment


class AppointmentSerializer(serializers.Serializer):
    """Documents one appointment; the views build plain dicts."""

    id = serializers.IntegerField()
    patient_id = serializers.IntegerField()
    patient_name = serializers.CharField()
    doctor_name = serializers.CharField()
    caregiver_name = serializers.CharField()
    title = serializers.CharField()
    starts_at = serializers.DateTimeField()
    ends_at = serializers.DateTimeField()
    status = serializers.ChoiceField(choices=Appointment.Status.choices)
    reminder_sent = serializers.BooleanField()
    cancelled_at = serializers.DateTimeField(allow_null=True)
    cancelled_by_name = serializers.CharField(allow_null=True)


class AppointmentListSerializer(serializers.Serializer):
    items = AppointmentSerializer(many=True)
    total = serializers.IntegerField()


class DoctorAppointmentUpdateSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=["completed", "no_show", "cancelled"])
