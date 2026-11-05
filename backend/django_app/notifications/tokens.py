from urllib.parse import urlencode

from django.conf import settings
from django.core.signing import BadSignature, TimestampSigner

MAX_AGE = 365 * 24 * 3600


def _signer():
    return TimestampSigner(salt="notifications.unsubscribe")


def make_token(user_id: int) -> str:
    return _signer().sign(str(user_id))


def read_token(token: str) -> int | None:
    try:
        return int(_signer().unsign(token, max_age=MAX_AGE))
    except (BadSignature, ValueError):
        return None


def unsubscribe_url(user_id: int) -> str:
    query = urlencode({"token": make_token(user_id)})
    return f"{settings.FRONTEND_PUBLIC_URL}/api/v1/notifications/unsubscribe?{query}"
