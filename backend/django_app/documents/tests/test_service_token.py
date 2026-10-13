from django.test import SimpleTestCase, override_settings
from jose import JWTError, jwt

from documents.services.pipeline import _get_service_token


class ServiceTokenTests(SimpleTestCase):
    @override_settings(SECRET_KEY="django-secret", SIMPLE_JWT={"SIGNING_KEY": "jwt-signing-key"})
    def test_token_is_signed_with_the_jwt_signing_key(self) -> None:
        token = _get_service_token(7)

        self.assertEqual(jwt.decode(token, "jwt-signing-key", algorithms=["HS256"])["user_id"], 7)
        with self.assertRaises(JWTError):
            jwt.decode(token, "django-secret", algorithms=["HS256"])
