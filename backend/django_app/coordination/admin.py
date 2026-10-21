from django.contrib import admin

from .models import CoordinationRun, CoordinationSignal


class ReadOnlyAdmin(admin.ModelAdmin):
    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(CoordinationSignal)
class CoordinationSignalAdmin(ReadOnlyAdmin):
    list_display = ("detected_at", "patient_id", "kind", "level", "sent_at", "run_id")
    list_filter = ("kind", "level")
    search_fields = ("=patient__id",)
    ordering = ("-detected_at", "-id")


@admin.register(CoordinationRun)
class CoordinationRunAdmin(ReadOnlyAdmin):
    list_display = ("started_at", "patient_id", "reason", "status", "composed_by", "messages_sent")
    list_filter = ("reason", "status", "composed_by")
    search_fields = ("=patient__id",)
    ordering = ("-started_at", "-id")
