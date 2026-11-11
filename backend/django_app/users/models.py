from __future__ import annotations

from datetime import date

from django.conf import settings
from django.contrib.auth.models import AbstractUser
from django.db import models
from django.db.models import Q
from django.db.models.functions import Lower
from django.utils.timezone import now


class LinkStatus(models.TextChoices):
    PENDING  = "pending",  "Pending"
    ACCEPTED = "accepted", "Accepted"
    REJECTED = "rejected", "Rejected"


class UserRole(models.TextChoices):
    PATIENT   = "patient",   "Patient"
    DOCTOR    = "doctor",    "Doctor"
    CAREGIVER = "caregiver", "Caregiver"


class GenderChoices(models.TextChoices):
    MALE   = "Male",   "Male"
    FEMALE = "Female", "Female"


class SmokingStatusChoices(models.TextChoices):
    # Strings match the Kaggle diabetes_prediction_dataset label-encoder vocab.
    NEVER       = "never",       "Never"
    FORMER      = "former",      "Former"
    CURRENT     = "current",     "Current"
    EVER        = "ever",        "Ever"
    NOT_CURRENT = "not current", "Not current"
    NO_INFO     = "No Info",     "No info"


class DiabetesTypeChoices(models.TextChoices):
    TYPE_1      = "Type 1",      "Type 1"
    TYPE_2      = "Type 2",      "Type 2"
    PREDIABETES = "Prediabetes", "Prediabetes"


class GlucoseContext(models.TextChoices):
    FASTING       = "fasting",       "Fasting"
    TWO_HOUR_OGTT = "two_hour_ogtt", "2-hour OGTT"
    RANDOM        = "random",        "Random"
    UNKNOWN       = "unknown",       "Unknown"


class User(AbstractUser):
    role            = models.CharField(max_length=20, choices=UserRole.choices, default=UserRole.PATIENT)
    profile_picture = models.ImageField(upload_to="profile_pictures/", null=True, blank=True)
    preferred_language  = models.CharField(
        max_length=2, choices=[("en", "English"), ("fr", "French"), ("ar", "Arabic")], default="en"
    )
    email_notifications = models.BooleanField(default=True)
    email_verified = models.BooleanField(default=False)
    pending_email = models.EmailField(blank=True)

    class Meta(AbstractUser.Meta):
        constraints = [
            models.UniqueConstraint(
                Lower("email"), condition=Q(email_verified=True), name="unique_verified_email"
            )
        ]


class PatientProfile(models.Model):
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="patient_profile"
    )

    # Demographics
    date_of_birth  = models.DateField(null=True, blank=True)
    gender         = models.CharField(max_length=10, choices=GenderChoices.choices, null=True, blank=True)
    height_cm      = models.DecimalField(max_digits=5, decimal_places=1, null=True, blank=True)
    weight_kg      = models.DecimalField(max_digits=5, decimal_places=1, null=True, blank=True)

    # Comorbidities
    hypertension   = models.BooleanField(null=True, blank=True)
    heart_disease  = models.BooleanField(null=True, blank=True)
    smoking_status = models.CharField(max_length=20, choices=SmokingStatusChoices.choices, null=True, blank=True)

    # Diabetes-specific
    diabetes_type       = models.CharField(
        max_length=20, choices=DiabetesTypeChoices.choices, default=DiabetesTypeChoices.TYPE_2
    )
    hba1c_level         = models.DecimalField(max_digits=4, decimal_places=2, null=True, blank=True)
    blood_glucose_level = models.IntegerField(null=True, blank=True)
    allergies           = models.JSONField(default=list)
    blood_glucose_context = models.CharField(
        max_length=16, choices=GlucoseContext.choices, default=GlucoseContext.UNKNOWN
    )
    diabetes_diagnosed  = models.BooleanField(default=False)
    # Set when hba1c_level, blood_glucose_level or blood_glucose_context is saved by the patient (MeView, signup).
    glycemic_values_updated_at = models.DateTimeField(null=True, blank=True)

    @property
    def age(self) -> int | None:
        if not self.date_of_birth:
            return None
        today: date = now().date()
        return (
            today.year - self.date_of_birth.year
            - ((today.month, today.day) < (self.date_of_birth.month, self.date_of_birth.day))
        )

    @property
    def bmi(self) -> float | None:
        if not self.height_cm or not self.weight_kg or float(self.height_cm) <= 0:
            return None
        h = float(self.height_cm) / 100.0
        return round(float(self.weight_kg) / (h * h), 2)

    def __str__(self):
        return f"PatientProfile(user={self.user_id})"


class DoctorProfile(models.Model):
    user                 = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="doctor_profile"
    )
    specialization       = models.CharField(max_length=100, blank=True)
    license_number       = models.CharField(max_length=64, blank=True)
    hospital_affiliation = models.CharField(max_length=200, blank=True)
    # Set by an admin after checking the licence; unverified doctors see no patient data.
    is_verified          = models.BooleanField(default=False)

    def __str__(self):
        return f"DoctorProfile(user={self.user_id})"


class CaregiverProfile(models.Model):
    user            = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="caregiver_profile"
    )
    relationship    = models.CharField(max_length=50, blank=True)  # e.g. "spouse", "parent"
    is_professional = models.BooleanField(default=False)

    def __str__(self):
        return f"CaregiverProfile(user={self.user_id})"


class PatientCaregiverLink(models.Model):
    """Patient-initiated caregiver invite with accept/reject flow."""

    patient = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="caregiver_links",
    )
    caregiver = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="patient_links_as_caregiver",
    )
    status = models.CharField(
        max_length=16, choices=LinkStatus.choices, default=LinkStatus.PENDING
    )
    created_at = models.DateTimeField(auto_now_add=True)
    responded_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        # Reuses the existing DB table created by the documents app migration.
        db_table = "documents_patientcaregiverlink"
        constraints = [
            models.UniqueConstraint(
                fields=["patient", "caregiver"],
                name="uniq_patient_caregiver_document_link",
            )
        ]

    def __str__(self) -> str:
        return f"Caregiver {self.caregiver_id} → Patient {self.patient_id} [{self.status}]"


class PatientDoctorLink(models.Model):
    """Patient-initiated doctor link (immediate, no acceptance step)."""

    patient = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="doctor_links",
    )
    doctor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="patient_links_as_doctor",
    )
    linked_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["patient", "doctor"],
                name="uniq_patient_doctor_link",
            )
        ]

    def __str__(self) -> str:
        return f"Patient {self.patient_id} ↔ Doctor {self.doctor_id}"
