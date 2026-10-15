"""Writes the FastAPI OpenAPI schema to a file. Imports the app without starting its lifespan hook."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from main import app  # noqa: E402  (importing main registers routers; models load lazily)


def main(out: str) -> None:
    with open(out, "w", encoding="utf-8", newline="\n") as f:  # newline="\n": same bytes on Windows and Linux
        f.write(json.dumps(app.openapi(), indent=2, sort_keys=True, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    main(sys.argv[1])
