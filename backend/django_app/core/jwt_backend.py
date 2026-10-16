"""simplejwt wiring for Ed25519 tokens carrying a `kid`. Imported from UsersConfig.ready()."""
from typing import Any

import jwt
from django.conf import settings
from rest_framework_simplejwt.backends import TokenBackend
from rest_framework_simplejwt.tokens import Token

ALGORITHM = "EdDSA"


def sign(payload: dict[str, Any]) -> str:
    cfg = settings.JWT_KEY_CONFIG  # read per call so override_settings works
    return jwt.encode(payload, cfg.private_pem, algorithm=ALGORITHM, headers={"kid": cfg.key_id})


class KidTokenBackend(TokenBackend):
    # SIMPLE_JWT AUDIENCE/ISSUER/LEEWAY are not honoured here; the overridden hooks never read them.
    def encode(self, payload: dict[str, Any]) -> str:
        return sign(payload)

    def get_verifying_key(self, token: Any) -> Any:
        kid = jwt.get_unverified_header(token).get("kid")
        pem = settings.JWT_KEY_CONFIG.public_pems.get(kid) if isinstance(kid, str) else None
        if pem is None:
            raise jwt.InvalidTokenError("unknown or missing kid")
        return pem


def install() -> None:
    # simplejwt 5.5 has no TOKEN_BACKEND_CLASS setting, so swap the backend on Token itself.
    Token._token_backend = KidTokenBackend(ALGORITHM)
