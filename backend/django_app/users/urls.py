from django.urls import path

from .account_views import EmailChangeView, EmailResendView, PasswordChangeView

urlpatterns = [
    path("me/password", PasswordChangeView.as_view(), name="me-password"),
    path("me/email", EmailChangeView.as_view(), name="me-email"),
    path("me/email/resend", EmailResendView.as_view(), name="me-email-resend"),
]
