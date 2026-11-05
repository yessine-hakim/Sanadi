import base64
import json
import time
from types import SimpleNamespace

import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from core.config import settings


@pytest.fixture(autouse=True)
def _no_retry_sleep(monkeypatch):
    """The gateway pauses before its one retry; tests must not wait for it."""
    monkeypatch.setattr("core.llm._sleep", lambda _s: None)


def pytest_configure(config):
    config.addinivalue_line("markers", "real_consent: run the real consent check instead of the allow-all stub")
    config.addinivalue_line("markers", "real_crisis_llm: run the real crisis LLM check instead of the None stub")


@pytest.fixture(autouse=True)
def _consent_granted(request, monkeypatch):
    if request.node.get_closest_marker("real_consent") is None:
        monkeypatch.setattr("core.consent.consent_granted", lambda user_id, kind: True)


@pytest.fixture(autouse=True)
def _crisis_llm_off(request, monkeypatch):
    if request.node.get_closest_marker("real_crisis_llm") is None:
        monkeypatch.setattr("psychology.crisis.llm_risk", lambda text, recent, *, user_id: None)


@pytest.fixture
def jwt_signer(monkeypatch):
    """A runtime Ed25519 keypair, registered as the only trusted key under kid "test-1"."""
    private = Ed25519PrivateKey.generate()
    private_pem = private.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    )
    public_pem = private.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    public_b64 = base64.b64encode(public_pem).decode("ascii")
    kid = "test-1"
    monkeypatch.setattr(settings, "jwt_public_keys", json.dumps({kid: public_b64}))

    def token(claims=None, *, kid=kid, alg="EdDSA", key=None, expires_in=300) -> str:
        now = int(time.time())
        payload = {"role": "patient", "user_id": 1, **(claims or {}), "iat": now, "exp": now + expires_in}
        return jwt.encode(payload, key or private_pem, algorithm=alg, headers={"kid": kid})

    return SimpleNamespace(token=token, public_b64=public_b64, public_pem=public_pem, private_pem=private_pem, kid=kid)
