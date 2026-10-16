import base64
import json
import logging
from typing import Optional

import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from fastapi import Depends, HTTPException, status, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from core.config import settings

logger = logging.getLogger(__name__)

bearer_scheme = HTTPBearer(auto_error=False)

ALGORITHMS = ["EdDSA"]  # a constant, never a setting: the token header cannot pick the algorithm


def configured_public_keys() -> dict[str, bytes]:
    """kid -> public PEM from JWT_PUBLIC_KEYS. Empty or malformed gives {} and an error log; never raises."""
    raw = settings.jwt_public_keys
    if not raw or not raw.strip():
        return {}
    try:
        data = json.loads(raw)
        if not isinstance(data, dict):
            raise ValueError("not a JSON object")
        keys: dict[str, bytes] = {}
        for kid, value in data.items():
            pem = base64.b64decode(value, validate=True)
            if not isinstance(serialization.load_pem_public_key(pem), Ed25519PublicKey):
                raise ValueError("not an Ed25519 key")
            keys[kid] = pem
        return keys
    except Exception as exc:  # any parse failure means no trusted keys; log the type only
        logger.error("JWT_PUBLIC_KEYS is malformed (%s); every token will be rejected", type(exc).__name__)
        return {}


def log_key_status() -> None:
    if not configured_public_keys():
        logger.warning("No usable JWT_PUBLIC_KEYS: every authenticated request will be rejected with 401")


def decode_access_token(token: str) -> dict:
    invalid = HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired token")
    try:
        kid = jwt.get_unverified_header(token).get("kid")
        key = configured_public_keys().get(kid) if isinstance(kid, str) else None
        if key is None:
            raise invalid
        return jwt.decode(token, key, algorithms=ALGORITHMS)
    except jwt.PyJWTError as exc:
        raise invalid from exc


def get_current_claims(
    request: Request,
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme),
) -> dict:
    token = None
    if credentials:
        token = credentials.credentials
    if not token:
        token = request.cookies.get("access_token")

    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing token",
        )
    return decode_access_token(token)
