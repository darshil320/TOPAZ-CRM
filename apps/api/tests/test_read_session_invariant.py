"""A route on `get_api_read_session` must never write.

That session is AUTOCOMMIT (database.get_api_read_session): every statement commits the
moment it runs and there is no rollback. It exists because BEGIN + COMMIT/ROLLBACK cost
two extra ~130ms round trips around a request that only reads. The price is that a write
slipped into one of these routes would be committed with no transaction around it — and
could be half-applied if a later statement failed.

This is a static guard, not a runtime one: it reads the route source and refuses any
handler on the read session that commits, adds/deletes ORM rows, enqueues a task,
contains write SQL, or calls a repository/service function that does. Moving such a
route back to `get_api_session` is always the fix.
"""
import ast
import re
from pathlib import Path

SRC = Path(__file__).resolve().parent.parent / "src"
WRITE_SQL = re.compile(r"\b(INSERT\s+INTO|UPDATE\s+\w+\s+SET|DELETE\s+FROM)\b", re.IGNORECASE)
# ORM/connection writes are flagged on session-like receivers only: a bare `.add(` also
# matches `some_set.add(x)`, and a guard that cries wolf gets deleted.
WRITE_CALLS = re.compile(
    r"\b(?:session|sess|conn|connection|db)\.(?:commit|add|add_all|delete|flush|merge)\("
    r"|\.(?:delay|apply_async)\("
)


def _functions(source: str):
    tree = ast.parse(source)
    lines = source.splitlines()
    for node in ast.walk(tree):
        if isinstance(node, (ast.AsyncFunctionDef, ast.FunctionDef)):
            yield node, "\n".join(lines[node.lineno - 1 : node.end_lineno])


def _writer_function_names() -> set[str]:
    """Names of repository/service functions that contain write SQL or ORM writes."""
    names: set[str] = set()
    for directory in ("repositories", "services"):
        for path in (SRC / directory).glob("*.py"):
            for node, body in _functions(path.read_text()):
                if WRITE_SQL.search(body) or WRITE_CALLS.search(body):
                    names.add(node.name)
    return names


def violations_in(source: str, writers: set[str]) -> list[str]:
    """Reasons each read-session handler in `source` is not read-only."""
    problems: list[str] = []
    for node, body in _functions(source):
        if "get_api_read_session" not in body:
            continue
        if WRITE_SQL.search(body):
            problems.append(f"{node.name}: contains write SQL")
        if WRITE_CALLS.search(body):
            problems.append(f"{node.name}: commits, adds/deletes rows or enqueues a task")
        called = {
            n.func.attr if isinstance(n.func, ast.Attribute) else getattr(n.func, "id", None)
            for n in ast.walk(node)
            if isinstance(n, ast.Call)
        }
        for name in sorted(called & writers):
            problems.append(f"{node.name}: calls {name}(), which writes")
    return problems


def test_scanner_flags_a_commit_in_a_read_route():
    bad = (
        "async def handler():\n"
        "    async with get_api_read_session() as session:\n"
        "        await session.commit()\n"
    )
    assert violations_in(bad, set())


def test_scanner_flags_write_sql_and_known_writer_calls():
    sql = (
        "async def h():\n"
        "    async with get_api_read_session() as s:\n"
        "        await s.execute(text('UPDATE leads SET x = 1'))\n"
    )
    call = (
        "async def h():\n"
        "    async with get_api_read_session() as s:\n"
        "        await repo.mark_seen(s)\n"
    )
    assert violations_in(sql, set())
    assert violations_in(call, {"mark_seen"})


def test_scanner_ignores_set_add_and_dict_delete_on_plain_variables():
    ok = (
        "async def h():\n"
        "    async with get_api_read_session() as s:\n"
        "        seen = set()\n"
        "        seen.add('x')\n"
        "        return await repo.get_thing(s)\n"
    )
    assert violations_in(ok, set()) == []


def test_scanner_accepts_a_pure_read():
    ok = (
        "async def h():\n"
        "    async with get_api_read_session() as s:\n"
        "        return await repo.get_thing(s)\n"
    )
    assert violations_in(ok, {"mark_seen"}) == []


def test_every_route_on_the_read_session_is_read_only():
    writers = _writer_function_names()
    problems: list[str] = []
    checked = 0
    for path in sorted((SRC / "api").glob("*.py")):
        source = path.read_text()
        if "get_api_read_session" not in source:
            continue
        checked += 1
        problems += [f"{path.name}: {p}" for p in violations_in(source, writers)]
    assert checked > 0, "no route uses get_api_read_session — did the rename slip?"
    assert problems == [], "write inside an AUTOCOMMIT read route:\n" + "\n".join(problems)
