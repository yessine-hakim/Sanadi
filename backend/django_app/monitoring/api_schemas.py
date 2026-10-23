"""Documenting serializers for the OpenAPI schema; the views build their payloads by hand, and
test_glucose_api proves the real output matches these."""
from drf_spectacular.utils import extend_schema_serializer
from rest_framework import serializers

from .glucose import MAX_MG_DL, MIN_MG_DL
from .glucose_csv import DATE_ORDERS
from .models import GlucoseReading


class GlucoseReadingSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    mg_dl = serializers.IntegerField()
    measured_at = serializers.DateTimeField()
    context = serializers.ChoiceField(choices=GlucoseReading.Context.choices)
    source = serializers.ChoiceField(choices=GlucoseReading.Source.choices)
    note = serializers.CharField(allow_blank=True)


class GlucoseSummarySerializer(serializers.Serializer):
    count = serializers.IntegerField()
    mean_mg_dl = serializers.FloatField(allow_null=True)
    cv_pct = serializers.FloatField(allow_null=True)
    pct_in_range = serializers.FloatField(allow_null=True)
    pct_below_70 = serializers.FloatField(allow_null=True)
    pct_below_54 = serializers.FloatField(allow_null=True)
    pct_above_180 = serializers.FloatField(allow_null=True)
    pct_above_250 = serializers.FloatField(allow_null=True)
    gmi = serializers.FloatField(allow_null=True)


class GlucoseDaySerializer(serializers.Serializer):
    date = serializers.DateField()
    mean = serializers.FloatField()
    min = serializers.IntegerField()
    max = serializers.IntegerField()
    count = serializers.IntegerField()


class GlucoseListResponseSerializer(serializers.Serializer):
    items = GlucoseReadingSerializer(many=True)
    total = serializers.IntegerField()
    summary = GlucoseSummarySerializer()
    daily = GlucoseDaySerializer(many=True)


class GlucoseCreateSerializer(serializers.Serializer):
    mg_dl = serializers.IntegerField(min_value=MIN_MG_DL, max_value=MAX_MG_DL)
    # A naive value is read in the current timezone (DRF does this when USE_TZ is on).
    measured_at = serializers.DateTimeField(required=False)
    context = serializers.ChoiceField(choices=GlucoseReading.Context.choices, required=False)
    note = serializers.CharField(max_length=200, required=False, allow_blank=True)


@extend_schema_serializer(component_name="GlucoseImport")  # spectacular appends "Request" itself
class GlucoseImportRequestSerializer(serializers.Serializer):
    file = serializers.FileField()
    date_order = serializers.ChoiceField(choices=DATE_ORDERS, required=False)


class GlucoseImportResultSerializer(serializers.Serializer):
    batch = serializers.UUIDField()
    imported = serializers.IntegerField()
    skipped_duplicate = serializers.IntegerField()
    rejected = serializers.IntegerField()
    errors = serializers.ListField(child=serializers.CharField())


class LabPointSerializer(serializers.Serializer):
    observed_at = serializers.DateTimeField()
    value = serializers.FloatField()
    source_document_id = serializers.UUIDField()


class LabAnalyteSerializer(serializers.Serializer):
    analyte = serializers.CharField()
    label = serializers.CharField()
    unit = serializers.CharField()
    series = LabPointSerializer(many=True)
    latest = serializers.FloatField()
    direction = serializers.ChoiceField(choices=["up", "down", "flat"], allow_null=True)
    target_status = serializers.ChoiceField(choices=["within", "above", "below"], allow_null=True)


class LabTrendsResponseSerializer(serializers.Serializer):
    analytes = LabAnalyteSerializer(many=True)
    skipped = serializers.IntegerField()
