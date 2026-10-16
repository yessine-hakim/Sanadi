"""Ed25519 JWT key loading. Pure: settings imports this, so no simplejwt or django.conf here."""
import base64
import binascii
import json
import logging
from collections.abc import Mapping
from dataclasses import dataclass, field

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from django.core.exceptions import ImproperlyConfigured

logger = logging.getLogger(__name__)

EPHEMERAL_KID = "dev-ephemeral"


@dataclass(frozen=True)
class JwtKeyConfig:
    private_pem: bytes = field(repr=False)
    key_id: str
    public_pems: Mapping[str, bytes]  # always contains key_id


def _public_pem(private_key: Ed25519PrivateKey) -> bytes:
    return private_key.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    )


def generate_keypair() -> tuple[bytes, bytes]:
    """Return (private PKCS8 PEM, public SPKI PEM)."""
    key = Ed25519PrivateKey.generate()
    private = key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    )
    return private, _public_pem(key)


def b64(pem: bytes) -> str:
    return base64.b64encode(pem).decode("ascii")


def _unb64(value: str) -> bytes:
    return base64.b64decode(value, validate=True)


def _load_private(value: str) -> Ed25519PrivateKey:
    key = serialization.load_pem_private_key(_unb64(value), password=None)
    if not isinstance(key, Ed25519PrivateKey):
        raise ValueError("not an Ed25519 private key")
    return key


def parse_public_keys(raw: str) -> dict[str, bytes]:
    """JSON object of kid to base64 PEM. Blank gives {}; anything malformed raises ValueError."""
    if not raw or not raw.strip():
        return {}
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise ValueError("JWT_PUBLIC_KEYS must be a JSON object")
    out: dict[str, bytes] = {}
    for kid, value in data.items():
        if not isinstance(value, str):
            raise ValueError(f"public key {kid!r} must be a base64 string")
        pem = _unb64(value)
        if not isinstance(serialization.load_pem_public_key(pem), Ed25519PublicKey):
            raise ValueError(f"public key {kid!r} is not Ed25519")
        out[kid] = pem
    return out


def load_jwt_config(environ: Mapping[str, str], debug: bool) -> JwtKeyConfig:
    try:
        extra = parse_public_keys(environ.get("JWT_PUBLIC_KEYS", ""))
    except (ValueError, binascii.Error) as exc:
        raise ImproperlyConfigured(f"JWT_PUBLIC_KEYS is malformed: {exc}") from exc

    raw_private = environ.get("JWT_PRIVATE_KEY", "").strip()
    if not raw_private:
        if not debug:
            raise ImproperlyConfigured("JWT_PRIVATE_KEY is required when DEBUG is false")
        logger.warning("JWT_PRIVATE_KEY unset: using a throwaway in-memory key; tokens die on restart")
        private_key, key_id = Ed25519PrivateKey.generate(), EPHEMERAL_KID
    else:
        key_id = environ.get("JWT_KEY_ID", "").strip()
        if not key_id:
            raise ImproperlyConfigured("JWT_KEY_ID is required with JWT_PRIVATE_KEY")
        try:
            private_key = _load_private(raw_private)
        except (ValueError, TypeError, binascii.Error) as exc:
            raise ImproperlyConfigured("JWT_PRIVATE_KEY is not a base64 Ed25519 PKCS8 PEM") from exc

    private_pem = private_key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    )
    return JwtKeyConfig(private_pem, key_id, {**extra, key_id: _public_pem(private_key)})
