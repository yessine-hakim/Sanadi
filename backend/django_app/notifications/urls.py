from django.urls import path

from .views import NotificationPreferencesView, UnsubscribeView

urlpatterns = [
    path("notifications/unsubscribe", UnsubscribeView.as_view(), name="notifications-unsubscribe"),
    path("me/notifications", NotificationPreferencesView.as_view(), name="notification-preferences"),
]
