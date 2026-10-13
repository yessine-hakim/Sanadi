"""Guard: model SDKs / endpoints live only in core/llm.py (the AI gateway)."""
import re
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[2]
ROOTS = [BACKEND / "fastapi_ai", BACKEND / "django_app"]
SKIP_DIRS = {".venv", "__pycache__", "node_modules", "tmp"}
# Limit: textual scan only; dynamic imports (importlib / __import__) are not caught.
FORBIDDEN = re.compile(r"\b(import groq|from groq|import openai|from openai)\b|api\.groq\.com|chat/completions")
# Azure config names are forbidden everywhere except tests (evaluation/scripts included): Azure lives only in the proxy config.
AZURE = re.compile(r"azure_openai|AZURE_OPENAI|AzureOpenAI|AzureChatOpenAI")

# (path substring, reason) - matched against the posix-style path relative to backend/.
ALLOWLIST = [
    ("fastapi_ai/core/llm.py", "the gateway itself"),
    ("django_app/kids/views.py", "talks to the LiteLLM proxy over HTTP"),
    ("/evaluation/", "offline evaluation harness"),
    ("/scripts/", "one-off developer scripts"),
    ("/tests/", "tests may mock/reference SDKs"),
]


def _is_test(rel: str) -> bool:
    return rel.rsplit("/", 1)[-1].startswith("test_") or "/tests/" in rel


def _allowed(rel: str) -> bool:
    return _is_test(rel) or any(part in rel for part, _ in ALLOWLIST)


def find_violations(roots, base) -> list[str]:
    bad = []
    for root in roots:
        for path in root.rglob("*.py"):
            if SKIP_DIRS & set(path.relative_to(root).parts):  # below the scan root only
                continue
            rel = path.relative_to(base).as_posix()
            if _is_test(rel):
                continue
            patterns = [AZURE] if _allowed(rel) else [FORBIDDEN, AZURE]
            for n, line in enumerate(path.read_text(encoding="utf-8", errors="ignore").splitlines(), 1):
                if not line.lstrip().startswith("#") and any(p.search(line) for p in patterns):
                    bad.append(f"{rel}:{n}: {line.strip()}")
    return bad


def test_no_model_sdk_or_endpoint_outside_gateway():
    assert find_violations(ROOTS, BACKEND) == []


def test_guard_flags_a_direct_groq_import(tmp_path):
    (tmp_path / "svc").mkdir()
    (tmp_path / "svc" / "bad.py").write_text("import groq\n")
    assert find_violations([tmp_path], tmp_path) == ["svc/bad.py:1: import groq"]


def test_skip_dirs_apply_only_below_the_scan_root(tmp_path):
    root = tmp_path / "tmp" / "scan_root"  # "tmp" ABOVE the root must not skip files
    (root / "tmp").mkdir(parents=True)
    (root / "bad.py").write_text("import groq\n")
    (root / "tmp" / "ignored.py").write_text("import groq\n")  # skip dir BELOW the root
    assert find_violations([root], root) == ["bad.py:1: import groq"]


def test_guard_flags_an_azure_reference(tmp_path):
    (tmp_path / "svc").mkdir()
    (tmp_path / "svc" / "bad.py").write_text("AZURE_OPENAI_ENDPOINT\n")
    assert find_violations([tmp_path], tmp_path) == ["svc/bad.py:1: AZURE_OPENAI_ENDPOINT"]
