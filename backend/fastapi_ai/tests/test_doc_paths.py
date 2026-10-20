"""Static guard: every repo path cited in a tracked doc (outside docs/superpowers/) exists."""
import re
import subprocess
from pathlib import Path
from urllib.parse import unquote

REPO = Path(__file__).resolve().parents[3]
SEARCH_ROOTS = ("", "backend", "backend/fastapi_ai", "backend/django_app", "frontend")
# Named on purpose but never present in a CI checkout: gitignored secrets/configs, the venv, a VM path.
ALLOWED_MISSING = frozenset({
    "backend/.env", "backend/.env.demo", "backend/litellm.env", "backend/jwt-private.env",
    "backend/jwt-private.env.demo", "litellm_config.yaml", "backend/litellm_config.yaml",
    "backend/.venv", "sanadi/backend/jwt-private.env",
})

LINK = re.compile(r"\]\(([^)\s]+)\)")
# shortcut: backticked paths with spaces are not extracted; use a Markdown link with %20 if one ever matters.
TICK = re.compile(r"`([^`\s]+)`")
URL = re.compile(r"^[a-z][a-z0-9+.-]*:", re.I)
LINE_SUFFIX = re.compile(r":\d+(-\d+)?$")
EXTENSION = re.compile(r"\.[A-Za-z0-9]+$")


def _skipped(token):
    return not token or URL.match(token) or token.startswith(("/", "#")) or any(c in token for c in "*<>{}")


def doc_files():
    out = subprocess.run(["git", "ls-files", "*.md"], cwd=REPO, capture_output=True, text=True, check=True).stdout
    return [d for d in out.splitlines() if not d.startswith("docs/superpowers/")]


def cited_paths(text):
    found = []
    for m in re.finditer(f"{LINK.pattern}|{TICK.pattern}", text):
        link, tick = m.group(1), m.group(2)
        if link is not None:
            if not _skipped(link):
                found.append(LINE_SUFFIX.sub("", unquote(link.split("#")[0])).removeprefix("./"))
        else:
            tick = LINE_SUFFIX.sub("", tick)
            if "/" in tick and not _skipped(tick) and EXTENSION.search(tick.rsplit("/", 1)[-1]):
                found.append(tick.removeprefix("./"))
    return found


def resolves(path, doc_dir):
    if path in ALLOWED_MISSING:
        return True
    candidates = [path]
    if EXTENSION.search(path):
        candidates.append(EXTENSION.sub(".py", path))  # module notation: core/jobs.enqueue -> core/jobs.py
    bases = [doc_dir] + [REPO / r for r in SEARCH_ROOTS]
    return any((b / c).exists() for b in bases for c in candidates)


def missing_paths():
    misses = []
    for doc in doc_files():
        doc_path = REPO / doc
        for p in cited_paths(doc_path.read_text(encoding="utf-8")):
            if not resolves(p, doc_path.parent):
                misses.append(f"{doc}: {p}")
    return misses


def test_link_anchor_and_line_suffix_dropped():
    text = "[a](backend/ARCHITECTURE.md#7-shared) [b](frontend/proxy.ts:23) [c](frontend/proxy.ts:12-30)"
    assert cited_paths(text) == ["backend/ARCHITECTURE.md", "frontend/proxy.ts", "frontend/proxy.ts"]


def test_percent_twenty_decoded():
    assert cited_paths("[o](OCR%20Architecture.md)") == ["OCR Architecture.md"]


def test_backticked_path_needs_slash_and_extension():
    assert cited_paths("`core/llm.py` `core` `llm.py` `backend/.env`") == ["core/llm.py", "backend/.env"]


def test_backticked_path_line_suffix_dropped():
    assert cited_paths("`core/llm.py:12` `frontend/proxy.ts:12-30`") == ["core/llm.py", "frontend/proxy.ts"]


def test_urls_anchors_absolute_globs_placeholders_skipped():
    text = "[a](https://x.io/a.md) [b](#anchor) `/app/config.yaml` `**/models/x.pt` `docs/<topic>.md` `a/{b}.md`"
    assert cited_paths(text) == []


def test_dot_slash_prefix_normalised():
    assert cited_paths("`./backend/.env`") == ["backend/.env"]
    assert resolves("backend/.env", REPO)


def test_resolution_rules():
    assert resolves("core/llm.py", REPO)  # via backend/fastapi_ai
    assert resolves("users/access.py", REPO)  # via backend/django_app
    assert resolves("core/jobs.enqueue", REPO)  # module notation
    assert not resolves("agent/mcp_server.py", REPO)


def test_doc_files_finds_root_docs_and_skips_history():
    docs = doc_files()
    assert "AGENTS.md" in docs and "backend/ARCHITECTURE.md" in docs
    assert not any(d.startswith("docs/superpowers/") for d in docs)


def test_docs_cite_only_existing_paths():
    assert missing_paths() == []
