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
    """`"METHOD path"` of each route not in the schema or with no 2xx response carrying a JSON schema.

    Any 2xx code counts (200, 201, 202, ...). A 2xx without content (204) does not, so a route that only
    returns 204 is reported: the frontend types its body from a response_model, and 204 has none.
    """
    missing = []
    for method, path in routes:
        responses = schema["paths"].get(path, {}).get(method.lower(), {}).get("responses", {})
        has_json_model = any(
            code.startswith("2") and body.get("content", {}).get("application/json", {}).get("schema") not in (None, {})
            for code, body in responses.items()
        )
        if not has_json_model:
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


def test_response_model_check_accepts_any_2xx_json_schema():
    def op(*responses):
        return {"responses": {code: body for code, body in responses}}

    json_body = {"content": {"application/json": {"schema": {"$ref": "#/components/schemas/X"}}}}
    schema = {
        "paths": {
            "/created": {"post": op(("201", json_body))},
            "/accepted": {"post": op(("202", json_body), ("422", {}))},
            "/no-content": {"delete": op(("204", {"description": "No Content"}))},
            "/error-only": {"get": op(("404", json_body))},
        }
    }
    routes = [("POST", "/created"), ("POST", "/accepted"), ("DELETE", "/no-content"), ("GET", "/error-only")]
    # A 2xx without a JSON schema, or a schema only on a non-2xx code, counts as no response_model.
    assert routes_missing_response_model(schema, routes) == ["DELETE /no-content", "GET /error-only"]


def test_response_model_check_flags_missing_models_and_unknown_routes(schema):
    # Real routes: /nutrition/analyse has no response_model today, /agent/coordinate has one.
    # If /nutrition/analyse gains a response_model, pick another route without one from the generated schema.
    routes = [("POST", "/nutrition/analyse"), ("POST", "/agent/coordinate"), ("GET", "/no/such/route")]
    assert routes_missing_response_model(schema, routes) == ["POST /nutrition/analyse", "GET /no/such/route"]
