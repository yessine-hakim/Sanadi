from pathlib import Path

import yaml

from core.config import settings

ROOT = Path(__file__).resolve().parents[3]
COMPOSE_FILES = ["docker-compose.yml", "docker-compose.prod.yml"]


def _example() -> dict:
    return yaml.safe_load((ROOT / "litellm_config.yaml.example").read_text(encoding="utf-8"))


def test_example_defines_every_alias_the_code_uses():
    names = {m["model_name"] for m in _example()["model_list"]}
    needed = {
        settings.llm_model_small,
        settings.llm_model_large,
        settings.llm_model_embedding,
        settings.llm_model_transcribe,
        "sanadi-groq",
    }
    assert needed <= names


def test_example_has_no_literal_credentials():
    cfg = _example()
    blocks = [m["litellm_params"] for m in cfg["model_list"]] + [cfg["general_settings"]]
    found = [b[k] for b in blocks for k in ("api_key", "master_key") if k in b]
    assert found
    assert all(str(v).startswith("os.environ/") for v in found)


def test_live_config_is_gitignored():
    lines = (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
    assert "litellm_config.yaml" in [line.strip() for line in lines]


def test_compose_files_define_a_pinned_litellm_service():
    for name in COMPOSE_FILES:
        services = yaml.safe_load((ROOT / name).read_text(encoding="utf-8"))["services"]
        image = services["litellm"]["image"]
        assert "litellm" in image
        assert ":" in image.rsplit("/", 1)[-1], f"{name}: litellm image has no tag"
        assert image.rsplit(":", 1)[-1] not in ("latest", "main"), f"{name}: litellm tag not pinned"
        for svc in ("django_app", "fastapi_ai"):
            assert services[svc]["environment"]["LLM_BASE_URL"] == "http://litellm:4000/v1"


def test_prod_litellm_is_not_published_and_both_apps_wait_for_it():
    services = yaml.safe_load((ROOT / "docker-compose.prod.yml").read_text(encoding="utf-8"))["services"]
    assert "ports" not in services["litellm"]
    for svc in ("django_app", "fastapi_ai"):
        assert "litellm" in services[svc]["depends_on"], f"{svc} does not depend on litellm"
