"""Public account endpoints: password reset request/confirm and email verification."""
from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.db import IntegrityError, transaction
from django.conf import settings
from django.core.exceptions import ValidationError as DjangoValidationError
from drf_spectacular.utils import OpenApiResponse, extend_schema, inline_serializer
from rest_framework import serializers, status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.tokens import RefreshToken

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


_CODE = inline_serializer("AccountError", {"code": serializers.CharField()})
_VERIFIED = inline_serializer("EmailVerified", {"email": serializers.CharField(), "email_verified": serializers.BooleanField()})


def _invalid_link() -> Response:
    return Response({"code": "invalid_link"}, status=status.HTTP_400_BAD_REQUEST)


class PasswordResetSerializer(serializers.Serializer):
    email = serializers.EmailField()


class PasswordResetRequestView(_PublicView):
    @extend_schema(request=PasswordResetSerializer, responses={202: OpenApiResponse(description="Same body for every address.")})
    def post(self, request):
        s = PasswordResetSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        for user in User.objects.filter(email__iexact=s.validated_data["email"], email_verified=True):
            enqueue_after_commit(send_account_email, user.pk, "reset")
        return Response({"detail": "If the address is verified, a link was sent."}, status=status.HTTP_202_ACCEPTED)


class PasswordResetConfirmSerializer(serializers.Serializer):
    uid = serializers.CharField()
    token = serializers.CharField()
    new_password = serializers.CharField(write_only=True)


class PasswordResetConfirmView(_PublicView):
    @extend_schema(request=PasswordResetConfirmSerializer, responses={204: None, 400: _CODE})
    def post(self, request):
        s = PasswordResetConfirmSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        user = read_reset_params(s.validated_data["uid"], s.validated_data["token"])
        if user is None:
            return _invalid_link()
        try:
            validate_password(s.validated_data["new_password"], user)
        except DjangoValidationError as exc:
            raise serializers.ValidationError({"new_password": list(exc.messages)})
        with transaction.atomic():
            user.set_password(s.validated_data["new_password"])
            user.save(update_fields=["password"])  # changing the hash also voids this reset token
            revoke_refresh_tokens(user)
            enqueue_after_commit(send_account_email, user.pk, "password_changed")
        return Response(status=status.HTTP_204_NO_CONTENT)


class VerifyEmailSerializer(serializers.Serializer):
    token = serializers.CharField()


class VerifyEmailView(_PublicView):
    @extend_schema(request=VerifyEmailSerializer, responses={200: _VERIFIED, 400: _CODE, 409: _CODE})
    def post(self, request):
        s = VerifyEmailSerializer(data=request.data)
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


class _Authed(APIView):
    permission_classes = [IsAuthenticated]


class _PasswordChecked(_Authed):
    # Views that verify the current password: throttled against guessing with a stolen session.
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "password_check"


class PasswordChangeSerializer(serializers.Serializer):
    current_password = serializers.CharField(write_only=True)
    new_password = serializers.CharField(write_only=True)


class PasswordChangeView(_PasswordChecked):
    @extend_schema(request=PasswordChangeSerializer, responses={204: None, 400: _CODE})
    def post(self, request):
        s = PasswordChangeSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        user = request.user
        if not user.check_password(s.validated_data["current_password"]):
            return Response({"code": "wrong_password"}, status=status.HTTP_400_BAD_REQUEST)
        try:
            validate_password(s.validated_data["new_password"], user)
        except DjangoValidationError as exc:
            raise serializers.ValidationError({"new_password": list(exc.messages)})
        try:
            keep = RefreshToken(request.COOKIES[settings.SIMPLE_JWT.get("REFRESH_COOKIE", "refresh_token")])["jti"]
        except (KeyError, TokenError):
            keep = None
        with transaction.atomic():
            user.set_password(s.validated_data["new_password"])
            user.save(update_fields=["password"])
            revoke_refresh_tokens(user, keep_jti=keep)
            enqueue_after_commit(send_account_email, user.pk, "password_changed")
        return Response(status=status.HTTP_204_NO_CONTENT)


class EmailChangeSerializer(serializers.Serializer):
    current_password = serializers.CharField(write_only=True)
    new_email = serializers.EmailField()


class EmailChangeView(_PasswordChecked):
    @extend_schema(request=EmailChangeSerializer, responses={202: None, 400: _CODE, 409: _CODE})
    def post(self, request):
        s = EmailChangeSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        user, new = request.user, s.validated_data["new_email"]
        if not user.check_password(s.validated_data["current_password"]):
            return Response({"code": "wrong_password"}, status=status.HTTP_400_BAD_REQUEST)
        if new.lower() == user.email.lower() and user.email_verified:
            return Response({"code": "same_email"}, status=status.HTTP_400_BAD_REQUEST)
        if email_in_use(new, exclude_user_id=user.pk):
            return Response({"code": "email_in_use"}, status=status.HTTP_409_CONFLICT)
        user.pending_email = new
        user.save(update_fields=["pending_email"])
        enqueue_after_commit(send_account_email, user.pk, "verify")
        return Response(status=status.HTTP_202_ACCEPTED)


class EmailResendView(_Authed):
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "email_resend"

    @extend_schema(request=None, responses={202: None, 400: _CODE})
    def post(self, request):
        user = request.user
        if not user.pending_email and user.email_verified:
            return Response({"code": "nothing_to_verify"}, status=status.HTTP_400_BAD_REQUEST)
        enqueue_after_commit(send_account_email, user.pk, "verify")
        return Response(status=status.HTTP_202_ACCEPTED)
