"""Static guard: the lock and the FastAPI image must give CPU-only torch (prod VM has no GPU)."""
import re
import tomllib
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[2]
LOCK = BACKEND / "uv.lock"
DOCKERFILE = BACKEND / "fastapi_ai" / "Dockerfile"

CPU_INDEX = "https://download.pytorch.org/whl/cpu"
CUDA = re.compile(r"cu\d{2,3}|cuda|nvidia", re.I)
INDEX_URL = re.compile(r"--(?:extra-)?index-url(?:=|\s+)(\S+)")
UV_ENV = re.compile(r"\bUV_(?:TORCH_BACKEND|EXTRA_INDEX_URL|INDEX_URL|INDEX)[=\s]+(\S+)")


def _joined(text):
    """Drop comment lines, then fold backslash line continuations (LF or CRLF) into one line."""
    text = "\n".join(ln for ln in text.splitlines() if not ln.lstrip().startswith("#"))
    return re.sub(r"\\\r?\n\s*", " ", text)


def lock_problems(lock):
    problems = []
    packages = lock.get("package", [])
    for pkg in packages:
        name, version = pkg["name"], pkg.get("version", "")
        if name.startswith("nvidia-") or name == "triton":
            problems.append(f"CUDA package in lock: {name}")
        if name in ("torch", "torchvision") and "+cu" in version:
            problems.append(f"CUDA build in lock: {name} {version}")
    cpu = [p for p in packages if p["name"] == "torch" and p.get("source", {}).get("registry") == CPU_INDEX]
    if not cpu:
        problems.append("no torch entry from the PyTorch CPU index")
    for pkg in cpu:
        for marker in pkg.get("resolution-markers", []):
            if "sys_platform == 'linux'" not in marker:
                problems.append(f"CPU-index torch covers more than linux: {marker}")
    return problems


def dockerfile_problems(text):
    joined = _joined(text)
    problems = []
    if "uv sync --frozen" not in joined:
        problems.append("no 'uv sync --frozen'")
    if "pip install" in joined:
        problems.append("uses pip install")
    for url in INDEX_URL.findall(joined) + UV_ENV.findall(joined):
        if CUDA.search(url):
            problems.append(f"CUDA index/backend: {url}")
    return problems


def test_lock_has_no_cuda_packages():
    lock = tomllib.loads(LOCK.read_text(encoding="utf-8"))
    assert [p for p in lock_problems(lock) if "CUDA" in p] == []


def test_linux_torch_comes_from_cpu_index():
    lock = tomllib.loads(LOCK.read_text(encoding="utf-8"))
    assert [p for p in lock_problems(lock) if "CUDA" not in p] == []


def test_dockerfile_installs_frozen_from_lock():
    assert dockerfile_problems(DOCKERFILE.read_text(encoding="utf-8")) == []


def test_pip_install_dockerfile_fails():
    assert dockerfile_problems("RUN uv pip install -r requirements.txt\n")


def test_commented_sync_does_not_count():
    assert dockerfile_problems("# RUN uv sync --frozen\nRUN echo hi\n")


def test_cuda_index_in_dockerfile_fails():
    text = "ENV UV_EXTRA_INDEX_URL=https://download.pytorch.org/whl/cu124\nRUN uv sync --frozen\n"
    assert any("CUDA" in p for p in dockerfile_problems(text))


def test_wrapped_sync_passes():
    assert dockerfile_problems("RUN uv sync --frozen \\\r\n    --no-dev --package x\n") == []


def test_cuda_lock_fails():
    lock = {"package": [{"name": "nvidia-cublas-cu12", "version": "12.1"}]}
    assert any("CUDA" in p for p in lock_problems(lock))


def test_cuda_torch_build_fails():
    lock = {"package": [{"name": "torch", "version": "2.5.0+cu121"}]}
    assert any("CUDA" in p for p in lock_problems(lock))


def test_cpu_torch_not_scoped_to_linux_fails():
    lock = {"package": [{
        "name": "torch", "version": "2.5.0+cpu", "source": {"registry": CPU_INDEX},
        "resolution-markers": ["sys_platform == 'win32'"],
    }]}
    assert lock_problems(lock)
