"""A token minted by Django must verify in FastAPI, and the retired JWT library must stay retired."""
from __future__ import annotations

import ast
import base64
import hashlib
import hmac
import json
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import jwt
import pytest
from django.test import override_settings
from fastapi import HTTPException
from rest_framework_simplejwt.tokens import AccessToken

from core.config import settings as fastapi_settings
from core.jwt_keys import b64, generate_keypair, load_jwt_config
from core import security
from core.security import configured_public_keys, decode_access_token
from documents.services.pipeline import _get_service_token
from users.models import User

BACKEND = Path(__file__).resolve().parents[1]
SCRIPT = BACKEND.parent / "scripts" / "gen_jwt_keys.py"
RETIRED = "jo" + "se"  # spelled in two parts so a repo-wide grep for the old name stays empty


@pytest.fixture
def keys():
    return {kid: generate_keypair() for kid in ("old", "new")}  # kid -> (private, public)


def _config(keys, kid):
    return load_jwt_config({"JWT_PRIVATE_KEY": b64(keys[kid][0]), "JWT_KEY_ID": kid}, False)


def _list_in_fastapi(monkeypatch, keys, *key_ids):
    monkeypatch.setattr(fastapi_settings, "jwt_public_keys", json.dumps({k: b64(keys[k][1]) for k in key_ids}))


@pytest.fixture(autouse=True)
def signing_old(keys, monkeypatch):
    _list_in_fastapi(monkeypatch, keys, "old")
    with override_settings(JWT_KEY_CONFIG=_config(keys, "old")):
        yield


def _forge_hs256(payload: dict, secret: bytes, kid: str) -> str:
    """PyJWT refuses a PEM as an HMAC secret, which is exactly the attack being simulated."""
    seg = lambda raw: base64.urlsafe_b64encode(raw).rstrip(b"=")  # noqa: E731
    header = {"alg": "HS256", "typ": "JWT", "kid": kid}
    signing_input = seg(json.dumps(header).encode()) + b"." + seg(json.dumps(payload).encode())
    return (signing_input + b"." + seg(hmac.new(secret, signing_input, hashlib.sha256).digest())).decode()


def _assert_401(token):
    with pytest.raises(HTTPException) as exc:
        decode_access_token(token)
    assert exc.value.status_code == 401


def test_django_service_token_verifies_in_fastapi():
    claims = decode_access_token(_get_service_token(7))
    assert claims["user_id"] == 7
    assert claims["role"] == "service"


def test_simplejwt_access_token_verifies_in_fastapi():
    token = str(AccessToken.for_user(User(id=5)))
    assert int(decode_access_token(token)["user_id"]) == 5


def test_tampered_expired_wrong_kid_and_hs256_tokens_are_401(keys):
    good = _get_service_token(7)
    # Flip a payload character, not the last: the last base64url char of a signature carries too few bits to be reliable.
    head, payload, sig = good.split(".")
    tampered = ".".join([head, payload[:5] + ("A" if payload[5] != "A" else "B") + payload[6:], sig])
    now = datetime.now(timezone.utc)
    expired = jwt.encode(
        {"user_id": 7, "exp": now - timedelta(minutes=1)}, keys["old"][0], algorithm="EdDSA", headers={"kid": "old"}
    )
    unlisted = jwt.encode(
        {"user_id": 7, "exp": now + timedelta(minutes=5)}, keys["new"][0], algorithm="EdDSA", headers={"kid": "new"}
    )
    confused = _forge_hs256({"user_id": 7, "exp": int((now + timedelta(minutes=5)).timestamp())}, keys["old"][1], "old")
    for token in (tampered, expired, unlisted, confused):
        _assert_401(token)


def test_rotation_publish_public_key_before_switching_signer(keys, monkeypatch):
    old_token = str(AccessToken.for_user(User(id=7)))  # simplejwt needs a jti, which service tokens lack
    both = load_jwt_config(
        {"JWT_PRIVATE_KEY": b64(keys["new"][0]), "JWT_KEY_ID": "new", "JWT_PUBLIC_KEYS": json.dumps({"old": b64(keys["old"][1])})},
        False,
    )
    with override_settings(JWT_KEY_CONFIG=both):
        new_token = str(AccessToken.for_user(User(id=7)))
        _assert_401(new_token)  # FastAPI lists only "old": switching first would lock everyone out
        _list_in_fastapi(monkeypatch, keys, "old", "new")
        assert int(decode_access_token(new_token)["user_id"]) == 7
        assert int(decode_access_token(old_token)["user_id"]) == 7  # tokens minted before the switch live on
        assert int(AccessToken(old_token)["user_id"]) == 7  # and Django still accepts them


def test_generator_output_loads_in_both_services(monkeypatch):
    out = subprocess.run(
        [sys.executable, str(SCRIPT), "--kid", "t1"], capture_output=True, text=True, check=True
    ).stdout
    env = dict(line.split("=", 1) for line in out.splitlines() if line and not line.startswith("#"))
    cfg = load_jwt_config(env, False)
    monkeypatch.setattr(fastapi_settings, "jwt_public_keys", env["JWT_PUBLIC_KEYS"])
    assert cfg.key_id == "t1" and set(configured_public_keys()) == {"t1"}
    assert configured_public_keys()["t1"] == cfg.public_pems["t1"]
    with override_settings(JWT_KEY_CONFIG=cfg):
        assert decode_access_token(_get_service_token(7))["user_id"] == 7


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


def test_fastapi_accepts_only_eddsa():
    assert security.ALGORITHMS == ["EdDSA"]
