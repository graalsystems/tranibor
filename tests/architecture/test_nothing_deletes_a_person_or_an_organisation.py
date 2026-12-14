# SPDX-License-Identifier: Apache-2.0
"""S95-08, ADR 0295 §12: no code deletes a row of `users` or of `organizations`.

A person's artifact (`artifact_heads`) points at its owner and at its organisation with `ON DELETE CASCADE`,
and its file revisions are objects in the object store. A statement that deleted the person's row, or the
organisation's, would take the heads and the revisions with it in PostgreSQL and leave every object behind,
under a key (`orgs/<org>/people/<user>/artifacts/...`) that nothing lists any more: bytes nobody can erase.

Today nothing does: a person leaves an organisation by losing their memberships, a machine account is
marked removed, a project is archived. The erasures that do delete artifacts (`person_artifacts.erase_*`,
`purge_orphans`) delete the bytes first and the rows after. Whoever adds the first deletion of a person or
of an organisation meets this test, and owes the same order: erase their artifacts' bytes
(`person_artifacts._erase`), then the rows.

What it reads: every module of the product (migrations left out: history, and they run before any artifact
of the schema they create exists). What it finds: `delete(User)`, `delete(Organization)` and their table
forms, and a raw `DELETE FROM users|organizations`. What it cannot find: `session.delete(row)` where `row` is
a person, since the row's type is not in the syntax. The call sites of `session.delete(` were read by hand
when this was written (none takes a `User` or an `Organization`); a new one is the reviewer's to read.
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
MODELS = frozenset({"User", "Organization"})
TABLES = ("users", "organizations")
RAW = re.compile(rf"\bdelete\s+from\s+(?:public\.)?\"?({'|'.join(TABLES)})\"?\b", re.IGNORECASE)
SKIPPED = ("migrations",)


def _named(node: ast.AST) -> str | None:
    """`User`, `models.User`, `User.__table__`: the model a `delete(...)` is handed."""
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        if node.attr == "__table__":
            return _named(node.value)
        return node.attr
    return None


def deletions(source: str) -> list[tuple[int, str]]:
    """`(line, what)` for every deletion of a person or of an organisation the syntax shows."""
    found: list[tuple[int, str]] = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Call) and node.args:
            called = node.func.id if isinstance(node.func, ast.Name) else getattr(node.func, "attr", None)
            if called == "delete" and _named(node.args[0]) in MODELS:
                found.append((node.lineno, f"delete({_named(node.args[0])})"))
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and RAW.search(node.value):
            found.append((node.lineno, "a raw DELETE"))
    return found


def test_the_detector_sees_what_it_is_for() -> None:
    seen = deletions(
        "from sqlalchemy import delete, text\n"
        "import sqlalchemy as sa\n"
        "a = delete(User).where(User.id == x)\n"
        "b = sa.delete(models.Organization)\n"
        "c = delete(User.__table__)\n"
        "d = text('DELETE FROM users WHERE id = :id')\n"
        "e = text('delete from \"organizations\"')\n"
        "f = delete(Membership).where(Membership.user_id == x)\n"
        "g = text('DELETE FROM users_tokens')\n"
        "h = store.delete(key)\n"
    )
    assert sorted(line for line, _ in seen) == [3, 4, 5, 6, 7]


def test_nothing_deletes_a_person_or_an_organisation() -> None:
    assert SOURCES, "no source tree found: the test would pass on nothing"
    read = 0
    offenders: list[str] = []
    for tree in SOURCES:
        for path in sorted(tree.rglob("*.py")):
            if any(part in SKIPPED for part in path.parts):
                continue
            read += 1
            offenders += [
                f"{path.relative_to(ROOT)}:{line}: {what}"
                for line, what in deletions(path.read_text(encoding="utf-8"))
            ]
    assert read > 500, f"only {read} modules read: the trees moved"
    assert offenders == [], (
        "deleting a person or an organisation cascades to their artifacts' rows and leaves the bytes in the "
        "object store: erase the bytes first (services/person_artifacts.py), then say so here:\n"
        + "\n".join(offenders)
    )
