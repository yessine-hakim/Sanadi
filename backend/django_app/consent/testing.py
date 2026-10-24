from . import policy


def grant_all(user):
    policy.apply_grants(user, {k: True for k in policy.allowed_kinds(user.role)})
