import os
import sys
from pathlib import Path
from datetime import timedelta
import dj_database_url
from celery.schedules import crontab
from dotenv import load_dotenv

from core.jwt_keys import load_jwt_config

BASE_DIR = Path(__file__).resolve().parent.parent
# Real environment variables win; backend/.env only fills in what is not already set.
load_dotenv(BASE_DIR.parent / ".env")
# Django-only signing key; FastAPI never reads this file.
load_dotenv(BASE_DIR.parent / "jwt-private.env")


def _parse_frontend_origins():
    origins = []
    raw = os.getenv("FRONTEND_ORIGINS", "")
    if raw:
        origins.extend([origin.strip() for origin in raw.split(",") if origin.strip()])

    legacy_origin = os.getenv("FRONTEND_ORIGIN", "").strip()
    if legacy_origin:
        origins.append(legacy_origin)

    if not origins:
        origins = ["http://localhost:3000", "http://172.19.32.1:3000"]

    # Keep order stable while removing duplicates.
    return list(dict.fromkeys(origins))

def load_secret_key(environ, debug: bool) -> str:
    key = environ.get("DJANGO_SECRET_KEY", "").strip()
    if key in ("", "dev-secret", "change-me-in-production"):
        if not debug:
            from django.core.exceptions import ImproperlyConfigured

            raise ImproperlyConfigured("DJANGO_SECRET_KEY must be set to a real secret when DEBUG is false")
        return "dev-secret"
    return key


DEBUG = os.getenv("DJANGO_DEBUG", "true").lower() == "true"
SECRET_KEY = load_secret_key(os.environ, DEBUG)
JWT_KEY_CONFIG = load_jwt_config(os.environ, DEBUG)
ALLOWED_HOSTS = ["*"]

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "corsheaders",
    "rest_framework",
    "drf_spectacular",
    "rest_framework_simplejwt.token_blacklist",
    "users",
    "clinical",
    "documents",
    "monitoring",
    "psychology",
    "screening",
    "nutrition",
    "carecircle",
    "audit",
    "coordination",
    "consent",
    "notifications",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "corsheaders.middleware.CorsMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "audit.middleware.AuditContextMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "core.urls"
WSGI_APPLICATION = "core.wsgi.application"
ASGI_APPLICATION = "core.asgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

DATABASES = {
    "default": dj_database_url.parse(
        os.getenv("DATABASE_URL", "postgresql://sanadi:sanadi@localhost:5432/sanadi"),
        conn_max_age=600,
    )
}
# The Supabase transaction pooler cannot keep prepared statements or server-side cursors.
DATABASES["default"]["DISABLE_SERVER_SIDE_CURSORS"] = True
DATABASES["default"].setdefault("OPTIONS", {})["prepare_threshold"] = None

LANGUAGE_CODE = "en-us"
TIME_ZONE = "Africa/Tunis"
USE_I18N = True
USE_TZ = True
STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage"},
}
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
AUTH_USER_MODEL = "users.User"
PASSWORD_RESET_TIMEOUT = 3600
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

MEDIA_ROOT = BASE_DIR / "media"
MEDIA_URL = "/media/"

# Documents OCR / storage (see documents_ocr_system_plan.md)
UPLOAD_MAX_MB = int(os.getenv("UPLOAD_MAX_MB", "10"))
# Medical documents: outside MEDIA_ROOT so no URL serves them.
DOCUMENTS_ROOT = BASE_DIR / "private_media"
# AI Service Integration — URL Django uses to call FastAPI (AI gateway, wellness plan, etc.)
_ai_url = (os.getenv("AI_SERVICE_URL") or "http://127.0.0.1:8001").strip().rstrip("/")
# backend/.env often uses http://fastapi_ai:8001 for Docker; that host does not resolve
# when Django runs on your machine (e.g. runserver + uvicorn). Inside a container,
# `/.dockerenv` exists — keep the Docker hostname in that case.
if "fastapi_ai" in _ai_url and not Path("/.dockerenv").exists():
    _ai_url = "http://127.0.0.1:8001"
AI_SERVICE_URL = _ai_url


# Only a label for stored results: Django makes no model calls (FastAPI talks to the LiteLLM proxy).
LLM_MODEL_SMALL = os.getenv("LLM_MODEL_SMALL", "sanadi-small")
FASTAPI_BASE_URL = (os.getenv("FASTAPI_BASE_URL") or AI_SERVICE_URL).strip().rstrip("/")
# Shared secret sent as X-Internal-Key on Django -> FastAPI calls that carry no
# user JWT (monitoring fusion refresh, agent coordination, wellness generation).
# No default: unset means FastAPI rejects these calls (it fails closed).
INTERNAL_API_KEY = os.getenv("INTERNAL_API_KEY", "")

