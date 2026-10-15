"""Documenting serializers for the OpenAPI schema; the views build their payloads by hand, and
test_api_schema_conformance proves the real output matches these."""
from rest_framework import serializers

from .models import ExerciseSession, Meal, WeeklyWellnessPlan

_ITEM_STATUS = ExerciseSession.Status.choices


class WellnessExerciseSessionSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    exercise_type = serializers.CharField(allow_blank=True)
    name = serializers.CharField()
    description = serializers.CharField(allow_blank=True)
    intensity = serializers.ChoiceField(choices=ExerciseSession.Intensity.choices)
    duration_minutes = serializers.IntegerField()
    sets = serializers.IntegerField(allow_null=True)
    reps = serializers.IntegerField(allow_null=True)
    equipment = serializers.ListField(child=serializers.CharField())
    pre_exercise_glucose_check = serializers.BooleanField()
    post_exercise_snack_tip = serializers.CharField(allow_blank=True)
    diabetes_rationale = serializers.CharField(allow_blank=True)
    status = serializers.ChoiceField(choices=_ITEM_STATUS)


class WellnessMealSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    meal_type = serializers.ChoiceField(choices=Meal.MealType.choices)
    name = serializers.CharField()
    description = serializers.CharField(allow_blank=True)
    ingredients = serializers.ListField(child=serializers.CharField())
    preparation_time_minutes = serializers.IntegerField()
    calories_kcal = serializers.FloatField()
    carbs_g = serializers.FloatField()
    protein_g = serializers.FloatField()
    fat_g = serializers.FloatField()
    sugar_g = serializers.FloatField()
    glycemic_index = serializers.ChoiceField(choices=Meal.GILevel.choices)
    glycemic_load = serializers.ChoiceField(choices=Meal.GILevel.choices)
    diabetes_rationale = serializers.CharField(allow_blank=True)
    status = serializers.ChoiceField(choices=_ITEM_STATUS)


class WellnessDaySerializer(serializers.Serializer):
    day_index = serializers.IntegerField()
    day_name = serializers.CharField()
    exercise_sessions = WellnessExerciseSessionSerializer(many=True)
    meals = WellnessMealSerializer(many=True)


class WellnessWeekSummarySerializer(serializers.Serializer):
    total_active_days = serializers.IntegerField(required=False)
    total_load_minutes = serializers.FloatField(required=False)
    avg_intensity_score = serializers.FloatField(required=False)
    fitness_philosophy = serializers.CharField(required=False, allow_blank=True)
    avg_daily_calories = serializers.FloatField(required=False)
    avg_daily_carbs_g = serializers.FloatField(required=False)
    avg_daily_protein_g = serializers.FloatField(required=False)
    avg_daily_fat_g = serializers.FloatField(required=False)
    dietary_philosophy = serializers.CharField(required=False, allow_blank=True)


class WellnessPlanSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    week_start = serializers.DateField()
    status = serializers.ChoiceField(choices=WeeklyWellnessPlan.Status.choices)
    generation_error = serializers.CharField(allow_blank=True)
    regenerating_day = serializers.IntegerField(allow_null=True)
    fitness_level = serializers.CharField(allow_blank=True)
    goal = serializers.CharField(allow_blank=True)
    cuisine = serializers.CharField(allow_blank=True)
    generated_at = serializers.DateTimeField(allow_null=True)
    week_summary = WellnessWeekSummarySerializer()
    days = WellnessDaySerializer(many=True)


class GenerateWellnessPlanRequestSerializer(serializers.Serializer):
    cuisine = serializers.CharField(required=False)
    fitness_level = serializers.CharField(required=False)
    goal = serializers.CharField(required=False)
    sessions_per_week = serializers.IntegerField(required=False)
    minutes_per_session = serializers.IntegerField(required=False)
    available_equipment = serializers.ListField(child=serializers.CharField(), required=False)
    injuries_or_limits = serializers.ListField(child=serializers.CharField(), required=False)


class RegenerateDayRequestSerializer(serializers.Serializer):
    day_index = serializers.IntegerField(min_value=0, max_value=6)


class ItemStatusRequestSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=_ITEM_STATUS)


class ItemStatusResponseSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    status = serializers.ChoiceField(choices=_ITEM_STATUS)
