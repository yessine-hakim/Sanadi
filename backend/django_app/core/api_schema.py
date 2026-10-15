"""Which Django operations the frontend calls. Only these reach the committed OpenAPI schema."""
from django.conf import settings
from drf_spectacular.extensions import OpenApiAuthenticationExtension

# (METHOD, path template). Add entries when a frontend module is converted to the typed client.
ALLOWED_OPERATIONS: frozenset[tuple[str, str]] = frozenset(
    {
        ("GET", "/api/v1/users/me"),
        ("GET", "/api/v1/documents"),
        ("POST", "/api/v1/documents"),
        ("GET", "/api/v1/documents/{id}"),
    }
)


def keep_allowlisted(endpoints, **kwargs):
    # Each endpoint is (path, path_regex, method, callback). Hooks see the raw route ("{pk}");
    # spectacular later renames it to the model's pk field ("{id}"), so the allowlist uses the final form.
    return [e for e in endpoints if (e[2].upper(), e[0].replace("{pk}", "{id}")) in ALLOWED_OPERATIONS]


class JWTCookieAuthenticationScheme(OpenApiAuthenticationExtension):
    target_class = "core.auth_authenticator.JWTCookieAuthentication"
    name = "cookieAuth"

    def get_security_definition(self, auto_schema):
        return {"type": "apiKey", "in": "cookie", "name": settings.SIMPLE_JWT.get("AUTH_COOKIE", "access_token")}
