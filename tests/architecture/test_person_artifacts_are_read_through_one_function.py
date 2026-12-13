# SPDX-License-Identifier: Apache-2.0
"""ADR 0295 §3 and §8: a person's artifact is read through one function, and nothing reads it another way.

`artifact_access.readable(principal, head)` decides who reads a head. A route or a service that selected
`artifact_heads`, or the revisions a head holds, on its own would be a second door with its own rule: the next
story that widens the rule (grants, S95-06) would not reach it. So:

1. the model `ArtifactHead` and the table's name are named only where the rule lives and where a head is
   written, read and erased (`services/artifact_access.py`, `services/person_artifacts.py`), besides the
   models and the migrations;
2. `head_id`, the column that ties a revision to a head, is named only there and in the three functions of
   `services/artifacts.py` that record a revision, which select the head's latest to number the next;
3. the functions of `services/person_artifacts.py` that hand a head to a caller ask
   `artifact_access.readable` first, and no other function there looks one up for a principal
   (`heads_of_conversation`, S95-03: what a discussion's tools edit by name and what its answers show;
   `owned_head` and `list_shared`, S95-06: what its owner decides, and what is shared with the caller);
4. sharing (S95-06, `services/artifact_grants.py`) names the head it is handed and the grants' `head_id`,
   and never looks a head up: every one of its gestures that takes a principal takes a head a door returned
   and asks `artifact_access.owns` again, so a reader shares, unshares and publishes nothing.

`apps/api/tests/test_person_artifacts.py::test_every_route_asks_the_one_function` is the other half: with the
function answering no, every route under `/artifacts/` answers 404 to the owner.
"""

from __future__ import annotations

import ast
from pathlib import Path

API = Path(__file__).resolve().parents[2] / "apps" / "api" / "src" / "tranibor_api"
MODEL = "ArtifactHead"
TABLE = "artifact_heads"
COLUMN = "head_id"

#: Where the model and its table may be named: its definition, the rule, and the one module that uses it.
NAMES_THE_MODEL = frozenset(
    {
        "db/models/__init__.py",
        "db/models/runs.py",
        # S95-06: a grant and a first-read mark point at their head (foreign keys)
        "db/models/artifact_sharing.py",
        "services/artifact_access.py",
        # S95-06: sharing takes the head a door of `person_artifacts` returned; it selects none (see GESTURES)
        "services/artifact_grants.py",
        "services/person_artifacts.py",
    }
)
#: Where `head_id` may be named: `None` for a whole module, else the functions that may.
NAMES_THE_COLUMN: dict[str, frozenset[str] | None] = {
    "db/models/runs.py": None,
    "db/models/artifact_sharing.py": None,
    "services/person_artifacts.py": None,
    # the rule itself: a grant and a published revision count only for the head they belong to
    "services/artifact_access.py": frozenset({"readable"}),
    # the grants of the head it was handed: read, and written by a share
    "services/artifact_grants.py": frozenset({"_grants", "share"}),
    # recording a revision numbers it after the head's latest: a write, called by `person_artifacts` only
    "services/artifacts.py": frozenset({"_latest_held", "_record", "record_for_head"}),
}
#: Never read: history, not code that serves a request.
SKIPPED = ("migrations/",)
#: The functions of `services/person_artifacts.py` that hand a head to a caller who holds a principal.
DOORS = frozenset({"readable_head", "owned_head", "list_heads", "list_shared", "heads_of_conversation"})
#: The gestures of `services/artifact_grants.py` on who reads a head: each asks `artifact_access.owns`.
GESTURES = frozenset({"grants_of", "share", "unshare", "publish"})


def _functions_naming(tree: ast.Module, name: str) -> set[str]:
    """The top-level functions and classes (`<module>` outside any) where `name` is an attribute, a keyword
    argument or a parameter."""
    found: set[str] = set()

    def visit(node: ast.AST, owner: str) -> None:
        for child in ast.iter_child_nodes(node):
            inside = owner
            if owner == "<module>" and isinstance(
                child, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef
            ):
                inside = child.name
            if (
                (isinstance(child, ast.Attribute) and child.attr == name)
                or (isinstance(child, ast.keyword | ast.arg) and child.arg == name)
                or (isinstance(child, ast.Name) and child.id == name)
            ):
                found.add(inside)
            visit(child, inside)

    visit(tree, "<module>")
    return found


def _names_the_model(tree: ast.Module) -> bool:
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and node.id == MODEL:
            return True
        if isinstance(node, ast.Attribute) and node.attr == MODEL:
            return True
        if isinstance(node, ast.ImportFrom | ast.Import) and any(a.name == MODEL for a in node.names):
            return True
        # raw SQL, or a table looked up by its name
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and TABLE in node.value:
            return not _is_docstring_only(tree, node)
    return False


