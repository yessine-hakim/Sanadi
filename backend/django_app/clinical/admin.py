from django.contrib import admin

from . import cases
from .models import (
    ClinicalCaseReview,
    CrisisEscalation,
    ImagingAnalysis,
)


@admin.register(CrisisEscalation)
class CrisisEscalationAdmin(admin.ModelAdmin):
    list_display = ("id", "patient", "kind", "status", "physician", "created_at")
    list_filter = ("status", "kind", ("physician", admin.EmptyFieldListFilter))
    # Closing has side effects (event ack, alert resolve, unlock), so it only happens through cases.update_case.
    readonly_fields = ("status", "closed_at", "closed_by", "resolution_note")
    actions = ("close_cases",)

    @admin.action(description="Close selected cases")
    def close_cases(self, request, queryset):
        closed = skipped = 0
        for pk in queryset.values_list("pk", flat=True):
            try:
                cases.update_case(pk, request.user, CrisisEscalation.Status.CLOSED, "Closed in Django admin")
                closed += 1
            except cases.AlreadyClosed:
                skipped += 1
        self.message_user(request, f"Closed {closed} case(s); skipped {skipped} already closed.")


admin.site.register(ClinicalCaseReview)
admin.site.register(ImagingAnalysis)
