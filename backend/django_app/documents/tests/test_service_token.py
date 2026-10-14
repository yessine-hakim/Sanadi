from django.test import SimpleTestCase, override_settings
import jwt

from documents.services.pipeline import _get_service_token


class ServiceTokenTests(SimpleTestCase):
    @override_settings(SECRET_KEY="django-secret-0123456789-0123456789", SIMPLE_JWT={"SIGNING_KEY": "jwt-signing-key-0123456789-0123456789"})
    def test_token_is_signed_with_the_jwt_signing_key(self) -> None:
        token = _get_service_token(7)

        self.assertEqual(jwt.decode(token, "jwt-signing-key-0123456789-0123456789", algorithms=["HS256"])["user_id"], 7)
        with self.assertRaises(jwt.PyJWTError):
            jwt.decode(token, "django-secret-0123456789-0123456789", algorithms=["HS256"])