def _is_docstring_only(tree: ast.Module, constant: ast.Constant) -> bool:
    """Whether `constant` is a docstring: prose may name the table."""
    for node in ast.walk(tree):
        if isinstance(node, ast.Module | ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            body = node.body
            if body and isinstance(body[0], ast.Expr) and body[0].value is constant:
                return True
    return False


def violations(package: Path) -> list[str]:
    """Every place under `package` that names a person's artifact outside where it may."""
    found: list[str] = []
    for path in sorted(package.rglob("*.py")):
        relative = path.relative_to(package).as_posix()
        if relative.startswith(SKIPPED):
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        if relative not in NAMES_THE_MODEL and _names_the_model(tree):
            found.append(f"{relative}: names `{MODEL}` or `{TABLE}`")
        where = _functions_naming(tree, COLUMN)
        if not where:
            continue
        if relative not in NAMES_THE_COLUMN:
            found.append(f"{relative}: names `{COLUMN}` in {sorted(where)}")
            continue
        allowed = NAMES_THE_COLUMN[relative]
        if allowed is not None and where - allowed:
            found.append(f"{relative}: names `{COLUMN}` in {sorted(where - allowed)}")
    return found


def _calls_readable(function: ast.AST) -> bool:
    return any(
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "readable"
        and isinstance(node.func.value, ast.Name)
        and node.func.value.id == "artifact_access"
        for node in ast.walk(function)
    )


def doors_that_do_not_ask(source: str) -> list[str]:
    """The public functions of `person_artifacts` that take a `principal` and do not ask
    `artifact_access.readable`, erasures apart (they take the head a door returned)."""
    tree = ast.parse(source)
    silent: list[str] = []
    for node in tree.body:
        if not isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef) or node.name.startswith("_"):
            continue
        takes_a_principal = any(arg.arg == "principal" for arg in [*node.args.args, *node.args.kwonlyargs])
        takes_a_head = any(arg.arg == "head" for arg in [*node.args.args, *node.args.kwonlyargs])
        if node.name in DOORS and not _calls_readable(node):
            silent.append(node.name)
        elif takes_a_principal and not takes_a_head and node.name not in DOORS and not _is_erasure(node):
            silent.append(f"{node.name} (a new door: add it to DOORS and make it ask)")
    return silent


def _is_erasure(node: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    return node.name.startswith("erase_")


def _asks_the_owner(function: ast.AST, helpers: frozenset[str]) -> bool:
    """Whether `function` calls `artifact_access.owns`, or one of `helpers` (local functions that do)."""
    for node in ast.walk(function):
        if not isinstance(node, ast.Call):
            continue
        called = node.func
        if isinstance(called, ast.Name) and called.id in helpers:
            return True
        if (
            isinstance(called, ast.Attribute)
            and called.attr == "owns"
            and isinstance(called.value, ast.Name)
            and called.value.id == "artifact_access"
        ):
            return True
    return False


def gestures_that_do_not_ask(source: str) -> list[str]:
    """What is wrong with the sharing module `source`: a gesture that does not ask `artifact_access.owns`, a
    public function that takes a principal and is not a known gesture, one that takes a principal without
    the head a door returned, and any lookup of a head by the session."""
    tree = ast.parse(source)
    functions = [node for node in tree.body if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef)]
    helpers = frozenset(
        node.name for node in functions if node.name.startswith("_") and _asks_the_owner(node, frozenset())
    )
    wrong: list[str] = []
    for node in functions:
        names = {arg.arg for arg in [*node.args.args, *node.args.kwonlyargs]}
        if node.name.startswith("_") or "principal" not in names:
            continue
        if node.name not in GESTURES:
            wrong.append(f"{node.name} (a new gesture: add it to GESTURES and make it ask)")
        elif "head" not in names:
            wrong.append(f"{node.name} (takes no head: a gesture is handed the head a door returned)")
        elif not _asks_the_owner(node, helpers):
            wrong.append(node.name)
    for node in ast.walk(tree):
        # `session.get(ArtifactHead, ...)` or `select(ArtifactHead)`: a head looked up here is a second door
        if isinstance(node, ast.Call) and any(
            isinstance(arg, ast.Name) and arg.id == MODEL for arg in node.args
        ):
            wrong.append(f"looks a head up (line {node.lineno}): take the one a door returned")
    return wrong


def test_a_persons_artifact_is_named_only_where_it_may_be() -> None:
    found = violations(API)
    assert not found, (
        "a person's artifact is read through `services.person_artifacts`, which asks "
        f"`artifact_access.readable` (ADR 0295 §8); these read it another way: {found}"
    )


