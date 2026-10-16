import base64
import hashlib
import hmac
import json
from datetime import datetime, timedelta, timezone

import jwt
from cryptography.hazmat.primitives import serialization
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.exceptions import ImproperlyConfigured
from django.test import SimpleTestCase, TestCase, override_settings
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.tokens import AccessToken

from core.jwt_keys import JwtKeyConfig, b64, generate_keypair, load_jwt_config
from documents.services.pipeline import _get_service_token

User = get_user_model()


def _config(kid: str = "k-new", extra: dict | None = None) -> tuple[JwtKeyConfig, bytes]:
    priv, pub = generate_keypair()
    environ = {"JWT_PRIVATE_KEY": b64(priv), "JWT_KEY_ID": kid}
    if extra:
        environ["JWT_PUBLIC_KEYS"] = json.dumps({k: b64(v) for k, v in extra.items()})
    return load_jwt_config(environ, False), pub


def _payload(**extra) -> dict:
    now = datetime.now(timezone.utc)
    return {"token_type": "access", "jti": "x", "user_id": 1, "iat": now, "exp": now + timedelta(minutes=5), **extra}


def _forge(payload: dict, private_pem: bytes, header: dict) -> str:
    """Hand-built EdDSA token; PyJWT refuses to encode a non-string kid."""
    seg = lambda raw: base64.urlsafe_b64encode(raw).rstrip(b"=")  # noqa: E731
    signing_input = seg(json.dumps(header).encode()) + b"." + seg(json.dumps(payload, default=lambda d: int(d.timestamp())).encode())
    key = serialization.load_pem_private_key(private_pem, password=None)
    return (signing_input + b"." + seg(key.sign(signing_input))).decode()


def _forge_hs256(payload: dict, secret: bytes, kid: str) -> str:
    """PyJWT refuses a PEM as an HMAC secret, which is exactly the attack being simulated."""
    seg = lambda raw: base64.urlsafe_b64encode(raw).rstrip(b"=")  # noqa: E731
    header = {"alg": "HS256", "typ": "JWT", "kid": kid}
    signing_input = seg(json.dumps(header).encode()) + b"." + seg(json.dumps(payload, default=lambda d: int(d.timestamp())).encode())
    return (signing_input + b"." + seg(hmac.new(secret, signing_input, hashlib.sha256).digest())).decode()


class LoadConfigTests(SimpleTestCase):
    def test_unset_private_key_in_debug_generates_ephemeral_key(self) -> None:
        cfg = load_jwt_config({}, True)
        self.assertEqual(cfg.key_id, "dev-ephemeral")
        self.assertIn(b"PRIVATE KEY", cfg.private_pem)
        self.assertIn(cfg.key_id, cfg.public_pems)

    def test_unset_private_key_without_debug_raises(self) -> None:
        with self.assertRaises(ImproperlyConfigured):
            load_jwt_config({}, False)

    def test_malformed_inputs_raise_even_in_debug(self) -> None:
        priv, pub = generate_keypair()
        good = {"JWT_PRIVATE_KEY": b64(priv), "JWT_KEY_ID": "k"}
        hello = base64.b64encode(b"hello").decode()
        cases = [
            {**good, "JWT_PRIVATE_KEY": "not base64!!"},
            {**good, "JWT_PRIVATE_KEY": hello},
            {**good, "JWT_PRIVATE_KEY": b64(pub)},
            {**good, "JWT_PUBLIC_KEYS": "{bad"},
            {**good, "JWT_PUBLIC_KEYS": "[]"},
            {**good, "JWT_PUBLIC_KEYS": '{"k": "!!"}'},
            {**good, "JWT_PUBLIC_KEYS": '{"k": "%s"}' % hello},
            {"JWT_PRIVATE_KEY": b64(priv)},
        ]
        for environ in cases:
            with self.subTest(environ=sorted(environ)), self.assertRaises(ImproperlyConfigured):
                load_jwt_config(environ, True)

    def test_current_public_key_is_derived_and_extra_keys_kept(self) -> None:
        _, old_pub = generate_keypair()
        cfg, pub = _config("k-new", {"k-old": old_pub})
        self.assertEqual(set(cfg.public_pems), {"k-old", "k-new"})
        self.assertEqual(cfg.public_pems["k-new"], pub)


class TokenTests(SimpleTestCase):
    def test_access_token_header_and_verification(self) -> None:
        cfg, pub = _config()
        with override_settings(JWT_KEY_CONFIG=cfg):
            token = AccessToken()
            token["user_id"] = 5
            raw = str(token)
            header = jwt.get_unverified_header(raw)
            self.assertEqual(header["alg"], "EdDSA")
            self.assertEqual(header["kid"], cfg.key_id)
            self.assertEqual(jwt.decode(raw, pub, algorithms=["EdDSA"])["user_id"], 5)
            self.assertEqual(AccessToken(raw)["user_id"], 5)

    def test_token_under_retired_kid_still_decodes_and_unknown_kid_is_rejected(self) -> None:
        old_priv, old_pub = generate_keypair()
        cfg, _ = _config("k-new", {"k-old": old_pub})
        with override_settings(JWT_KEY_CONFIG=cfg):
            ok = jwt.encode(_payload(), old_priv, algorithm="EdDSA", headers={"kid": "k-old"})
            self.assertEqual(AccessToken(ok)["user_id"], 1)
            for kid in ({"kid": "nope"}, {}, {"kid": 7}, {"kid": ["k-old"]}):
                with self.subTest(header=kid), self.assertRaises(TokenError):
                    AccessToken(_forge(_payload(), old_priv, {"alg": "EdDSA", "typ": "JWT", **kid}))

    def test_hs256_tokens_are_rejected(self) -> None:
        cfg, pub = _config()
        with override_settings(JWT_KEY_CONFIG=cfg):
            for secret in (pub, b"an-arbitrary-secret-0123456789-0123456789"):
                raw = _forge_hs256(_payload(), secret, cfg.key_id)
                with self.subTest(secret=secret[:10]), self.assertRaises(TokenError):
                    AccessToken(raw)


class HardeningTests(SimpleTestCase):
    def test_repr_hides_the_private_key(self) -> None:
        cfg, _ = _config()
        text = repr(cfg)
        self.assertNotIn(cfg.private_pem.decode(), text)
        self.assertNotIn(b64(cfg.private_pem), text)
        self.assertNotIn("PRIVATE KEY", text)

    def test_backend_algorithm_is_eddsa(self) -> None:
        self.assertEqual(AccessToken._token_backend.algorithm, "EdDSA")

    def test_service_token_is_not_a_django_access_token(self) -> None:
        with self.assertRaises(TokenError):
            AccessToken(_get_service_token(7))


class RefreshEndpointTests(TestCase):
    def setUp(self) -> None:
        cache.clear()

    def test_hs256_refresh_cookie_is_rejected_with_401(self) -> None:
        raw = _forge_hs256(_payload(token_type="refresh"), b"an-arbitrary-secret-0123456789-0123456789", "dev-ephemeral")
        self.client.cookies["refresh_token"] = raw
        response = self.client.post("/api/auth/token/refresh/")
        self.assertEqual(response.status_code, 401)
