from django.contrib import admin

from .models import DoctorProfile


@admin.register(DoctorProfile)
class DoctorProfileAdmin(admin.ModelAdmin):
    list_display = ("user", "specialization", "license_number", "hospital_affiliation", "is_verified")
    list_editable = ("is_verified",)
    list_filter = ("is_verified",)
    search_fields = ("user__username", "license_number")