def test_the_allowlists_name_files_and_functions_that_exist() -> None:
    for relative in NAMES_THE_MODEL | set(NAMES_THE_COLUMN):
        assert (API / relative).is_file(), f"{relative} is gone: remove it from the allowlist"
    for relative, functions in NAMES_THE_COLUMN.items():
        tree = ast.parse((API / relative).read_text(encoding="utf-8"))
        where = _functions_naming(tree, COLUMN)
        assert where, f"{relative} no longer names `{COLUMN}`: remove it from the allowlist"
        if functions is not None:
            assert functions <= where, f"{relative}: {sorted(functions - where)} no longer name `{COLUMN}`"


def test_each_door_asks_the_one_function() -> None:
    source = (API / "services" / "person_artifacts.py").read_text(encoding="utf-8")
    functions = ast.FunctionDef | ast.AsyncFunctionDef
    defined = {node.name for node in ast.parse(source).body if isinstance(node, functions)}
    assert defined >= DOORS, f"doors that are gone: {sorted(DOORS - defined)}"
    assert not doors_that_do_not_ask(source)


def test_each_sharing_gesture_asks_who_owns() -> None:
    source = (API / "services" / "artifact_grants.py").read_text(encoding="utf-8")
    functions = ast.FunctionDef | ast.AsyncFunctionDef
    defined = {node.name for node in ast.parse(source).body if isinstance(node, functions)}
    assert defined >= GESTURES, f"gestures that are gone: {sorted(GESTURES - defined)}"
    assert not gestures_that_do_not_ask(source)


def test_the_detector_sees_a_gesture_that_does_not_ask() -> None:
    silent = (
        "def _the_owners(principal, head):\n"
        "    if not artifact_access.owns(principal, head):\n        raise not_found()\n\n"
        "async def share(session, head, principal):\n    _the_owners(principal, head)\n\n"
        "async def unshare(session, head, principal, grant_id):\n    return None\n\n"
        "async def publish(session, principal, head_id):\n"
        "    head = await session.get(ArtifactHead, head_id)\n    _the_owners(principal, head)\n\n"
        "async def transfer(session, head, principal):\n    _the_owners(principal, head)\n\n"
        "async def forget_group(session, org_id, group):\n    return 0\n"
    )
    assert gestures_that_do_not_ask(silent) == [
        "unshare",
        "publish (takes no head: a gesture is handed the head a door returned)",
        "transfer (a new gesture: add it to GESTURES and make it ask)",
        "looks a head up (line 12): take the one a door returned",
    ]


def test_the_detector_sees_a_second_door(tmp_path: Path) -> None:
    (tmp_path / "routers").mkdir()
    (tmp_path / "services").mkdir()
    (tmp_path / "migrations").mkdir()
    (tmp_path / "routers" / "a.py").write_text(
        "from ..db.models import ArtifactHead\n\nasync def get(session, id):\n"
        "    return await session.get(ArtifactHead, id)\n",
        encoding="utf-8",
    )
    (tmp_path / "routers" / "b.py").write_text(
        "async def revisions(session, head):\n"
        "    return select(ArtifactRecord).where(ArtifactRecord.head_id == head)\n",
        encoding="utf-8",
    )
    (tmp_path / "services" / "c.py").write_text(
        'async def raw(session):\n    return await session.execute(text("SELECT * FROM artifact_heads"))\n',
        encoding="utf-8",
    )
    (tmp_path / "services" / "d.py").write_text(
        '"""Prose may say artifact_heads."""\n\nasync def fine(session, models):\n'
        "    return models.WorkItem\n",
        encoding="utf-8",
    )
    (tmp_path / "services" / "artifacts.py").write_text(
        "async def _record(session, head_id):\n    return head_id\n\n"
        "async def reader(session, row):\n    return row.head_id\n",
        encoding="utf-8",
    )
    (tmp_path / "migrations" / "m.py").write_text('TABLE = "artifact_heads"\n', encoding="utf-8")
    assert violations(tmp_path) == [
        "routers/a.py: names `ArtifactHead` or `artifact_heads`",
        "routers/b.py: names `head_id` in ['revisions']",
        "services/artifacts.py: names `head_id` in ['reader']",
        "services/c.py: names `ArtifactHead` or `artifact_heads`",
    ]


def test_the_detector_sees_a_door_that_does_not_ask() -> None:
    silent = (
        "async def readable_head(session, principal, head_id):\n    return await session.get(H, head_id)\n\n"
        "async def list_heads(session, principal, page):\n"
        "    return [h for h in rows if artifact_access.readable(principal, h)]\n\n"
        "async def shared_with(session, principal):\n    return []\n\n"
        "async def erase_head(session, store, head, principal=None):\n    return None\n\n"
        "async def erase_of_conversation(session, store, conversation, principal=None):\n    return 0\n"
    )
    assert doors_that_do_not_ask(silent) == [
        "readable_head",
        "shared_with (a new door: add it to DOORS and make it ask)",
    ]
