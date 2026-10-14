"""Static guard: the FastAPI image must install CPU-only torch (prod VM has no GPU)."""
import re
from pathlib import Path

DOCKERFILE = Path(__file__).resolve().parents[1] / "Dockerfile"


def _install_lines():
    text = DOCKERFILE.read_text(encoding="utf-8").replace("\\n", " ")
    return [ln for ln in text.splitlines() if "uv pip install" in ln]


def test_uv_install_uses_cpu_torch_backend():
    lines = _install_lines()
    assert lines, "no 'uv pip install' line in Dockerfile"
    assert all("--torch-backend cpu" in ln for ln in lines)


def test_no_cuda_index_in_dockerfile():
    text = DOCKERFILE.read_text(encoding="utf-8")
    for url in re.findall(r"--(?:extra-)?index-url[= ]+(\S+)", text):
        assert not re.search(r"cu\d{2,3}|cuda|nvidia", url, re.I), url
