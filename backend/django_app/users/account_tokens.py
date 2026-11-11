from django.contrib.auth.tokens import default_token_generator
from django.core.signing import BadSignature, TimestampSigner
from django.utils.encoding import force_bytes, force_str
from django.utils.http import urlsafe_base64_decode, urlsafe_base64_encode

from users.models import User

VERIFY_MAX_AGE = 3 * 24 * 3600
_signer = TimestampSigner(salt="users.verify-email")


def make_verify_token(user) -> str:
    return _signer.sign(f"{user.pk}:{user.pending_email or user.email}")


def read_verify_token(token: str) -> tuple[User, str] | None:
    try:
        uid, _, address = _signer.unsign(token, max_age=VERIFY_MAX_AGE).partition(":")
        user = User.objects.get(pk=int(uid))
    except (BadSignature, ValueError, User.DoesNotExist):
        return None
    if user.pending_email:
        ok = address == user.pending_email
    else:
        ok = address == user.email and not user.email_verified
    return (user, address) if ok else None


def make_reset_link_params(user) -> dict:
    return {"uid": urlsafe_base64_encode(force_bytes(user.pk)), "token": default_token_generator.make_token(user)}


def read_reset_params(uid: str, token: str) -> User | None:
    try:
        user = User.objects.get(pk=force_str(urlsafe_base64_decode(uid)))
    except (ValueError, TypeError, OverflowError, User.DoesNotExist):
        return None
    return user if default_token_generator.check_token(user, token) else None
