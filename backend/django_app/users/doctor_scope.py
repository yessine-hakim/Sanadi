"""Doctor ↔ patient assignment used for scoped APIs (documents, monitoring, nutrition, etc.)."""


def is_verified_doctor(user) -> bool:
    from users.models import DoctorProfile

    return DoctorProfile.objects.filter(user=user, is_verified=True).exists()


def patient_ids_for_doctor(doctor) -> list[int]:
    """Patients who linked this doctor (Care Circle → Manage My Care Team); none until the doctor is verified."""
    from users.models import PatientDoctorLink

    if not is_verified_doctor(doctor):
        return []
    return list(
        PatientDoctorLink.objects.filter(doctor=doctor).values_list("patient_id", flat=True).distinct()
    )
