import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

# (METHOD, path) of FastAPI routes the frontend calls; each converted module adds its routes here.
FRONTEND_ROUTES: list[tuple[str, str]] = []


def _dump(tmp_path: Path) -> dict:
    out = tmp_path / "openapi.json"
    subprocess.run([sys.executable, str(ROOT / "scripts" / "dump_openapi.py"), str(out)], check=True, cwd=ROOT)
    return json.loads(out.read_text(encoding="utf-8"))


def routes_missing_response_model(schema: dict, routes: list[tuple[str, str]]) -> list[str]:
    """`"METHOD path"` of each route whose 200 JSON response has no schema, or that is not in the schema."""
    missing = []
    for method, path in routes:
        operation = schema["paths"].get(path, {}).get(method.lower())
        content = (operation or {}).get("responses", {}).get("200", {}).get("content", {}).get("application/json", {})
        if content.get("schema") in (None, {}):
            missing.append(f"{method} {path}")
    return missing


def test_dump_is_valid_openapi_and_deterministic(tmp_path):
    first = _dump(tmp_path)
    assert first["openapi"].startswith("3.")
    assert first["paths"]
    again = tmp_path / "again.json"
    subprocess.run([sys.executable, str(ROOT / "scripts" / "dump_openapi.py"), str(again)], check=True, cwd=ROOT)
    assert again.read_bytes() == (tmp_path / "openapi.json").read_bytes()
    assert b"\r" not in again.read_bytes()  # LF on every platform, so Windows and Linux dumps match


@pytest.fixture(scope="module")
def schema(tmp_path_factory) -> dict:
    return _dump(tmp_path_factory.mktemp("openapi"))


def test_routes_used_by_the_frontend_declare_a_response_model(schema):
    assert routes_missing_response_model(schema, FRONTEND_ROUTES) == []


def test_response_model_check_flags_missing_models_and_unknown_routes(schema):
    # Real routes: /nutrition/analyse has no response_model today, /agent/coordinate has one.
    # If /nutrition/analyse gains a response_model, pick another route without one from the generated schema.
    routes = [("POST", "/nutrition/analyse"), ("POST", "/agent/coordinate"), ("GET", "/no/such/route")]
    assert routes_missing_response_model(schema, routes) == ["POST /nutrition/analyse", "GET /no/such/route"]
