"""Guard: the LightGBM tabular diabetes model is retired (the ADA category is decided in Django)."""
import re
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
THIS_FILE = "backend/fastapi_ai/tests/test_no_tabular_model.py"
RETIRED = re.compile(r"TabularPredictor|TABULAR_MODEL_PATH|TABULAR_FEATURES_PATH|late_fusion_robust")


def find_retired_terms(tracked, root) -> list[str]:
    bad = []
    for rel in tracked:
        if not rel.startswith("backend/fastapi_ai/") or rel == THIS_FILE:
            continue
        path = root / rel
        if not path.is_file():  # tracked but deleted in the working tree
            continue
        data = path.read_bytes()
        if b"\0" in data:  # binary
            continue
        for n, line in enumerate(data.decode("utf-8", errors="ignore").splitlines(), 1):
            if RETIRED.search(line):
                bad.append(f"{rel}:{n}: {line.strip()}")
    return bad


def test_tabular_model_stays_removed():
    try:
        tracked = subprocess.run(
            ["git", "ls-files"], cwd=REPO, capture_output=True, text=True, check=True, encoding="utf-8"
        ).stdout.splitlines()
    except (OSError, subprocess.CalledProcessError):
        pytest.skip("needs a git checkout (git ls-files)")
    assert find_retired_terms(tracked, REPO) == []


def test_dead_fusion_package_and_lightgbm_stay_removed():
    try:
        tracked = subprocess.run(
            ["git", "ls-files"], cwd=REPO, capture_output=True, text=True, check=True, encoding="utf-8"
        ).stdout.splitlines()
    except (OSError, subprocess.CalledProcessError):
        pytest.skip("needs a git checkout (git ls-files)")
    assert [t for t in tracked if "monitoring/fusion_v11/" in t] == []
    assert "lightgbm" not in (REPO / "backend/fastapi_ai/pyproject.toml").read_text(encoding="utf-8")


def test_scan_flags_a_planted_term(tmp_path):
    (tmp_path / "backend" / "fastapi_ai").mkdir(parents=True)
    (tmp_path / "backend" / "fastapi_ai" / "bad.py").write_text("x = TabularPredictor()\n")
    (tmp_path / "docs.md").write_text("TabularPredictor\n")  # outside backend/fastapi_ai
    assert find_retired_terms(["backend/fastapi_ai/bad.py", "docs.md"], tmp_path) == [
        "backend/fastapi_ai/bad.py:1: x = TabularPredictor()"
    ]
