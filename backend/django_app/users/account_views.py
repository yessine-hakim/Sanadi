"""Public account endpoints: password reset request/confirm and email verification."""
from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.db import IntegrityError, transaction
from rest_framework import serializers, status
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from core.ai_tasks import enqueue_after_commit
from users.account_tokens import read_reset_params, read_verify_token
from users.accounts import email_in_use
from users.sessions import revoke_refresh_tokens
from users.tasks import send_account_email

User = get_user_model()


class _PublicView(APIView):
    authentication_classes = []
    permission_classes = []
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "auth"


def _invalid_link() -> Response:
    return Response({"code": "invalid_link"}, status=status.HTTP_400_BAD_REQUEST)


class _ResetRequestSerializer(serializers.Serializer):
    email = serializers.EmailField()


class PasswordResetRequestView(_PublicView):
    def post(self, request):
        s = _ResetRequestSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        for user in User.objects.filter(email__iexact=s.validated_data["email"], email_verified=True):
            enqueue_after_commit(send_account_email, user.pk, "reset")
        return Response({"detail": "If the address is verified, a link was sent."}, status=status.HTTP_202_ACCEPTED)


class _ResetConfirmSerializer(serializers.Serializer):
    uid = serializers.CharField()
    token = serializers.CharField()
    new_password = serializers.CharField(write_only=True)


class PasswordResetConfirmView(_PublicView):
    def post(self, request):
        s = _ResetConfirmSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        user = read_reset_params(s.validated_data["uid"], s.validated_data["token"])
        if user is None:
            return _invalid_link()
        try:
            validate_password(s.validated_data["new_password"], user)
        except Exception as exc:  # django ValidationError
            raise serializers.ValidationError({"new_password": list(getattr(exc, "messages", [str(exc)]))})
        user.set_password(s.validated_data["new_password"])
        user.save(update_fields=["password"])  # changing the hash also voids this reset token
        revoke_refresh_tokens(user)
        enqueue_after_commit(send_account_email, user.pk, "password_changed")
        return Response(status=status.HTTP_204_NO_CONTENT)


class _VerifySerializer(serializers.Serializer):
    token = serializers.CharField()


class VerifyEmailView(_PublicView):
    def post(self, request):
        s = _VerifySerializer(data=request.data)
        s.is_valid(raise_exception=True)
        read = read_verify_token(s.validated_data["token"])
        if read is None or not read[1]:
            return _invalid_link()
        user, address = read
        conflict = Response({"code": "email_in_use"}, status=status.HTTP_409_CONFLICT)
        if User.objects.filter(email__iexact=address, email_verified=True).exclude(pk=user.pk).exists():
            return conflict
        try:
            with transaction.atomic():
                user.email, user.pending_email, user.email_verified = address, "", True
                user.save(update_fields=["email", "pending_email", "email_verified"])
        except IntegrityError:
            return conflict
        return Response({"email": user.email, "email_verified": True})
