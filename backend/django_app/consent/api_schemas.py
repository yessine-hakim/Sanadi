from rest_framework import serializers


class ConsentKindStateSerializer(serializers.Serializer):
    granted = serializers.BooleanField()
    version = serializers.CharField()
    at = serializers.DateTimeField()


class ConsentHistorySerializer(serializers.Serializer):
    kind = serializers.CharField()
    granted = serializers.BooleanField()
    version = serializers.CharField()
    at = serializers.DateTimeField()


class ConsentStateSerializer(serializers.Serializer):
    version = serializers.CharField()
    required_ok = serializers.BooleanField()
    kinds = serializers.DictField(child=ConsentKindStateSerializer(allow_null=True))
    history = ConsentHistorySerializer(many=True)


class ConsentUpdateSerializer(serializers.Serializer):
    grants = serializers.DictField(child=serializers.BooleanField())


class ConsentSummarySerializer(serializers.Serializer):
    required_ok = serializers.BooleanField()
    camera = serializers.BooleanField()
    voice = serializers.BooleanField()
    version = serializers.CharField()
