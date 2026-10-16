"""Print a fresh Ed25519 JWT keypair as env lines. Writes nothing to disk: redirect or paste it yourself."""
import argparse
import json
import secrets
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend" / "django_app"))
from core.jwt_keys import b64, generate_keypair  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--kid", default=f"k{datetime.now(timezone.utc):%Y%m%d}-{secrets.token_hex(3)}")
    kid = parser.parse_args().kid
    private, public = generate_keypair()
    print("# backend/jwt-private.env")
    print(f"JWT_KEY_ID={kid}")
    print(f"JWT_PRIVATE_KEY={b64(private)}")
    print()
    print("# backend/.env (merge into the existing JSON object when rotating)")
    print(f"JWT_PUBLIC_KEYS={json.dumps({kid: b64(public)})}")


if __name__ == "__main__":
    main()
