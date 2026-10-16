from django.urls import path

from .views import AuditAccessView

urlpatterns = [
    path("audit/access", AuditAccessView.as_view(), name="audit-access"),
]
