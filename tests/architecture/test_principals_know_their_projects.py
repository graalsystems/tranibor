# SPDX-License-Identifier: Apache-2.0
"""A principal that carries a role also carries what holds that role back.

`Principal.confidential` hides a confidential project from an administrator, and `Principal.personal_apps`
takes the permissions of a manager off a person's own app (ADR 0401). A builder that forgets them gives the
role whole, without an error. `services.confidential.of_projects` answers both, so each one asks it."""

from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SOURCES = ("apps/api/src", "apps/orchestrator/src")


def _forgetful(source: str) -> list[int]:
    """The lines of the `Principal(...)` calls that name a role and not `**...of_projects`."""
    faults = []
    for node in ast.walk(ast.parse(source)):
        if not (isinstance(node, ast.Call) and getattr(node.func, "id", None) == "Principal"):
            continue
        named = {keyword.arg for keyword in node.keywords}
        spread = "".join(ast.unparse(keyword.value) for keyword in node.keywords if keyword.arg is None)
        if named & {"org_roles", "project_roles"} and "of_projects" not in spread:
            faults.append(node.lineno)
    return faults


def test_the_check_sees_a_builder_that_forgets() -> None:
    assert _forgetful("Principal(user_id=u, org_roles=r, confidential=c)") == [1]
    assert _forgetful("Principal(user_id=u, org_roles=r, **await confidential.of_projects(s, m))") == []
    assert _forgetful("Principal(user_id=u, kind='user')") == []


def test_every_principal_with_a_role_knows_its_projects() -> None:
    read, faults = 0, []
    for root in SOURCES:
        for file in sorted((ROOT / root).rglob("*.py")):
            source = file.read_text()
            if "Principal(" not in source:
                continue
            read += 1
            faults += [f"{file.relative_to(ROOT)}:{line}" for line in _forgetful(source)]
    assert read > 5, "the builders are no longer where this test looks"
    assert not faults, f"give them `**await confidential.of_projects(...)`: {faults}"
