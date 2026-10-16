from django.conf import settings
from django.test import SimpleTestCase
import jwt

from documents.services.pipeline import _get_service_token


class ServiceTokenTests(SimpleTestCase):
    def test_token_is_signed_with_the_current_ed25519_key(self) -> None:
        cfg = settings.JWT_KEY_CONFIG
        token = _get_service_token(7)

        self.assertEqual(jwt.get_unverified_header(token)["kid"], cfg.key_id)
        claims = jwt.decode(token, cfg.public_pems[cfg.key_id], algorithms=["EdDSA"])
        self.assertEqual(claims["role"], "service")
        self.assertEqual(claims["user_id"], 7)
        self.assertEqual(claims["exp"] - claims["iat"], 300)

    def test_token_does_not_verify_with_an_hs256_secret(self) -> None:
        with self.assertRaises(jwt.PyJWTError):
            jwt.decode(_get_service_token(7), "jwt-signing-key-0123456789-0123456789", algorithms=["HS256"])
