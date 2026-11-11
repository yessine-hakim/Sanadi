from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken, OutstandingToken


def revoke_refresh_tokens(user, *, keep_jti: str | None = None) -> int:
    """Blacklist every outstanding refresh token of the user except `keep_jti`; returns how many."""
    tokens = OutstandingToken.objects.filter(user=user)
    if keep_jti:
        tokens = tokens.exclude(jti=keep_jti)
    count = 0
    for t in tokens:
        BlacklistedToken.objects.get_or_create(token=t)
        count += 1
    return count
