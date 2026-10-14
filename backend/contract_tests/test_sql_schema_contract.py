"""Every raw SQL statement FastAPI sends must plan against the schema Django migrated."""
from __future__ import annotations

import ast
import re

import pytest
from psycopg import ClientCursor

from contract_tests.conftest import FASTAPI_AI, refuse_non_contract_database

# Directories (relative to backend/fastapi_ai) the scan skips, each with the reason.
EXCLUDED_DIRS = {
    ".venv": "third-party code",
    "venv": "third-party code",
    "__pycache__": "bytecode",
    "tests": "test doubles and fixtures, not shipped SQL",
    "tmp": "scratch output (gitignored)",
}

# Non-literal execute() calls that cannot be checked statically: "path:function" -> reason.
DYNAMIC_SQL: dict[str, str] = {}

PARAM = re.compile(r"%(?:\((\w+)\))?s")


def test_contract_refuses_a_non_contract_database():
    with pytest.raises(RuntimeError, match="'sanadi'"):
        refuse_non_contract_database("postgresql://u:p@localhost:5432/sanadi", {})
    with pytest.raises(RuntimeError, match="DATABASE_URL"):
        refuse_non_contract_database(None, {})
    refuse_non_contract_database("postgresql://u:p@localhost:5432/sanadi_contract", {})
    refuse_non_contract_database("postgresql+psycopg://u:p@localhost:5432/sanadi_contract", {})
    refuse_non_contract_database("postgresql://u:p@localhost:5432/anything", {"CI": "1"})


def _literal(node: ast.expr) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value  # implicit concatenation is already folded into one Constant
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        left, right = _literal(node.left), _literal(node.right)
        if left is not None and right is not None:
            return left + right
    return None


def _own_calls(func: ast.AST):
    """Calls inside ``func`` but not inside a nested function (those are visited on their own)."""
    stack = list(ast.iter_child_nodes(func))
    while stack:
        node = stack.pop()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        if isinstance(node, ast.Call):
            yield node
        stack.extend(ast.iter_child_nodes(node))


def scan():
    """Return ([(path, line, sql)], [(path, line, 'path:function')]) for every .execute(...) call."""
    literals, dynamic = [], []
    for file in sorted(FASTAPI_AI.rglob("*.py")):
        rel = file.relative_to(FASTAPI_AI)
        if any(part in EXCLUDED_DIRS for part in rel.parts[:-1]):
            continue
        tree = ast.parse(file.read_text(encoding="utf-8"), filename=str(file))
        scopes = [tree, *(n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)))]
        for scope in scopes:
            name = "<module>" if isinstance(scope, ast.Module) else scope.name
            for call in _own_calls(scope):
                if not (isinstance(call.func, ast.Attribute) and call.func.attr == "execute" and call.args):
                    continue
                sql = _literal(call.args[0])
                if sql is None:
                    dynamic.append((rel.as_posix(), call.lineno, f"{rel.as_posix()}:{name}"))
                else:
                    literals.append((rel.as_posix(), call.lineno, sql))
    return literals, dynamic


def test_every_literal_sql_statement_plans_against_the_migrated_schema(pg_pool):
    literals, _ = scan()
    assert literals, "scan found no SQL; the scanner is broken"
    failures = []
    with pg_pool.connection() as conn:
        for path, line, sql in literals:
            names = [m.group(1) for m in PARAM.finditer(sql.replace("%%", ""))]
            if not names:
                bound = None
            elif names[0] is None:
                bound = [None] * len(names)
            else:
                bound = {name: None for name in names}
            try:
                # Client-side binding inlines NULL, so there is no parameter type inference.
                # EXPLAIN only plans; the statement is never executed, and we always roll back.
                ClientCursor(conn).execute(f"EXPLAIN {sql}", bound)
            except Exception as exc:  # noqa: BLE001 - report every bad statement, not just the first
                failures.append(f"{path}:{line}: {str(exc).splitlines()[0]}\n    {' '.join(sql.split())}")
            finally:
                conn.rollback()
    assert not failures, "SQL no longer matches the Django schema:\n" + "\n".join(failures)


def test_dynamic_sql_is_explicitly_allowlisted():
    _, dynamic = scan()
    found = {key for _, _, key in dynamic}
    unlisted = sorted(found - DYNAMIC_SQL.keys())
    stale = sorted(DYNAMIC_SQL.keys() - found)
    assert not unlisted, f"non-literal execute() calls not in DYNAMIC_SQL: {unlisted}"
    assert not stale, f"DYNAMIC_SQL entries with no matching call: {stale}"


def test_scan_finds_the_known_files():
    literals, _ = scan()
    files = {path for path, _, _ in literals}
    assert {
        "agent/data_access.py",
        "core/patient_access.py",
        "monitoring/services/persistence.py",
        "psychology/repositories.py",
    } <= files
