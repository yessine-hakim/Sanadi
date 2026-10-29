from django.contrib import admin

from .models import Appointment, DoctorAvailability, FamilyUpdate

admin.site.register(FamilyUpdate)
admin.site.register(Appointment)
admin.site.register(DoctorAvailability)
