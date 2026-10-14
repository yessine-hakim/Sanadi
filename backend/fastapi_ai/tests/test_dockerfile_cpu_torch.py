"""Static guard: the FastAPI image must install CPU-only torch (prod VM has no GPU)."""
import re
from pathlib import Path

DOCKERFILE = Path(__file__).resolve().parents[1] / "Dockerfile"

CUDA = re.compile(r"cu\d{2,3}|cuda|nvidia", re.I)
CPU_FLAG = re.compile(r"--torch-backend(?:=|\s+)cpu\b")
INDEX_URL = re.compile(r"--(?:extra-)?index-url(?:=|\s+)(\S+)")
UV_ENV = re.compile(r"\bUV_(?:TORCH_BACKEND|EXTRA_INDEX_URL|INDEX_URL|INDEX)[=\s]+(\S+)")


def _joined(text):
    """Drop comment lines, then fold backslash line continuations (LF or CRLF) into one line."""
    text = "\n".join(ln for ln in text.splitlines() if not ln.lstrip().startswith("#"))
    return re.sub(r"\\\r?\n\s*", " ", text)


def cpu_torch_problems(text):
    joined = _joined(text)
    installs = [ln for ln in joined.splitlines() if "uv pip install" in ln]
    problems = []
    if not installs:
        problems.append("no 'uv pip install' line")
    problems += [f"missing --torch-backend cpu: {ln}" for ln in installs if not CPU_FLAG.search(ln)]
    for url in INDEX_URL.findall(joined) + UV_ENV.findall(joined):
        if CUDA.search(url):
            problems.append(f"CUDA index/backend: {url}")
    return problems


def test_dockerfile_installs_cpu_only_torch():
    assert cpu_torch_problems(DOCKERFILE.read_text(encoding="utf-8")) == []


def test_wrapped_install_with_flag_on_continuation_passes():
    text = "RUN uv pip install --system \\\n    --torch-backend cpu \\\n    -r requirements.txt\n"
    assert cpu_torch_problems(text) == []


def test_flag_equals_form_passes_and_cpux_fails():
    assert cpu_torch_problems("RUN uv pip install --torch-backend=cpu -r r.txt\n") == []
    assert cpu_torch_problems("RUN uv pip install --torch-backend cpux -r r.txt\n")


def test_wrapped_cuda_extra_index_url_fails():
    text = (
        "RUN uv pip install --torch-backend cpu \\\n"
        "    --extra-index-url \\\n"
        "    https://download.pytorch.org/whl/cu121 -r r.txt\n"
    )
    assert any("CUDA" in p for p in cpu_torch_problems(text))


def test_no_install_line_fails():
    assert cpu_torch_problems("FROM python:3.12-slim\nRUN echo hi\n")


def test_crlf_line_endings_pass():
    text = "RUN uv pip install --system \\\r\n    --torch-backend cpu \\\r\n    -r r.txt\r\n"
    assert cpu_torch_problems(text) == []


def test_commented_install_line_does_not_count():
    text = "# RUN uv pip install --torch-backend cpu -r r.txt\nRUN uv pip install -r r.txt\n"
    assert cpu_torch_problems(text)
    assert cpu_torch_problems("# RUN uv pip install --torch-backend cpu -r r.txt\n")


def test_uv_env_pointing_at_cuda_fails():
    base = "RUN uv pip install --torch-backend cpu -r r.txt\n"
    assert cpu_torch_problems("ENV UV_TORCH_BACKEND=cu121\n" + base)
    assert cpu_torch_problems("ENV UV_EXTRA_INDEX_URL=https://download.pytorch.org/whl/cu124\n" + base)
    assert cpu_torch_problems("ENV UV_TORCH_BACKEND=cpu\n" + base) == []
