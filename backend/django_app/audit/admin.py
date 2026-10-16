from django.contrib import admin

from .models import AuditEvent


@admin.register(AuditEvent)
class AuditEventAdmin(admin.ModelAdmin):
    list_display = ("occurred_at", "actor_id", "actor_role", "patient_id", "action", "resource", "outcome")
    list_filter = ("outcome", "action", "actor_role")
    search_fields = ("=actor_id", "=patient_id")
    ordering = ("-occurred_at", "-id")

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
