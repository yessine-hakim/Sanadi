import pytest
from fastapi import HTTPException

from core.config import Settings
from core.internal_auth import require_internal_key


def test_internal_key_has_no_default(monkeypatch):
    monkeypatch.delenv("INTERNAL_API_KEY", raising=False)
    assert Settings(_env_file=None).internal_api_key == ""


@pytest.mark.parametrize("header", [None, "", "dev-internal-key"])
def test_unset_key_denies_every_request(monkeypatch, header):
    monkeypatch.setattr("core.internal_auth.settings.internal_api_key", "")
    with pytest.raises(HTTPException) as exc:
        require_internal_key(header)
    assert exc.value.status_code == 401


def test_matching_key_is_accepted(monkeypatch):
    monkeypatch.setattr("core.internal_auth.settings.internal_api_key", "s3cret")
    assert require_internal_key("s3cret") is None
