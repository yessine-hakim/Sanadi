"""Blocking model/DB/HTTP work must never run on the event loop.

An ``async def`` route that calls torch inference, sync psycopg, ``requests`` or OpenCV
directly freezes every other request (health checks, the emotion WebSocket) until it
returns. Such routes are plain ``def`` (FastAPI runs them in its threadpool) or offload
with ``asyncio.to_thread``.
"""
import ast
import asyncio
import time
from pathlib import Path
from types import SimpleNamespace

import dotenv
import httpx

from core.security import get_current_claims

# main.py loads backend/.env at import; no-op it so real keys do not leak into other tests' environment.
_real_load_dotenv = dotenv.load_dotenv
dotenv.load_dotenv = lambda *a, **k: False
try:
    import main  # noqa: E402
    from screening import router as screening_router  # noqa: E402
finally:
    dotenv.load_dotenv = _real_load_dotenv

ROOT = Path(__file__).resolve().parent.parent
HTTP_VERBS = {"get", "post", "put", "delete", "patch"}
OFFLOADERS = {"to_thread", "run_in_threadpool", "run_in_executor"}
BLOCKING_FUNCS = {
    "record_screening_and_refresh", "merge_screening_metadata_only", "predict", "infer",
    "optimize_image_for_ocr", "run_structured_extract", "run_vision_extract",
    "assert_patient_access", "_doctor_linked_to_patient", "_caregiver_linked_to_patient",  # sync psycopg
}
BLOCKING_ROOTS = {"cv2", "data_access"}  # every call on these is sync I/O or CPU
BLOCKING_DOTTED = {"cooldown.read_last_run", "cooldown.try_claim_run", "cooldown.record_run"}  # sync psycopg

# "module:function": one-line reason it may call blocking-looking code on the loop.
ALLOWED: dict[str, str] = {}


def _is_route(node: ast.AsyncFunctionDef) -> bool:
    return any(
        isinstance(d, ast.Call) and isinstance(d.func, ast.Attribute) and d.func.attr in HTTP_VERBS
        for d in node.decorator_list
    )


def _root_name(node: ast.expr) -> str | None:
    while isinstance(node, ast.Attribute):
        node = node.value
    return node.id if isinstance(node, ast.Name) else None


def _blocking_call(call: ast.Call) -> str | None:
    func = call.func
    if isinstance(func, ast.Name):
        return func.id if func.id in BLOCKING_FUNCS else None
    if not isinstance(func, ast.Attribute):
        return None
    root, attr = _root_name(func), func.attr
    if root in BLOCKING_ROOTS or f"{root}.{attr}" in BLOCKING_DOTTED or (root or "").endswith("service"):
        return f"{root}.{attr}"
    if root in {"requests", "time"} and attr in HTTP_VERBS | {"sleep", "request"}:
        return f"{root}.{attr}"
    if root == "pool" and attr == "connection":
        return "pool.connection"
    return attr if attr in {"predict", "infer"} else None


def _offending_calls(fn: ast.AsyncFunctionDef) -> list[str]:
    found: list[str] = []

    def walk(node: ast.AST) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
                continue  # nested defs run elsewhere (e.g. as the to_thread target)
            if isinstance(child, ast.Call):
                name = child.func.attr if isinstance(child.func, ast.Attribute) else getattr(child.func, "id", "")
                if name in OFFLOADERS:
                    continue  # its arguments run in a worker thread
                hit = _blocking_call(child)
                if hit:
                    found.append(hit)
            walk(child)

    walk(fn)
    return found


def _scan_source(source: str) -> list[str]:
    """Same per-function scan the route test runs, over a planted source string (async defs only)."""
    return [
        call
        for node in ast.walk(ast.parse(source))
        if isinstance(node, ast.AsyncFunctionDef)
        for call in _offending_calls(node)
    ]


def test_scanner_reports_planted_blocking_call_in_async_def():
    assert _scan_source('async def r():\n    service.predict(b"")\n') == ["service.predict"]


def test_scanner_reports_bare_assert_patient_access_but_not_the_to_thread_form():
    bare = "async def r():\n    assert_patient_access(c, 1)\n"
    offloaded = "async def r():\n    await asyncio.to_thread(assert_patient_access, c, 1)\n"
    assert _scan_source(bare) == ["assert_patient_access"]
    assert _scan_source(offloaded) == []


def test_scanner_ignores_offloaded_and_plain_def_calls():
    offloaded = 'async def r():\n    await asyncio.to_thread(service.predict, b"")\n'
    plain = 'def r():\n    service.predict(b"")\n'
    assert _scan_source(offloaded) == []
    assert _scan_source(plain) == []


def test_async_routes_do_not_call_blocking_code():
    files = {*ROOT.glob("*/*router*.py"), ROOT / "agent" / "orchestrator.py", ROOT / "extraction/services/orchestrator.py"}
    offenders = []
    for path in sorted(files):
        module = path.relative_to(ROOT).with_suffix("").as_posix().replace("/", ".")
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not isinstance(node, ast.AsyncFunctionDef):
                continue
            # Routers: only route handlers. Orchestrators: every coroutine (they run on the loop too).
            if "router" in path.name and not _is_route(node):
                continue
            key = f"{module}:{node.name}"
            if key in ALLOWED:
                continue
            calls = _offending_calls(node)
            if calls:
                offenders.append(f"{key} calls {sorted(set(calls))}")
    assert not offenders, "blocking code on the event loop: " + "; ".join(offenders)


def test_health_answers_during_a_slow_inference(monkeypatch):
    entered: list[float] = []

    def slow_predict(_raw):
        entered.append(time.perf_counter())
        time.sleep(0.5)  # stands in for CPU-bound torch inference
        return SimpleNamespace(
            logit=0.1, probability=0.6, prediction_index=1, prediction_label="diabetic",
            threshold_used=0.5, model_name="stub", model_version="0",
        )

    monkeypatch.setattr(screening_router._tongue_service, "predict", slow_predict)
    monkeypatch.setattr(screening_router, "record_screening_and_refresh", lambda **_kw: None)
    main.app.dependency_overrides[get_current_claims] = lambda: {"role": "patient", "user_id": 3}

    async def scenario():
        transport = httpx.ASGITransport(app=main.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            infer = asyncio.create_task(
                client.post("/screening/tongue/infer", files={"image": ("t.png", b"x", "image/png")})
            )
            while not entered:  # wait until the stub is running
                await asyncio.sleep(0.005)
            await asyncio.sleep(0.05)
            # Measured from when the probe was due: a blocked loop delays the probe itself,
            # so the stall is counted instead of hidden.
            due = entered[0] + 0.05
            health = await client.get("/health")
            elapsed = time.perf_counter() - due
            return health, elapsed, await infer

    try:
        health, elapsed, infer = asyncio.run(scenario())
    finally:
        main.app.dependency_overrides.pop(get_current_claims, None)

    assert infer.status_code == 200
    assert health.status_code == 200
    assert elapsed < 0.2, f"/health took {elapsed:.2f}s: the event loop was blocked"
