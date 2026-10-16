from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]
COMPOSE_FILES = ["docker-compose.yml", "docker-compose.demo.yml"]
PRIVATE = "./backend/jwt-private.env"
DJANGO_IMAGE_SERVICES = {
    "docker-compose.yml": {"django_app", "worker", "beat"},
    "docker-compose.demo.yml": {"migrate", "django_app", "worker", "beat"},
}


def _entries(service: dict) -> list:
    env_file = service.get("env_file", [])
    return [env_file] if isinstance(env_file, (str, dict)) else list(env_file)


def _env_files(service: dict) -> list[str]:
    return [e["path"] if isinstance(e, dict) else e for e in _entries(service)]


def _lines(path: str) -> list[str]:
    return [line.strip() for line in (ROOT / path).read_text(encoding="utf-8").splitlines()]


def test_only_django_image_services_get_the_private_key_file():
    for name in COMPOSE_FILES:
        services = yaml.safe_load((ROOT / name).read_text(encoding="utf-8"))["services"]
        assert DJANGO_IMAGE_SERVICES[name] <= set(services), f"{name}: expected services were renamed"
        for svc_name, svc in services.items():
            files = _env_files(svc)
            if svc_name in DJANGO_IMAGE_SERVICES[name]:
                assert files == ["./backend/.env", PRIVATE], f"{name}: {svc_name}: {files}"
                private_entry = _entries(svc)[1]
                if name == "docker-compose.yml":  # dev: optional, so a fresh clone can start the DB
                    assert private_entry == {"path": PRIVATE, "required": False}, f"{name}: {svc_name}"
                else:  # demo: a plain entry, required (fail closed)
                    assert private_entry == PRIVATE, f"{name}: {svc_name}"
            else:
                assert PRIVATE not in files, f"{name}: {svc_name} must not read the private key"


def test_private_key_files_are_gitignored_and_dockerignored():
    gitignore = _lines(".gitignore")
    assert "backend/jwt-private.env" in gitignore
    assert "backend/jwt-private.env.demo" in gitignore
    dockerignore = _lines("backend/.dockerignore")
    assert "jwt-private.env" in dockerignore
    assert "jwt-private.env.demo" in dockerignore


def test_private_example_holds_only_private_vars():
    keys = {
        line.split("=", 1)[0].strip()
        for line in _lines("backend/jwt-private.env.example")
        if "=" in line and not line.startswith("#")
    }
    assert keys == {"JWT_KEY_ID", "JWT_PRIVATE_KEY"}


def test_app_env_examples_have_public_keys_and_no_private_material():
    for name in ("backend/.env.example", "backend/.env.demo.example"):
        text = (ROOT / name).read_text(encoding="utf-8")
        assert any(line.startswith("JWT_PUBLIC_KEYS=") for line in text.splitlines()), name
        assert "JWT_SHARED_SECRET" not in text, name
        assert "JWT_PRIVATE_KEY" not in text, name


def test_push_env_copies_the_private_file_with_mode_600():
    text = (ROOT / "deploy" / "push-env.sh").read_text(encoding="utf-8")
    assert "backend/jwt-private.env.demo:sanadi/backend/jwt-private.env" in text
    chmod = [line for line in text.splitlines() if "chmod 600" in line]
    assert chmod and all("jwt-private.env" in line for line in chmod)


def test_ci_has_no_shared_secret():
    assert "JWT_SHARED_SECRET" not in (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
