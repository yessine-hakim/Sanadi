"""Guard: model SDKs / endpoints live only in core/llm.py (the AI gateway)."""
import ast
import re
import subprocess
from pathlib import Path

import pytest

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


# --- Hygiene: removed features (kids, Tesseract, ElevenLabs, Groq naming) must not creep back ---
REPO = BACKEND.parent
REMOVED = re.compile(
    "|".join(
        re.escape(t)
        for t in (
            "kids", "tesseract", "local_ocr", "ocr_language", "pocket", "elevenlabs", "eleven_", "xi-api",
            "psychology_tts", "synthesizePsychologyVoice",
        )
    ),
    re.IGNORECASE,
)
GROQ = re.compile("groq", re.IGNORECASE)
SCAN_ROOTS = ("backend/", "frontend/", ".github/")
SCAN_ROOT_FILES = ("README.md", "Makefile", "Caddyfile")  # backend/litellm_config.yaml.example is under SCAN_ROOTS
SKIP_PARTS = {"node_modules", ".next", "public"}
SKIP_NAMES = {"pnpm-lock.yaml", "package-lock.json", "yarn.lock", "poetry.lock"}
# Paths allowed to spell the terms (posix, relative to the repo root).
HYGIENE_EXEMPT = {
    "backend/fastapi_ai/tests/test_no_direct_model_calls.py",  # this file spells the terms
    "backend/django_app/users/migrations/0008_drop_kids_artifacts.py",  # drops the kids_kids* tables
    "backend/django_app/users/tests/test_drop_kids_artifacts.py",
    "backend/django_app/users/migrations/0009_glycemic_profile_fields.py",  # depends on the migration that dropped the kids tables
}
GROQ_EXEMPT = {  # the legacy NUTRITION_YOLO_BACKEND=groq_only alias and its test
    "backend/fastapi_ai/nutrition/pipeline_nutrition.py",
    "backend/fastapi_ai/tests/test_nutrition_gateway.py",
}


def _in_scope(rel: str) -> bool:
    name = rel.rsplit("/", 1)[-1]
    if rel in HYGIENE_EXEMPT or name in SKIP_NAMES or SKIP_PARTS & set(rel.split("/")):
        return False
    return rel.startswith(SCAN_ROOTS) or rel in SCAN_ROOT_FILES or (
        "/" not in rel and name.startswith("docker-compose") and name.endswith(".yml")
    )


def find_removed_terms(rels, base) -> list[str]:
    bad = []
    for rel in filter(_in_scope, rels):
        path = base / rel
        if not path.exists():  # tracked but deleted in the working tree
            continue
        data = path.read_bytes()
        if b"\0" in data:  # binary
            continue
        patterns = [REMOVED] if rel in GROQ_EXEMPT else [REMOVED, GROQ]
        for n, line in enumerate(data.decode("utf-8", errors="ignore").splitlines(), 1):
            if any(p.search(line) for p in patterns):
                bad.append(f"{rel}:{n}: {line.strip()}")
    return bad


def test_removed_features_stay_removed():
    try:
        tracked = subprocess.run(
            ["git", "ls-files"], cwd=REPO, capture_output=True, text=True, check=True, encoding="utf-8"
        ).stdout.splitlines()
    except (OSError, subprocess.CalledProcessError):
        pytest.skip("needs a git checkout (git ls-files)")
    assert find_removed_terms(tracked, REPO) == []


def test_hygiene_scan_flags_a_planted_term(tmp_path):
    (tmp_path / "backend").mkdir()
    (tmp_path / "backend" / "bad.py").write_text("import pytesseract\n")
    (tmp_path / "backend" / "groq.py").write_text("x = 1\n# Groq\n")
    (tmp_path / "README.md").write_text("see ElevenLabs\n")
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "ok.md").write_text("kids\n")  # outside the scan scope
    rels = ["backend/bad.py", "backend/groq.py", "README.md", "docs/ok.md"]
    assert find_removed_terms(rels, tmp_path) == [
        "backend/bad.py:1: import pytesseract",
        "backend/groq.py:2: # Groq",
        "README.md:1: see ElevenLabs",
    ]


def test_hygiene_scan_skips_a_tracked_file_deleted_in_the_working_tree(tmp_path):
    (tmp_path / "backend").mkdir()
    (tmp_path / "backend" / "ok.py").write_text("kids\n")
    assert find_removed_terms(["backend/gone.py", "backend/ok.py"], tmp_path) == ["backend/ok.py:1: kids"]


# --- Environment variables must beat .env: load_dotenv(..., override=True) is forbidden ---
THIS_FILE = Path(__file__).resolve()  # spells the term in the planted-case test below


def find_dotenv_overrides(root: Path, skip: Path | None = None) -> list[str]:
    bad = []
    for path in root.rglob("*.py"):
        if SKIP_DIRS & set(path.relative_to(root).parts) or path.resolve() == skip:
            continue
        try:
            tree = ast.parse(path.read_text(encoding="utf-8", errors="ignore"))
        except SyntaxError:
            continue
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            name = getattr(node.func, "id", None) or getattr(node.func, "attr", None)
            if name == "load_dotenv" and any(
                k.arg == "override" and not (isinstance(k.value, ast.Constant) and k.value.value is False)
                for k in node.keywords
            ):
                bad.append(f"{path.relative_to(root).as_posix()}:{node.lineno}")
    return bad


def test_no_load_dotenv_override_true():
    assert find_dotenv_overrides(BACKEND, skip=THIS_FILE) == []


def test_dotenv_override_scan_flags_a_planted_call(tmp_path):
    (tmp_path / "bad.py").write_text("from dotenv import load_dotenv\nload_dotenv(\n    '.env',\n    override=True,\n)\n")
    (tmp_path / "ok.py").write_text("import dotenv\ndotenv.load_dotenv('.env', override=False)\ndotenv.load_dotenv('.env')\n")
    assert find_dotenv_overrides(tmp_path) == ["bad.py:2"]
