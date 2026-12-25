# SPDX-License-Identifier: Apache-2.0
"""Every deletion of a membership goes through `services.memberships.after_membership_ended`.

A membership that ends takes with it the person's agents (handed over), their shares, their loan, their space
(frozen), their API tokens (deleted) and their work items (released). Each path that ended one used to list
those steps itself, and the lists drifted: an identity provider's sign-in did not hand the agents over. This
test reads every module of the product and fails on a function that deletes a `Membership` row without calling
`after_membership_ended`.

What it finds: `delete(Membership)` (and its table form), a raw `DELETE FROM memberships`, and
`session.delete(row)` in a function that reads `Membership`, since the row's type is not in the syntax. What
it lets through: the functions of `ALLOWED`, each with the reason it is not an ending.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SOURCES = (
    *sorted((ROOT / "apps").glob("*/src")),
    *sorted((ROOT / "packages").glob("*/src")),
    *sorted((ROOT / "plugins").glob("*/src")),
)
SKIPPED = ("migrations",)
RAW = re.compile(r"\bdelete\s+from\s+(?:public\.)?\"?memberships\"?\b", re.IGNORECASE)
CALLED = "after_membership_ended"
#: What a `delete(...)` statement is called on: nothing (`from sqlalchemy import delete`) or the module.
STATEMENT_OWNERS = frozenset({None, "sa", "sqlalchemy"})
#: `path:function` -> why deleting a membership there is not a person leaving.
ALLOWED: dict[str, str] = {
    "apps/api/src/tranibor_api/services/user_admin.py:_merge_memberships": (
        "a merge moves the source account's memberships to the target, who stays a member (ADR 0325)"
    ),
}


def _named(node: ast.AST) -> str | None:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return _named(node.value) if node.attr == "__table__" else node.attr
    return None


def _called(node: ast.Call) -> str | None:
    return node.func.id if isinstance(node.func, ast.Name) else getattr(node.func, "attr", None)


def endings(source: str) -> list[tuple[str, int, bool]]:
    """`(function, line, calls after_membership_ended)` for every function that deletes a membership."""
    found: list[tuple[str, int, bool]] = []
    for function in ast.walk(ast.parse(source)):
        if not isinstance(function, ast.FunctionDef | ast.AsyncFunctionDef):
            continue
        nodes = list(ast.walk(function))
        reads_membership = any(isinstance(n, ast.Name) and n.id == "Membership" for n in nodes)
        deletes = None
        for node in nodes:
            if isinstance(node, ast.Call) and _called(node) == "delete" and node.args:
                owner = _named(node.func.value) if isinstance(node.func, ast.Attribute) else None
                # `delete(Membership)`, `sa.delete(Membership)`: a statement; `session.delete(row)`: a row.
                if owner in STATEMENT_OWNERS and _named(node.args[0]) == "Membership":
                    deletes = node.lineno
                elif owner == "session" and reads_membership:
                    deletes = deletes or node.lineno
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and RAW.search(node.value):
                deletes = deletes or node.lineno
        if deletes is None:
            continue
        calls = any(isinstance(n, ast.Call) and _called(n) == CALLED for n in nodes)
        found.append((function.name, deletes, calls))
    return found


def test_the_detector_sees_what_it_is_for() -> None:
    seen = endings(
        "async def a(session):\n"
        "    await session.execute(delete(Membership).where(Membership.user_id == x))\n"
        "async def b(session):\n"
        "    row = (await session.execute(select(Membership))).scalar_one()\n"
        "    await session.delete(row)\n"
        "    await after_membership_ended(session, None, org, x)\n"
        "async def c(session):\n"
        "    await session.execute(text('DELETE FROM memberships WHERE id = :id'))\n"
        "async def d(session):\n"
        "    await session.delete(passkey)\n"
        "async def e(store):\n"
        "    await store.delete(Membership)\n"
    )
    assert seen == [("a", 2, False), ("b", 5, True), ("c", 8, False)]


def test_every_membership_that_ends_goes_through_one_function() -> None:
    assert SOURCES, "no source tree found: the test would pass on nothing"
    offenders: list[str] = []
    allowed_seen: set[str] = set()
    for tree in SOURCES:
        for path in sorted(tree.rglob("*.py")):
            if any(part in SKIPPED for part in path.parts):
                continue
            relative = path.relative_to(ROOT).as_posix()
            for function, line, calls in endings(path.read_text(encoding="utf-8")):
                key = f"{relative}:{function}"
                if key in ALLOWED:
                    allowed_seen.add(key)
                elif not calls:
                    offenders.append(f"{relative}:{line}: {function} deletes a membership")
    assert not offenders, (
        "a membership ends here without `services.memberships.after_membership_ended` (agents, shares, "
        "loan, space, work items), or add it to ALLOWED with the reason:\n" + "\n".join(offenders)
    )
    assert allowed_seen == set(ALLOWED), f"stale entries in ALLOWED: {sorted(set(ALLOWED) - allowed_seen)}"
