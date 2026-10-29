from django.urls import path

from .views import (
    AvailableCaregiversView,
    AvailableDoctorsView,
    AvailableTimeSlotsView,
    BookingDoctorsForPatientView,
    CancelAppointmentView,
    CareCircleAppointmentsView,
    CareCircleUpdatesView,
    DirectBookAppointmentView,
    DoctorAppointmentDetailView,
    DoctorAppointmentListView,
    DoctorAvailabilityPublicView,
    MyAvailabilityView,
    MyCaregiverDetailView,
    MyCaregiverView,
    MyDoctorDetailView,
    MyDoctorView,
    PendingInvitationsView,
    RespondInvitationView,
)

urlpatterns = [
    # ── Existing read-only views ──────────────────────────────────────────────
    path("care-circle/updates", CareCircleUpdatesView.as_view(), name="care-circle-updates"),
    path("care-circle/appointments", CareCircleAppointmentsView.as_view(), name="care-circle-appointments"),
    path("care-circle/appointments/<int:pk>/cancel", CancelAppointmentView.as_view(), name="care-circle-appointment-cancel"),

    path("care-circle/doctor-appointments", DoctorAppointmentListView.as_view(), name="care-circle-doctor-appointments"),
    path("care-circle/doctor-appointments/<int:pk>", DoctorAppointmentDetailView.as_view(), name="care-circle-doctor-appointment-detail"),
    path("care-circle/booking/doctors", BookingDoctorsForPatientView.as_view(), name="care-circle-booking-doctors"),

    # ── Doctor: weekly availability ───────────────────────────────────────────
    path("care-circle/my-availability", MyAvailabilityView.as_view(), name="care-circle-my-availability"),

    # ── Patient / caregiver: availability-based booking ──────────────────────
    path("care-circle/doctor-availability", DoctorAvailabilityPublicView.as_view(), name="care-circle-doctor-availability"),
    path("care-circle/available-times", AvailableTimeSlotsView.as_view(), name="care-circle-available-times"),
    path("care-circle/book-direct", DirectBookAppointmentView.as_view(), name="care-circle-book-direct"),

    # ── Discovery: who can be linked ─────────────────────────────────────────
    path("care-circle/available-doctors", AvailableDoctorsView.as_view(), name="care-circle-available-doctors"),
    path("care-circle/available-caregivers", AvailableCaregiversView.as_view(), name="care-circle-available-caregivers"),

    # ── Patient: doctor links ─────────────────────────────────────────────────
    path("care-circle/my-doctor", MyDoctorView.as_view(), name="care-circle-my-doctor"),
    path("care-circle/my-doctor/<int:pk>", MyDoctorDetailView.as_view(), name="care-circle-my-doctor-detail"),

    # ── Patient: caregiver invitations ───────────────────────────────────────
    path("care-circle/my-caregiver", MyCaregiverView.as_view(), name="care-circle-my-caregiver"),
    path("care-circle/my-caregiver/<int:pk>", MyCaregiverDetailView.as_view(), name="care-circle-my-caregiver-detail"),

    # ── Caregiver: invitation inbox ───────────────────────────────────────────
    path("care-circle/pending-invitations", PendingInvitationsView.as_view(), name="care-circle-pending-invitations"),
    path("care-circle/pending-invitations/<int:pk>/respond", RespondInvitationView.as_view(), name="care-circle-respond-invitation"),
]
