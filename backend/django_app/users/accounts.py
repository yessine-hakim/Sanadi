from django.db.models import Q

from users.models import User


def email_in_use(address: str, *, exclude_user_id: int | None = None) -> bool:
    """True when another user has the address as email or pending_email (case-insensitive)."""
    if not address:
        return False
    return (
        User.objects.filter(Q(email__iexact=address) | Q(pending_email__iexact=address))
        .exclude(pk=exclude_user_id)
        .exists()
    )
