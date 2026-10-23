from unittest.mock import patch

import httpx
from django.test import SimpleTestCase, override_settings

from coordination import compose, templates
from coordination.policy import AUDIENCES, COMPOSE_TIMEOUT

ROLES = {
    "patient": [{"kind": "risk_up", "facts": {"x": 1}}],
    "caregiver": None,
    "doctor": [{"kind": "risk_up", "facts": {"x": 1}}],
}
GOOD = {"patient": "Hello", "caregiver": None, "doctor": "Hi doc"}


def _resp(code=200, body=None):
    return httpx.Response(code, json=body if body is not None else {}, request=httpx.Request("POST", "http://ai.test/agent/compose"))


@override_settings(INTERNAL_API_KEY="k", AI_SERVICE_URL="http://ai.test")
class ComposeTests(SimpleTestCase):
    def test_llm_text_is_used(self):
        with patch("coordination.compose.httpx.post", return_value=_resp(200, GOOD)) as post:
            texts, source = compose.compose(7, "urgent", ROLES)
        assert (texts, source) == (GOOD, "llm")
        assert post.call_args.args[0] == "http://ai.test/agent/compose"
        assert post.call_args.kwargs["json"] == {"patient_id": 7, "urgency": "urgent", "roles": ROLES}
        assert post.call_args.kwargs["headers"] == {"X-Internal-Key": "k"}
        assert post.call_args.kwargs["timeout"] == 30.0

    def test_timeout_falls_back_to_templates(self):
        with patch("coordination.compose.httpx.post", side_effect=httpx.ReadTimeout("slow")):
            texts, source = compose.compose(7, "digest", ROLES)
        assert source == "template" and texts["patient"] and texts["doctor"] and texts["caregiver"] is None

    def test_503_falls_back_to_templates(self):
        with patch("coordination.compose.httpx.post", return_value=_resp(503)):
            texts, source = compose.compose(7, "urgent", ROLES)
        assert source == "template" and texts["patient"]

    def test_invalid_response_falls_back_to_templates(self):
        for body in ({**GOOD, "patient": ""}, {**GOOD, "caregiver": "extra"}, {"patient": "a"}, ["x"]):
            with patch("coordination.compose.httpx.post", return_value=_resp(200, body)):
                _, source = compose.compose(7, "urgent", ROLES)
            assert source == "template", body

    def test_urgent_timeout_is_30_and_digest_60(self):
        assert COMPOSE_TIMEOUT == {"urgent": 30.0, "digest": 60.0}
        with patch("coordination.compose.httpx.post", return_value=_resp(200, GOOD)) as post:
            compose.compose(7, "digest", ROLES)
        assert post.call_args.kwargs["timeout"] == 60.0


class TemplateTests(SimpleTestCase):
    def test_crisis_template_text(self):
        texts = templates.render("urgent", {"patient": [{"kind": "crisis", "facts": {}}], "caregiver": None, "doctor": None})
        assert texts["patient"].startswith("You are not alone.") and texts["doctor"] is None

    def test_every_audience_pair_has_a_line(self):
        for kind, roles in AUDIENCES.items():
            for role in roles:
                assert templates.TEXT[(kind, role)]

    def test_digest_opens_with_summary_line_and_joins(self):
        roles = {"patient": [{"kind": "risk_up", "facts": {}}, {"kind": "adherence_drop", "facts": {}}], "caregiver": None, "doctor": None}
        text = templates.render("digest", roles)["patient"]
        assert text == f"Daily care summary: {templates.TEXT[('risk_up', 'patient')]} {templates.TEXT[('adherence_drop', 'patient')]}"

    def test_repeated_kind_is_said_once_per_role_in_first_seen_order(self):
        low = {"kind": "glucose_low", "facts": {}}
        crisis = {"kind": "crisis", "facts": {}}
        roles = {"patient": [low, dict(low), crisis, dict(low)], "caregiver": [low, dict(low)], "doctor": None}
        out = templates.render("urgent", roles)
        low_p, crisis_p = templates.TEXT[("glucose_low", "patient")], templates.TEXT[("crisis", "patient")]
        assert out["patient"] == f"{low_p} {crisis_p}"
        assert out["caregiver"] == templates.TEXT[("glucose_low", "caregiver")]
        digest = templates.render("digest", {"patient": [low, dict(low)], "caregiver": None, "doctor": None})
        assert digest["patient"] == f"Daily care summary: {low_p}"
