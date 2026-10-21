"""Test helpers shared by the coordination tests."""
from __future__ import annotations

from itertools import count

from django.contrib.auth import get_user_model

from users.models import PatientCaregiverLink, PatientDoctorLink, UserRole

_seq = count(1)


def _make_user(role, **kw):
    n = next(_seq)
    values = dict(username=f"{role}{n}", password="x", email=f"{role}{n}@example.com", role=role)
    values.update(kw)
    return get_user_model().objects.create_user(**values)


def make_patient(**kw):
    return _make_user(UserRole.PATIENT, **kw)


def make_doctor(**kw):
    return _make_user(UserRole.DOCTOR, **kw)


def make_caregiver(**kw):
    return _make_user(UserRole.CAREGIVER, **kw)


def link_doctor(patient, doctor):
    return PatientDoctorLink.objects.create(patient=patient, doctor=doctor)


def link_caregiver(patient, caregiver, status="accepted"):
    return PatientCaregiverLink.objects.create(patient=patient, caregiver=caregiver, status=status)
