from rest_framework import serializers

from users.models import User


class NotificationPreferencesSerializer(serializers.ModelSerializer):
    has_email = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = ["email_notifications", "preferred_language", "has_email"]

    def get_has_email(self, user) -> bool:
        return bool(user.email)
