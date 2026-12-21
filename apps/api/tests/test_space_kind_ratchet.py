# SPDX-License-Identifier: Apache-2.0
"""One module knows a project's kind (ADR 0348 §2, S105-02).

A behaviour that differs between a team's project and a member's space asks `services.spaces.capabilities`
(or a named helper of that module: `is_space`, `owner_of`, `label`, `listed`, `spaces_only`); it never
compares `Project.kind` with `personal` itself. This test counts, outside `services/spaces.py` and the
migrations (history, never edited), every comparison of a `kind` with `personal` or `standard`, every read
of `Project.kind`, and every import of the module's kinds (`PERSONAL`, `STANDARD`) or of a former
`is_personal`, across the API, the orchestrator and the packages.

The ceiling only goes down: a pull request that adds one moves the behaviour into the module instead. The
other meanings of "personal" (the personal installation's `is_personal(settings.env)`, an agent's personal
`scope`, a knowledge base's kind, a lent account that `serves: personal`) are not a project's kind and are
not counted.
"""

from __future__ import annotations

import ast
from pathlib import Path

# S105-02 moved every comparison into the module. Do not raise it (ADR 0099, ADR 0348 §2).
CEILING = 0

REPO = Path(__file__).resolve().parents[3]
ROOTS = (
    REPO / "apps" / "api" / "src",
    REPO / "apps" / "orchestrator" / "src",
    *sorted((REPO / "packages").glob("*/src")),
)
MODULE = Path("tranibor_api") / "services" / "spaces.py"
MIGRATIONS = Path("tranibor_api") / "migrations"
KINDS = {"personal", "standard"}
#: What the module exports that names a kind, or the former predicate the capability table replaced.
KIND_NAMES = {"PERSONAL", "STANDARD", "is_personal"}


def _from_the_module(node: ast.ImportFrom) -> bool:
    module = node.module or ""
    return module == "spaces" or module.endswith(".spaces") or module.endswith("services.spaces")


def _is_kind(node: ast.expr) -> bool:
    """`x.kind`, or `getattr(x, "kind", ...)`."""
    if isinstance(node, ast.Attribute) and node.attr == "kind":
        return True
    return (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "getattr"
        and len(node.args) >= 2
        and isinstance(node.args[1], ast.Constant)
        and node.args[1].value == "kind"
    )


def _names_a_kind(node: ast.expr, imported: set[str]) -> bool:
    if isinstance(node, ast.Constant):
        return node.value in KINDS
    if isinstance(node, ast.Name):
        return node.id in imported
    return isinstance(node, ast.Attribute) and node.attr in KIND_NAMES and _module_alias(node.value)


def _module_alias(node: ast.expr) -> bool:
    return isinstance(node, ast.Name) and node.id == "spaces"


def count_in_source(source: str) -> int:
    """The comparisons of a project's kind in one file's source."""
    tree = ast.parse(source)
    imported: set[str] = set()
    count = 0
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and _from_the_module(node):
            names = {alias.asname or alias.name for alias in node.names if alias.name in KIND_NAMES}
            imported |= names
            count += len(names)
    for node in ast.walk(tree):
        if isinstance(node, ast.Compare):
            operands = [node.left, *node.comparators]
            if any(_is_kind(o) for o in operands) and any(_names_a_kind(o, imported) for o in operands):
                count += 1
        elif (
            isinstance(node, ast.Attribute)
            and node.attr == "kind"
            and isinstance(node.value, ast.Name)
            and node.value.id == "Project"
        ):
            count += 1
    return count


def counted() -> dict[str, int]:
    found: dict[str, int] = {}
    for root in ROOTS:
        for path in root.rglob("*.py"):
            relative = path.relative_to(root)
            if relative == MODULE or relative.is_relative_to(MIGRATIONS):
                continue
            n = count_in_source(path.read_text(encoding="utf-8"))
            if n:
                found[str(path.relative_to(REPO))] = n
    return found


def test_only_the_space_module_compares_a_project_s_kind() -> None:
    found = counted()
    total = sum(found.values())
    assert total <= CEILING, (
        f"{total} comparisons of a project's kind outside services/spaces.py (ceiling {CEILING}): ask "
        f"`spaces.capabilities(project)` or a named helper of the module instead (ADR 0348 §2). {found}"
    )


def test_the_ceiling_is_the_count() -> None:
    """A ceiling above the count lets a comparison back in unseen: lower it when one goes."""
    assert sum(counted().values()) == CEILING


def test_the_counter_sees_each_form() -> None:
    source = "\n".join(
        [
            "from .spaces import PERSONAL, STANDARD as TEAM",
            "a = project.kind == 'personal'",
            "b = project.kind != PERSONAL",
            "c = getattr(project, 'kind', None) != 'personal'",
            "d = select(Project).where(Project.org_id == 1)",
            "e = TEAM == p.kind",
            "f = row.kind == spaces.PERSONAL",
        ]
    )
    # Two imports, five comparisons (`Project.kind`'s none here), plus the bare read below.
    assert count_in_source(source) == 2 + 5
    assert count_in_source("q = Project.kind.in_(['personal'])") == 1


def test_the_counter_leaves_the_other_meanings_alone() -> None:
    source = "\n".join(
        [
            "from ..knowledge.access import PERSONAL, is_personal",
            "a = base.kind == PERSONAL",
            "b = is_personal(settings.env)",
            "c = agent.scope == 'personal'",
            "d = row.serves == 'personal'",
            "e = connector.kind == 'tracker'",
        ]
    )
    assert count_in_source(source) == 0
