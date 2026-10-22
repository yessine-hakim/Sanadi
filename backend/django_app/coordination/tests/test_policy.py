from django.test import SimpleTestCase

from coordination.models import CoordinationSignal
from coordination.policy import AUDIENCES, LEVELS, roles_payload, select, urgent_title


def sig(kind):
    return CoordinationSignal(kind=kind, level=LEVELS[kind], facts={r: {"x": 1} for r in AUDIENCES[kind]})


class PolicyTests(SimpleTestCase):
    def test_levels(self):
        assert {k for k, v in LEVELS.items() if v == "urgent"} == {"crisis", "risk_critical", "review_requested"}
        assert set(LEVELS) == set(AUDIENCES)

    def test_event_selects_urgent_only(self):
        urgent, notable = select([sig("crisis"), sig("risk_up")], "event")
        assert [s.kind for s in urgent] == ["crisis"] and notable == []

    def test_digest_selects_both(self):
        urgent, notable = select([sig("crisis"), sig("risk_up")], "digest")
        assert [s.kind for s in urgent] == ["crisis"] and [s.kind for s in notable] == ["risk_up"]

    def test_roles_payload_drops_missing_recipients(self):
        p = roles_payload([sig("crisis")], has_doctor=False, has_caregivers=False)
        assert p["doctor"] is None and p["caregiver"] is None and p["patient"][0]["kind"] == "crisis"

    def test_roles_payload_keeps_facts_per_role(self):
        p = roles_payload([sig("crisis")], has_doctor=True, has_caregivers=True)
        assert p["doctor"] == [{"kind": "crisis", "facts": {"x": 1}}]

    def test_roles_payload_skips_roles_outside_audience(self):
        p = roles_payload([sig("therapy_summary")], has_doctor=True, has_caregivers=True)
        assert p["patient"] is None and p["doctor"] and p["caregiver"]

    def test_urgent_title_prefers_crisis(self):
        assert urgent_title([sig("risk_critical"), sig("crisis")]) == "Urgent: crisis support"
        assert urgent_title([sig("risk_critical")]) == "Urgent: risk is now critical"
