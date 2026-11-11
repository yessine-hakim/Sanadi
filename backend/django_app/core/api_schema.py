"""Which Django operations the frontend calls. Only these reach the committed OpenAPI schema."""
from django.conf import settings
from drf_spectacular.extensions import OpenApiAuthenticationExtension

# (METHOD, path template) in the form the schema reports: path params are post-coercion
# ("{id}", never the raw route's "{pk}"). Add entries when a frontend module is converted to the typed client.
ALLOWED_OPERATIONS: frozenset[tuple[str, str]] = frozenset(
    {
        ("GET", "/api/v1/users/me"),
        ("POST", "/api/auth/password-reset/"),
        ("POST", "/api/auth/password-reset/confirm/"),
        ("POST", "/api/auth/verify-email/"),
        ("POST", "/api/v1/me/password"),
        ("POST", "/api/v1/me/email"),
        ("POST", "/api/v1/me/email/resend"),
        ("GET", "/api/v1/documents"),
        ("POST", "/api/v1/documents"),
        ("GET", "/api/v1/documents/{id}"),
        ("POST", "/api/v1/nutrition/wellness-plan/generate"),
        ("GET", "/api/v1/nutrition/wellness-plan/current"),
        ("GET", "/api/v1/nutrition/wellness-plan/{id}"),
        ("POST", "/api/v1/nutrition/wellness-plan/{id}/regenerate-day"),
        ("PATCH", "/api/v1/nutrition/exercise/{id}/status"),
        ("PATCH", "/api/v1/nutrition/meal/{id}/status"),
        ("GET", "/api/v1/audit/access"),
        ("GET", "/api/v1/consent"),
        ("POST", "/api/v1/consent"),
        ("GET", "/api/v1/me/notifications"),
        ("PATCH", "/api/v1/me/notifications"),
        ("GET", "/api/v1/clinical/cases"),
        ("PATCH", "/api/v1/clinical/cases/{id}"),
        ("GET", "/api/v1/care-circle/doctor-appointments"),
        ("PATCH", "/api/v1/care-circle/doctor-appointments/{id}"),
        ("DELETE", "/api/v1/care-circle/my-patients/{patient_id}"),
        ("POST", "/api/v1/care-circle/updates"),
        ("GET", "/api/v1/glucose"),
        ("POST", "/api/v1/glucose"),
        ("DELETE", "/api/v1/glucose/{id}"),
        ("POST", "/api/v1/glucose/import"),
        ("DELETE", "/api/v1/glucose/import/{batch}"),
        ("GET", "/api/v1/lab-trends"),
    }
)


def schema_path(raw_path: str) -> str:
    """Hooks see the raw route; spectacular later renames "{pk}" to the model's pk field "{id}"."""
    return raw_path.replace("{pk}", "{id}")


def keep_allowlisted(endpoints, **kwargs):
    # Each endpoint is (path, path_regex, method, callback).
    return [e for e in endpoints if (e[2].upper(), schema_path(e[0])) in ALLOWED_OPERATIONS]


class JWTCookieAuthenticationScheme(OpenApiAuthenticationExtension):
    target_class = "core.auth_authenticator.JWTCookieAuthentication"
    name = "cookieAuth"

    def get_security_definition(self, auto_schema):
        return {"type": "apiKey", "in": "cookie", "name": settings.SIMPLE_JWT.get("AUTH_COOKIE", "access_token")}
