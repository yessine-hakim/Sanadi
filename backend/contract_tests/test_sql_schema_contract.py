"""Every raw SQL statement FastAPI sends must plan against the schema Django migrated."""
from __future__ import annotations

import ast
import re

from psycopg import ClientCursor

from contract_tests.conftest import FASTAPI_AI

# Directories (relative to backend/fastapi_ai) the scan skips, each with the reason.
EXCLUDED_DIRS = {
    ".venv": "third-party code",
    "venv": "third-party code",
    "__pycache__": "bytecode",
    "tests": "test doubles and fixtures, not shipped SQL",
    "tmp": "scratch output (gitignored)",
}

# Non-literal execute() calls that cannot be checked statically: "path:Class.function" -> reason.
DYNAMIC_SQL: dict[str, str] = {}

PARAM = re.compile(r"%(?:\((\w+)\))?s")


def _literal(node: ast.expr) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value  # implicit concatenation is already folded into one Constant
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        left, right = _literal(node.left), _literal(node.right)
        if left is not None and right is not None:
            return left + right
    return None


def _first_arg(call: ast.Call) -> ast.expr | None:
    if call.args:
        return call.args[0]
    return next((kw.value for kw in call.keywords if kw.arg in ("query", "sql")), None)


def scan_source(source: str, rel: str):
    """Return ([(rel, line, sql)], [(rel, line, 'rel:Class.method')]) for every .execute(...) in ``source``."""
    literals, dynamic = [], []
    scope: list[str] = []

    class Visitor(ast.NodeVisitor):
        def _enter(self, node):
            scope.append(node.name)
            self.generic_visit(node)
            scope.pop()

        visit_ClassDef = visit_FunctionDef = visit_AsyncFunctionDef = _enter

        def visit_Call(self, node):
            if isinstance(node.func, ast.Attribute) and node.func.attr == "execute":
                arg = _first_arg(node)
                sql = None if arg is None else _literal(arg)
                if sql is not None:
                    literals.append((rel, node.lineno, sql))
                else:
                    dynamic.append((rel, node.lineno, f"{rel}:{'.'.join(scope) or '<module>'}"))
            self.generic_visit(node)

    Visitor().visit(ast.parse(source, filename=rel))
    return literals, dynamic


def scan():
    """scan_source over every shipped .py under backend/fastapi_ai."""
    literals, dynamic = [], []
    for file in sorted(FASTAPI_AI.rglob("*.py")):
        rel = file.relative_to(FASTAPI_AI)
        if any(part in EXCLUDED_DIRS for part in rel.parts[:-1]):
            continue
        lit, dyn = scan_source(file.read_text(encoding="utf-8"), rel.as_posix())
        literals += lit
        dynamic += dyn
    return literals, dynamic


def plan_failures(pool, literals) -> list[str]:
    """EXPLAIN each statement in a read-only, rolled-back transaction; one message per failure."""
    failures = []
    with pool.connection() as conn:
        conn.read_only = True  # defense in depth: nothing here may write, even by mistake
        try:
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
        finally:
            conn.read_only = None
    return failures


def dynamic_problems(dynamic, allowlist) -> list[str]:
    found = {key for _, _, key in dynamic}
    problems = [
        f"{key}:{line} is a non-literal execute() not in DYNAMIC_SQL" for _, line, key in dynamic if key not in allowlist
    ]
    problems += [f"DYNAMIC_SQL entry {key!r} has no matching call" for key in sorted(allowlist.keys() - found)]
    return problems


def test_every_literal_sql_statement_plans_against_the_migrated_schema(pg_pool):
    literals, _ = scan()
    assert literals, "scan found no SQL; the scanner is broken"
    failures = plan_failures(pg_pool, literals)
    assert not failures, "SQL no longer matches the Django schema:\n" + "\n".join(failures)


def test_a_statement_with_a_missing_column_is_reported_with_path_and_line(pg_pool):
    source = (
        "def f(cur):\n"
        "    cur.execute(\n"
        "        'SELECT no_such_column FROM users_user WHERE id = %s', (1,))\n"
    )
    literals, dynamic = scan_source(source, "planted.py")
    assert dynamic == []
    failures = plan_failures(pg_pool, literals)
    assert len(failures) == 1 and failures[0].startswith("planted.py:2:") and "no_such_column" in failures[0]


def test_keyword_sql_and_non_literal_executes_are_classified():
    source = (
        "class Repo:\n"
        "    def run(self, cur, table):\n"
        "        cur.execute(sql='SELECT 1')\n"
        "        cur.execute(f'SELECT * FROM {table}')\n"
        "        cur.execute(table)\n"
    )
    literals, dynamic = scan_source(source, "planted.py")
    assert literals == [("planted.py", 3, "SELECT 1")]
    assert dynamic == [("planted.py", 4, "planted.py:Repo.run"), ("planted.py", 5, "planted.py:Repo.run")]
    assert dynamic_problems(dynamic, {}) == [
        "planted.py:Repo.run:4 is a non-literal execute() not in DYNAMIC_SQL",
        "planted.py:Repo.run:5 is a non-literal execute() not in DYNAMIC_SQL",
    ]
    assert dynamic_problems(dynamic, {"planted.py:Repo.run": "why"}) == []
    assert dynamic_problems([], {"gone.py:f": "why"}) == ["DYNAMIC_SQL entry 'gone.py:f' has no matching call"]


def test_dynamic_sql_is_explicitly_allowlisted():
    _, dynamic = scan()
    problems = dynamic_problems(dynamic, DYNAMIC_SQL)
    assert not problems, "\n".join(problems)


def test_scan_finds_the_known_files():
    literals, _ = scan()
    files = {path for path, _, _ in literals}
    assert {
        "agent/data_access.py",
        "core/patient_access.py",
        "monitoring/services/persistence.py",
        "psychology/repositories.py",
    } <= files
