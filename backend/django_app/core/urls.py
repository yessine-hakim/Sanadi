from django.contrib import admin
from django.urls import include, path
from core.auth_views import SanadiTokenObtainPairView, RegisterView, LogoutView, SanadiTokenRefreshView
from users.account_views import PasswordResetConfirmView, PasswordResetRequestView, VerifyEmailView
from core.media_views import ProtectedMediaView
from core.health import healthz

urlpatterns = [
    path("healthz", healthz),
    path("admin/", admin.site.urls),
    path("api/auth/register/", RegisterView.as_view(), name="register"),
    path("api/auth/token/", SanadiTokenObtainPairView.as_view(), name="token_obtain_pair"),
    path("api/auth/token/refresh/", SanadiTokenRefreshView.as_view(), name="token_refresh"),
    path("api/auth/password-reset/", PasswordResetRequestView.as_view(), name="password-reset"),
    path("api/auth/password-reset/confirm/", PasswordResetConfirmView.as_view(), name="password-reset-confirm"),
    path("api/auth/verify-email/", VerifyEmailView.as_view(), name="verify-email"),
    path("api/auth/logout/", LogoutView.as_view(), name="logout"),
    path("api/v1/", include("users.urls")),
    path("api/v1/", include("documents.urls")),
    path("api/v1/", include("clinical.urls")),
    path("api/v1/", include("monitoring.urls")),
    path("api/v1/", include("nutrition.urls")),
    path("api/v1/", include("carecircle.urls")),
    path("api/v1/", include("audit.urls")),
    path("api/v1/", include("consent.urls")),
    path("api/v1/", include("notifications.urls")),
    path("media/<path:path>", ProtectedMediaView.as_view(), name="media"),
]
