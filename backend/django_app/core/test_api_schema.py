import json
import tempfile
from pathlib import Path

from django.core.management import call_command
from django.test import SimpleTestCase

from core.api_schema import ALLOWED_OPERATIONS

_METHODS = {"get", "post", "put", "patch", "delete"}


def generate_schema() -> dict:
    """Runs the same command the committed file is produced with; any warning or invalid schema raises CommandError."""
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "schema.json"
        call_command("spectacular", "--format", "openapi-json", "--file", str(out), "--validate", "--fail-on-warn")
        return json.loads(out.read_text(encoding="utf-8"))


class ApiSchemaTests(SimpleTestCase):
    def test_schema_generates_without_warnings(self):
        generate_schema()

    def test_every_allowlisted_operation_is_in_the_schema(self):
        schema = generate_schema()
        present = {
            (method.upper(), path)
            for path, item in schema["paths"].items()
            for method in item
            if method in _METHODS
        }
        self.assertEqual(
            present,
            set(ALLOWED_OPERATIONS),
            f"missing from schema: {sorted(set(ALLOWED_OPERATIONS) - present)}; "
            f"unexpected in schema: {sorted(present - set(ALLOWED_OPERATIONS))}",
        )
