"""No tracked file may name the retired vector database, except dated history."""

import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
WORD = "qd" + "rant"
THIS = Path(__file__).resolve()
DATED = re.compile(r"^docs/superpowers/(specs|plans)/\d{4}-\d{2}-\d{2}-")


def _tracked() -> list[str]:
    if shutil.which("git") is None:
        pytest.skip("git is not available")
    out = subprocess.run(
        ["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, check=True
    ).stdout
    return [p for p in out.decode().split("\0") if p]


def _exempt(rel: str) -> bool:
    return (ROOT / rel).resolve() == THIS or rel.startswith("docs/superpowers/")


def test_no_tracked_file_names_the_retired_vector_db():
    files = _tracked()
    assert len(files) > 100  # a real scan, not an empty or truncated listing
    offenders = []
    for rel in files:
        path = ROOT / rel
        if _exempt(rel) or not path.is_file() or path.stat().st_size > 2_000_000:
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        if WORD in text.lower():
            offenders.append(rel)
    assert not offenders, f"retired vector database named in: {offenders}"


def test_exemption_is_only_dated_history():
    exempt = [p for p in _tracked() if p.startswith("docs/superpowers/")]
    bad = [p for p in exempt if not DATED.match(p)]
    assert not bad, f"undated files under docs/superpowers: {bad}"