# Background jobs: Celery worker + beat on a Redis broker (tasks are added per app in tasks.py).
REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379/0")
CELERY_BROKER_URL = REDIS_URL
CELERY_TASK_ACKS_LATE = True  # a crashed worker's task is redelivered, so tasks must be idempotent
CELERY_WORKER_PREFETCH_MULTIPLIER = 1
CELERY_TASK_IGNORE_RESULT = True  # job state lives in the database rows, not the result backend
CELERY_TASK_TIME_LIMIT = 900
CELERY_TASK_SOFT_TIME_LIMIT = 840
# Must exceed the hard time limit, or Redis redelivers a task that is still running.
CELERY_BROKER_TRANSPORT_OPTIONS = {"visibility_timeout": 1800}
CELERY_TIMEZONE = TIME_ZONE
CELERY_BEAT_SCHEDULE = {
    "care-digest-daily": {"task": "coordination.digest_all", "schedule": crontab(hour=8, minute=0)},
    "urgent-sweep": {"task": "coordination.urgent_sweep", "schedule": crontab(minute="*/5")},
    "email-sweep": {"task": "notifications.send_pending", "schedule": crontab(minute="*/5")},
    "fail-stuck-jobs": {"task": "jobs.fail_stuck", "schedule": 300.0},
}
CELERY_TASK_ALWAYS_EAGER = CELERY_TASK_EAGER_PROPAGATES = False
if "test" in sys.argv:
    CELERY_TASK_ALWAYS_EAGER = True
REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": (
        "core.auth_authenticator.JWTCookieAuthentication",
    ),
    "DEFAULT_PERMISSION_CLASSES": ("rest_framework.permissions.IsAuthenticated",),
    # Applied only where a view sets throttle_scope = "auth" (login, register).
    "DEFAULT_THROTTLE_RATES": {"auth": "10/min", "email_resend": "3/hour", "password_check": "10/hour"},
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
}

SPECTACULAR_SETTINGS = {
    "TITLE": "Sanadi Django API",
    "VERSION": "1.0.0",
    "SERVE_INCLUDE_SCHEMA": False,
    "SCHEMA_PATH_PREFIX": "/api/v1/",  # fixed: auto-detection changed every operationId once /api/auth/ paths joined
    "COMPONENT_SPLIT_REQUEST": True,  # multipart uploads get their own request component
    "COMPONENT_SPLIT_PATCH": False,  # PATCH status bodies keep `status` required (no Patched* split)
    "PREPROCESSING_HOOKS": ["core.api_schema.keep_allowlisted"],
    # Name enums so --fail-on-warn passes; these names flow into the generated TypeScript types.
    "ENUM_NAME_OVERRIDES": {
        "WellnessPlanStatusEnum": "nutrition.models.WeeklyWellnessPlan.Status",
        "ItemStatusEnum": "nutrition.models.Meal.Status",
        "GlycemicLevelEnum": "nutrition.models.Meal.GILevel",
    },
}

SIMPLE_JWT = {
    "ALGORITHM": "EdDSA",
    "SIGNING_KEY": JWT_KEY_CONFIG.private_pem.decode(),
    "VERIFYING_KEY": JWT_KEY_CONFIG.public_pems[JWT_KEY_CONFIG.key_id].decode(),
    "ACCESS_TOKEN_LIFETIME": timedelta(minutes=30),
    "REFRESH_TOKEN_LIFETIME": timedelta(days=7),
    "ROTATE_REFRESH_TOKENS": True,
    "BLACKLIST_AFTER_ROTATION": True,
    "AUTH_COOKIE": "access_token",
    "AUTH_COOKIE_HTTP_ONLY": True,
    "AUTH_COOKIE_PATH": "/",
    "AUTH_COOKIE_SAMESITE": "Lax",
    "AUTH_COOKIE_SECURE": True,
    "REFRESH_COOKIE": "refresh_token",
    "REFRESH_COOKIE_HTTP_ONLY": True,
    "REFRESH_COOKIE_PATH": "/",
    "REFRESH_COOKIE_SAMESITE": "Lax",
    "REFRESH_COOKIE_SECURE": True,
}

CORS_ALLOWED_ORIGINS = _parse_frontend_origins()
CORS_ALLOW_CREDENTIALS = True
CORS_EXPOSE_HEADERS = ["content-type", "x-voice-clone-provider", "x-voice-id"]
CSRF_TRUSTED_ORIGINS = _parse_frontend_origins()

# Email (care-coordination notifications). Console backend until EMAIL_HOST is set.
def env_bool(name, default):
    return (os.getenv(name) or str(default)).lower() == "true"


def env_int(name, default):
    return int(os.getenv(name) or default)


EMAIL_HOST = os.getenv("EMAIL_HOST", "").strip()
EMAIL_PORT = env_int("EMAIL_PORT", 587)
EMAIL_HOST_USER = os.getenv("EMAIL_HOST_USER", "")
EMAIL_HOST_PASSWORD = os.getenv("EMAIL_HOST_PASSWORD", "")
EMAIL_USE_TLS = env_bool("EMAIL_USE_TLS", True)
EMAIL_TIMEOUT = 10
DEFAULT_FROM_EMAIL = os.getenv("DEFAULT_FROM_EMAIL", "Sanadi <no-reply@localhost>")
FRONTEND_PUBLIC_URL = os.getenv("FRONTEND_PUBLIC_URL", "http://localhost:3000").strip().rstrip("/")
EMAIL_BACKEND = (
    "django.core.mail.backends.smtp.EmailBackend"
    if EMAIL_HOST
    else "django.core.mail.backends.console.EmailBackend"
)
