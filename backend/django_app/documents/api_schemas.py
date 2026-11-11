from rest_framework import serializers

from consent.api_schemas import ConsentSummarySerializer

from .serializers import MedicalDocumentListSerializer


class MeSerializer(serializers.Serializer):
    id = serializers.CharField()
    username = serializers.CharField()
    email = serializers.CharField(allow_blank=True)
    email_verified = serializers.BooleanField()
    pending_email = serializers.CharField(allow_blank=True)
    role = serializers.CharField()
    full_name = serializers.CharField()
    profile_picture = serializers.CharField(allow_null=True)
    # Patients only
    age = serializers.IntegerField(required=False, allow_null=True)
    date_of_birth = serializers.CharField(required=False, allow_null=True)
    gender = serializers.CharField(required=False, allow_null=True)
    weight_kg = serializers.FloatField(required=False, allow_null=True)
    height_cm = serializers.FloatField(required=False, allow_null=True)
    hypertension = serializers.BooleanField(required=False, allow_null=True)
    heart_disease = serializers.BooleanField(required=False, allow_null=True)
    smoking_status = serializers.CharField(required=False, allow_null=True)
    hba1c_level = serializers.FloatField(required=False, allow_null=True)
    blood_glucose_level = serializers.IntegerField(required=False, allow_null=True)
    diabetes_type = serializers.CharField(required=False, allow_null=True)
    allergies = serializers.ListField(child=serializers.CharField(), required=False, allow_null=True)
    blood_glucose_context = serializers.CharField(required=False)
    diabetes_diagnosed = serializers.BooleanField(required=False)
    glycemic_values_updated_at = serializers.CharField(required=False, allow_null=True)
    last_glucose = serializers.CharField(required=False, allow_null=True)
    carb_limit_per_meal_g = serializers.IntegerField(required=False)
    # Doctors only
    is_verified = serializers.BooleanField(required=False)
    consent = ConsentSummarySerializer()


class DocumentListResponseSerializer(serializers.Serializer):
    items = MedicalDocumentListSerializer(many=True)
    total = serializers.IntegerField()


class DocumentUploadSerializer(serializers.Serializer):
    patient_id = serializers.CharField()
    file = serializers.FileField()
