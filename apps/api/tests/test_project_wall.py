# SPDX-License-Identifier: Apache-2.0
"""The wall by project, as it is declared (S112-11, ADR 0393): every table has a verdict, every foreign key
between two walled tables is judged, and only two places may lift the wall. What PostgreSQL does with it is in
`test_rls_postgres.py`."""

from __future__ import annotations

import ast
from pathlib import Path

import tranibor_api
from tranibor_api.db import models  # noqa: F401 - registers every table
from tranibor_api.db.base import Base
from tranibor_api.db.project_wall import UNCHECKED_REFERENCES, VERDICTS, WALLS
from tranibor_api.db.session import LIFTS_THE_WALL

SOURCES = Path(tranibor_api.__file__).parent


def test_every_table_has_a_verdict() -> None:
    tables = set(Base.metadata.tables)
    assert sorted(tables - set(WALLS)) == [], "a new table says what a project's wall does with it"
    assert sorted(set(WALLS) - tables) == []
    assert {wall.verdict for wall in WALLS.values()} <= set(VERDICTS)
    assert [name for name, wall in WALLS.items() if len(wall.why) < 10] == []


def test_every_reference_from_a_walled_table_to_another_is_judged() -> None:
    """A row written under the wall must not be attached to a row the session cannot see."""
    open_to_all = {"none"}
    missing: list[str] = []
    # A column that is no foreign key may hold something else than a row's id: checking it would refuse that.
    for name, wall in WALLS.items():
        keys = {key.parent.name for key in Base.metadata.tables[name].foreign_keys}
        assert [column for column, _ in wall.references if column not in keys] == [], name
    for name, table in Base.metadata.tables.items():
        wall = WALLS[name]
        if wall.verdict in {"none", "closed", "appended"}:
            continue
        judged = {column for column, _ in wall.references} | set(wall.links)
        for key in table.foreign_keys:
            column, target = key.parent.name, key.column.table.name
            if WALLS[target].verdict in open_to_all or target in {"users", "projects"} or column in judged:
                continue
            if (name, column) not in UNCHECKED_REFERENCES:
                missing.append(f"{name}.{column} -> {target}")
    assert sorted(missing) == []
    assert [key for key, why in UNCHECKED_REFERENCES.items() if len(why) < 10] == []


def test_only_two_callers_lift_the_wall() -> None:
    assert len(LIFTS_THE_WALL) == 2
    callers = set()
    for path in SOURCES.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Call):
                called = node.func
                name = getattr(called, "id", getattr(called, "attr", None))
                if name == "without_the_project_wall":
                    callers.add(path.relative_to(SOURCES).as_posix())
    assert callers <= set(LIFTS_THE_WALL), "lifting the wall is decided in db/session.py, not by the caller"
