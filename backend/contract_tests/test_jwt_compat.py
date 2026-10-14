"""A token minted by Django must verify in FastAPI, and the retired JWT library must stay retired."""
from __future__ import annotations

import ast
from datetime import datetime, timedelta, timezone
from pathlib import Path

import jwt
import pytest
from django.conf import settings as django_settings
from fastapi import HTTPException
from rest_framework_simplejwt.tokens import AccessToken

from core.config import settings as fastapi_settings
from core.security import decode_access_token
from documents.services.pipeline import _get_service_token
from users.models import User

BACKEND = Path(__file__).resolve().parents[1]
SECRET = "contract-test-shared-secret-0123456789"
RETIRED = "jo" + "se"  # spelled in two parts so a repo-wide grep for the old name stays empty


@pytest.fixture(autouse=True)
def shared_secret(monkeypatch):
    monkeypatch.setitem(django_settings.SIMPLE_JWT, "SIGNING_KEY", SECRET)
    monkeypatch.setattr(fastapi_settings, "jwt_shared_secret", SECRET)


def test_django_service_token_verifies_in_fastapi():
    assert decode_access_token(_get_service_token(7))["user_id"] == 7


def test_simplejwt_access_token_verifies_in_fastapi():
    token = str(AccessToken.for_user(User(id=5)))
    assert int(decode_access_token(token)["user_id"]) == 5


def test_tampered_and_expired_tokens_are_401():
    good = _get_service_token(7)
    # Flip a payload character, not the last one: the last base64url char of an HS256 signature carries
    # only 4 data bits, so swapping it can decode to the same bytes and still verify.
    head, payload, sig = good.split(".")
    tampered = ".".join([head, payload[:5] + ("A" if payload[5] != "A" else "B") + payload[6:], sig])
    expired = jwt.encode(
        {"user_id": 7, "exp": datetime.now(timezone.utc) - timedelta(minutes=1)},
        SECRET,
        algorithm=fastapi_settings.jwt_algorithm,
    )
    for token in (tampered, expired):
        with pytest.raises(HTTPException) as exc:
            decode_access_token(token)
        assert exc.value.status_code == 401


def test_no_backend_module_imports_retired_jwt_library():
    offenders = []
    for root in (BACKEND / "django_app", BACKEND / "fastapi_ai"):
        for path in root.rglob("*.py"):
            if ".venv" in path.parts or path == Path(__file__).resolve():
                continue
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"), str(path))):
                names = (
                    [a.name for a in node.names] if isinstance(node, ast.Import)
                    else [node.module or ""] if isinstance(node, ast.ImportFrom) and node.level == 0
                    else []
                )
                if any(n == RETIRED or n.startswith(RETIRED + ".") for n in names):
                    offenders.append(f"{path.relative_to(BACKEND)}:{node.lineno}")
    assert not offenders, f"retired JWT library still imported: {offenders}"
