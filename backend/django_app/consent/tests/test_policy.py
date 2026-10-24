from django.test import TestCase

from consent import policy
from consent.models import ConsentRecord
from coordination.tests.factories import _make_user, make_caregiver, make_doctor, make_patient

AI, CAM, VOICE, TERMS = (
    ConsentRecord.Kind.AI_PROCESSING,
    ConsentRecord.Kind.CAMERA,
    ConsentRecord.Kind.VOICE,
    ConsentRecord.Kind.PROFESSIONAL_TERMS,
)


def row(user, kind, granted=True, version=policy.CURRENT_VERSION):
    return ConsentRecord.objects.create(user=user, kind=kind, granted=granted, version=version)


class PolicyTests(TestCase):
    def test_latest_row_wins(self):
        p = make_patient()
        row(p, AI)
        row(p, AI, granted=False)
        self.assertIs(policy.has(p.id, AI), False)

    def test_old_version_required_kind_fails_optional_passes(self):
        p = make_patient()
        row(p, AI, version="2025-01-v0")
        row(p, CAM, version="2025-01-v0")
        self.assertIs(policy.has(p.id, AI), False)
        self.assertIs(policy.has(p.id, CAM), True)

    def test_required_ok_per_role(self):
        patient, doctor, cg, nobody = make_patient(), make_doctor(), make_caregiver(), _make_user("")
        self.assertFalse(policy.required_ok(patient))
        self.assertEqual(policy.missing_required(patient), [AI])
        self.assertFalse(policy.required_ok(doctor))
        self.assertFalse(policy.required_ok(cg))
        self.assertTrue(policy.required_ok(nobody))
        row(patient, AI)
        row(doctor, TERMS)
        row(cg, TERMS)
        self.assertTrue(all(policy.required_ok(u) for u in (patient, doctor, cg)))

    def test_superuser_is_not_gated(self):
        # createsuperuser leaves role at its "patient" default.
        self.assertTrue(policy.required_ok(make_patient(is_superuser=True)))

    def test_apply_grants_writes_only_changes(self):
        p = make_patient()
        policy.apply_grants(p, {AI: True, CAM: True})
        policy.apply_grants(p, {AI: True, CAM: True})
        self.assertEqual(ConsentRecord.objects.filter(user=p).count(), 2)

    def test_withdraw_ai_cascades(self):
        p = make_patient()
        policy.apply_grants(p, {AI: True, CAM: True, VOICE: True})
        policy.apply_grants(p, {AI: False})
        self.assertFalse(policy.latest(p.id, CAM).granted)
        self.assertFalse(policy.latest(p.id, VOICE).granted)
        self.assertFalse(policy.latest(p.id, AI).granted)

    def test_camera_without_ai_rejected(self):
        p = make_patient()
        with self.assertRaises(policy.ConsentError) as cm:
            policy.apply_grants(p, {CAM: True})
        self.assertEqual(cm.exception.kinds, [CAM])
        with self.assertRaises(policy.ConsentError):
            policy.apply_grants(p, {AI: False, CAM: True})
        self.assertEqual(ConsentRecord.objects.count(), 0)

    def test_role_kind_rejected(self):
        with self.assertRaises(policy.ConsentError):
            policy.apply_grants(make_patient(), {TERMS: True})
        with self.assertRaises(policy.ConsentError):
            policy.apply_grants(make_doctor(), {CAM: True})

    def test_version_bump_rewrites(self):
        p = make_patient()
        row(p, AI, version="2025-01-v0")
        policy.apply_grants(p, {AI: True})
        self.assertEqual(policy.latest(p.id, AI).version, policy.CURRENT_VERSION)
        self.assertTrue(policy.has(p.id, AI))

    def test_withdraw_ai_does_not_write_rows_for_ungranted_optins(self):
        p = make_patient()
        policy.apply_grants(p, {AI: True})
        policy.apply_grants(p, {AI: False})
        self.assertEqual(ConsentRecord.objects.filter(user=p).count(), 2)
        self.assertIsNone(policy.latest(p.id, CAM))
        self.assertIsNone(policy.latest(p.id, VOICE))
