import subprocess
from pathlib import Path

_REPO = Path(__file__).resolve().parents[3]
# The rename plan has to spell the old name to describe the rename.
_OLD = "glu" + "nova"  # split so this file does not match itself
_ALLOWED = "docs/superpowers/plans/2026-10-13-review-hardening.md"


def _git(*args: str) -> list[str]:
    out = subprocess.run(["git", *args], cwd=_REPO, capture_output=True, text=True, encoding="utf-8")
    return [line for line in out.stdout.splitlines() if line]


def test_old_project_name_is_gone_from_file_contents():
    hits = _git("grep", "-Iil", _OLD, "--", ".", f":!{_ALLOWED}")
    assert hits == [], f"old project name still in: {hits}"


def test_old_project_name_is_gone_from_file_names():
    hits = [path for path in _git("ls-files") if _OLD in path.lower()]
    assert hits == [], f"old project name still in file names: {hits}"
