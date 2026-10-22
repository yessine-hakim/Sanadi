from django.contrib import admin

from .models import (
    ClinicalCaseReview,
    CrisisEscalation,
    ImagingAnalysis,
)


@admin.register(CrisisEscalation)
class CrisisEscalationAdmin(admin.ModelAdmin):
    list_display = ("id", "patient", "kind", "status", "physician", "created_at")
    list_filter = ("status", "kind", ("physician", admin.EmptyFieldListFilter))


admin.site.register(ClinicalCaseReview)
admin.site.register(ImagingAnalysis)
