from pathlib import Path

import yaml

from core.config import settings

ROOT = Path(__file__).resolve().parents[3]
COMPOSE_FILES = ["docker-compose.yml", "docker-compose.demo.yml"]


def _example() -> dict:
    return yaml.safe_load((ROOT / "backend" / "litellm_config.yaml.example").read_text(encoding="utf-8"))


def test_example_defines_every_alias_the_code_uses():
    names = {m["model_name"] for m in _example()["model_list"]}
    needed = {
        settings.llm_model_small,
        settings.llm_model_large,
        settings.llm_model_embedding,
        settings.llm_model_transcribe,
        settings.llm_model_speech,
    }
    assert names == needed


def test_transcribe_alias_routes_to_gemini_with_its_own_key():
    entry = next(m for m in _example()["model_list"] if m["model_name"] == settings.llm_model_transcribe)
    assert entry["litellm_params"] == {
        "model": "gemini/gemini-3.5-transcribe",
        "api_key": "os.environ/GEMINI_API_KEY",
    }


def test_speech_alias_routes_to_gemini_tts():
    entry = next(m for m in _example()["model_list"] if m["model_name"] == settings.llm_model_speech)
    assert entry["litellm_params"] == {
        "model": "gemini/gemini-3.8-flash-tts",
        "api_key": "os.environ/GEMINI_API_KEY",
    }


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
        assert services["fastapi_ai"]["environment"]["LLM_BASE_URL"] == "http://litellm:4000/v1"
        assert "LLM_BASE_URL" not in services["django_app"]["environment"]


def test_prod_litellm_is_not_published_and_only_fastapi_waits_for_it():
    services = yaml.safe_load((ROOT / "docker-compose.demo.yml").read_text(encoding="utf-8"))["services"]
    assert "ports" not in services["litellm"]
    assert "litellm" in services["fastapi_ai"]["depends_on"]
    assert "litellm" not in services["django_app"]["depends_on"]


def _litellm(name: str) -> dict:
    return yaml.safe_load((ROOT / name).read_text(encoding="utf-8"))["services"]["litellm"]


def test_litellm_uses_its_own_env_file_not_the_app_env():
    for name in COMPOSE_FILES:
        env_file = _litellm(name)["env_file"]
        assert env_file in ("./backend/litellm.env", ["./backend/litellm.env"]), f"{name}: {env_file}"


def test_litellm_env_example_holds_only_proxy_vars():
    keys = {
        line.split("=", 1)[0].strip()
        for line in (ROOT / "backend" / "litellm.env.example").read_text(encoding="utf-8").splitlines()
        if "=" in line and not line.lstrip().startswith("#")
    }
    assert {"LITELLM_MASTER_KEY", "AZURE_OPENAI_ENDPOINT", "AZURE_OPENAI_API_KEY", "GEMINI_API_KEY"} <= keys
    assert not any(k == "DATABASE_URL" or k.startswith(("DJANGO", "JWT", "INTERNAL")) for k in keys)


def test_app_env_example_holds_no_provider_keys():
    text = (ROOT / "backend" / ".env.example").read_text(encoding="utf-8")
    for key in ("AZURE_OPENAI_ENDPOINT", "AZURE_OPENAI_API_KEY", "AZURE_OPENAI_API_VERSION", "LITELLM_MASTER_KEY", "GEMINI_API_KEY"):
        assert not any(line.startswith(key + "=") for line in text.splitlines()), key


def test_live_litellm_env_is_gitignored():
    lines = (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
    assert "backend/litellm.env" in [line.strip() for line in lines]


def test_litellm_config_mount_is_read_only():
    for name in COMPOSE_FILES:
        mounts = [v for v in _litellm(name)["volumes"] if "litellm_config.yaml" in v]
        assert mounts and all(v.endswith(":ro") for v in mounts), name


def test_dev_litellm_port_is_loopback_only():
    ports = _litellm("docker-compose.yml")["ports"]
    assert ports == ["127.0.0.1:4000:4000"]
