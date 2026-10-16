import base64
import json
import logging

import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi import Depends, FastAPI, HTTPException
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from core import security
from core.config import settings
from core.patient_access import assert_patient_access
from core.rbac import require_roles
from core.security import get_current_claims


def _app() -> FastAPI:
    app = FastAPI()

    @app.get("/any")
    def any_route(claims: dict = Depends(get_current_claims)):
        return claims

    @app.get("/patient")
    def patient_route(claims: dict = Depends(require_roles("patient"))):
        return claims

    @app.get("/service")
    def service_route(claims: dict = Depends(require_roles("service"))):
        return claims

    return app


@pytest.fixture
def client():
    return TestClient(_app())


def _bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _hand_built(header: dict, payload: dict, signature: bytes = b"sig") -> str:
    """PyJWT refuses to encode some forged headers, so build them by hand."""
    return ".".join(
        [_b64url(json.dumps(header).encode()), _b64url(json.dumps(payload).encode()), _b64url(signature)]
    )


def test_valid_token_passes_via_bearer_and_cookie(client, jwt_signer):
    token = jwt_signer.token()
    assert client.get("/patient", headers=_bearer(token)).status_code == 200
    client.cookies.set("access_token", token)
    assert client.get("/patient").status_code == 200


def test_claims_come_back(client, jwt_signer):
    body = client.get("/any", headers=_bearer(jwt_signer.token({"user_id": 9}))).json()
    assert body["user_id"] == 9 and body["role"] == "patient"


def test_unknown_kid_is_401(client, jwt_signer):
    assert client.get("/any", headers=_bearer(jwt_signer.token(kid="other"))).status_code == 401


def test_missing_kid_is_401(client, jwt_signer):
    token = jwt.encode({"role": "patient", "user_id": 1}, jwt_signer.private_pem, algorithm="EdDSA")
    assert client.get("/any", headers=_bearer(token)).status_code == 401


@pytest.mark.parametrize("kid", [5, ["test-1"], None], ids=["numeric", "list", "null"])
def test_non_string_kid_is_401(client, jwt_signer, kid):
    token = _hand_built({"alg": "EdDSA", "typ": "JWT", "kid": kid}, {"role": "patient", "user_id": 1})
    assert client.get("/any", headers=_bearer(token)).status_code == 401


def test_hs256_with_the_public_pem_as_secret_is_401(client, jwt_signer):
    # Algorithm confusion: PyJWT will not encode with a PEM secret, so hand-sign the HMAC.
    import hashlib
    import hmac

    header = {"alg": "HS256", "typ": "JWT", "kid": jwt_signer.kid}
    payload = {"role": "patient", "user_id": 1}
    signing_input = ".".join(
        [_b64url(json.dumps(header).encode()), _b64url(json.dumps(payload).encode())]
    ).encode()
    sig = hmac.new(jwt_signer.public_pem, signing_input, hashlib.sha256).digest()
    token = signing_input.decode() + "." + _b64url(sig)
    assert client.get("/any", headers=_bearer(token)).status_code == 401


def test_alg_none_is_401(client, jwt_signer):
    token = _hand_built({"alg": "none", "typ": "JWT", "kid": jwt_signer.kid}, {"role": "patient", "user_id": 1}, b"")
    assert client.get("/any", headers=_bearer(token)).status_code == 401


def test_tampered_payload_is_401(client, jwt_signer):
    head, _payload, sig = jwt_signer.token().split(".")
    forged = _b64url(json.dumps({"role": "doctor", "user_id": 1, "exp": 4102444800}).encode())
    assert client.get("/any", headers=_bearer(f"{head}.{forged}.{sig}")).status_code == 401


def test_expired_token_is_401(client, jwt_signer):
    assert client.get("/any", headers=_bearer(jwt_signer.token(expires_in=-10))).status_code == 401


@pytest.mark.parametrize("token", ["not-a-jwt", "a.b.c", ""])
def test_garbage_is_401_not_500(client, jwt_signer, token):
    assert client.get("/any", headers=_bearer(token)).status_code == 401


@pytest.mark.parametrize(
    "raw",
    [
        "",
        "{bad",
        "[]",
        '{"k":"!!"}',
        json.dumps({"k": base64.b64encode(b"hello").decode()}),
        '{"k":5}',
    ],
    ids=["empty", "bad-json", "not-an-object", "bad-b64", "not-a-pem", "not-a-string"],
)
def test_bad_key_config_rejects_every_token(client, jwt_signer, monkeypatch, raw):
    monkeypatch.setattr(settings, "jwt_public_keys", raw)
    assert security.configured_public_keys() == {}
    assert client.get("/any", headers=_bearer(jwt_signer.token(kid="k"))).status_code == 401


def test_a_non_ed25519_key_is_rejected(monkeypatch):
    from cryptography.hazmat.primitives.asymmetric import rsa

    pem = (
        rsa.generate_private_key(public_exponent=65537, key_size=2048)
        .public_key()
        .public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
    )
    monkeypatch.setattr(settings, "jwt_public_keys", json.dumps({"k": base64.b64encode(pem).decode()}))
    assert security.configured_public_keys() == {}


def test_two_keys_both_verify_during_rotation(client, jwt_signer, monkeypatch):
    other = Ed25519PrivateKey.generate()
    other_private = other.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    )
    other_public = other.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    monkeypatch.setattr(
        settings,
        "jwt_public_keys",
        json.dumps(
            {
                jwt_signer.kid: jwt_signer.public_b64,
                "test-2": base64.b64encode(other_public).decode(),
            }
        ),
    )
    assert client.get("/any", headers=_bearer(jwt_signer.token())).status_code == 200
    assert client.get("/any", headers=_bearer(jwt_signer.token(kid="test-2", key=other_private))).status_code == 200


def test_a_key_under_the_wrong_kid_is_401(client, jwt_signer):
    other = Ed25519PrivateKey.generate().private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    )
    assert client.get("/any", headers=_bearer(jwt_signer.token(key=other))).status_code == 401


def test_service_role_gating(client, jwt_signer):
    token = jwt_signer.token({"role": "service"})
    assert client.get("/patient", headers=_bearer(token)).status_code == 403
    assert client.get("/service", headers=_bearer(token)).status_code == 200


def test_service_role_has_no_patient_access():
    with pytest.raises(HTTPException) as exc:
        assert_patient_access({"role": "service", "user_id": 1}, 1)
    assert exc.value.status_code == 403


def _ws_app() -> FastAPI:
    from psychology.router import router

    app = FastAPI()
    app.include_router(router)
    return app


def test_websocket_rejects_a_forged_token(jwt_signer):
    forged = _hand_built({"alg": "HS256", "typ": "JWT", "kid": jwt_signer.kid}, {"role": "patient", "user_id": 1})
    with pytest.raises(WebSocketDisconnect):
        with TestClient(_ws_app()).websocket_connect(f"/ws/emotion/1?token={forged}"):
            pass


def test_log_key_status_warns_only_when_keys_are_missing(jwt_signer, monkeypatch, caplog):
    with caplog.at_level(logging.WARNING, logger="core.security"):
        security.log_key_status()
    assert caplog.records == []
    monkeypatch.setattr(settings, "jwt_public_keys", "")
    with caplog.at_level(logging.WARNING, logger="core.security"):
        security.log_key_status()
    assert any(r.levelno == logging.WARNING for r in caplog.records)


def test_only_eddsa_is_accepted():
    assert security.ALGORITHMS == ["EdDSA"]
