# SPDX-License-Identifier: Apache-2.0
"""The wall by project, as it is declared (S112-11, ADR 0393): every table has a verdict, every foreign key
between two walled tables is judged, and only three places may lift the wall. What PostgreSQL does with it
is in `test_rls_postgres.py`."""

from __future__ import annotations

import ast
import re
from pathlib import Path

import tranibor_api
from sqlalchemy import JSON, String
from tranibor_api.db import models  # noqa: F401 - registers every table
from tranibor_api.db.base import Base
from tranibor_api.db.project_wall import UNCHECKED_REFERENCES, VERDICTS, WALLS, WRITTEN_BY_AN_APP
from tranibor_api.db.session import LIFTS_THE_WALL

SOURCES = Path(tranibor_api.__file__).parent
TEXT = (String, JSON)


def test_every_table_has_a_verdict() -> None:
    tables = set(Base.metadata.tables)
    assert sorted(tables - set(WALLS)) == [], "a new table says what a project's wall does with it"
    assert sorted(set(WALLS) - tables) == []
    assert {wall.verdict for wall in WALLS.values()} <= set(VERDICTS)
    assert [name for name, wall in WALLS.items() if len(wall.why) < 10] == []


#: The verdicts that open something. A table relaxed to one of them is no longer seeded or attacked as a
#: walled one: moving a table here is a decision, taken in this file.
READ_ONLY = {
    "agent_backends",
    "assistant_installations",
    "assistant_tool_bindings",
    "audit_checkpoints",
    "audit_export_cursors",
    "github_app_registrations",
    "hosted_builds",
    "installation",
    "model_catalogue",
    "model_providers",
    "org_group_members",
    "org_groups",
    "org_plugin_approvals",
    "org_plugin_files",
    "org_plugins",
    "org_saml_idps",
    "org_slug_aliases",
    "org_space_policies",
    "organizations",
    "owner_tickets",
    "retention_passes",
    "runner_capacity_reports",
    "saml_consumed_assertions",
    "skill_versions",
    "skills",
    "temporal_data_keys",
    "templates",
    "usage_months",
}
CLOSED = {
    "app_rollouts",
    "device_authorizations",
    "github_installations",
    "mcp_server_requests",
    "org_workflows",
    "outpost_enrolments",
    "passkey_challenges",
    "remote_credentials",
}


def test_the_tables_that_are_open_or_closed_are_written_down() -> None:
    def judged(verdict: str) -> set[str]:
        return {name for name, wall in WALLS.items() if wall.verdict == verdict}

    assert judged("read") == READ_ONLY
    assert judged("closed") == CLOSED
    assert judged("appended") == {"audit_log", "object_deletions"}
    assert judged("trigger") == {"audit_chain_heads"}


def test_what_an_app_writes_beside_its_project_s_rows_is_a_closed_list() -> None:
    assert set(WRITTEN_BY_AN_APP) == {
        "audit_log",
        "audit_chain_heads",
        "object_deletions",
        "personal_notices",
        "user_sessions",
        "users",
    }
    assert all("S112-" in why for why in WRITTEN_BY_AN_APP.values())


def test_every_column_that_names_a_row_is_judged_or_listed() -> None:
    """An id held as text has no foreign key: it is checked on a write, or listed with why it is not."""
    names = re.compile(r"(_ids?|_refs?|_key|_slug)$|^(origin|reference|spent_by|projects|subject)$")
    missing: list[str] = []
    for name, table in Base.metadata.tables.items():
        wall = WALLS[name]
        if wall.verdict in {"read", "closed", "appended", "trigger"}:
            continue
        judged = {column for column, _ in wall.references} | set(wall.links) | set(wall.judged)
        for column in table.columns:
            if column.name in {"id", "org_id", "project_id"} or column.foreign_keys or column.name in judged:
                continue
            if not names.search(column.name) or not isinstance(
                getattr(column.type, "impl", column.type), TEXT
            ):
                continue
            if (name, column.name) not in UNCHECKED_REFERENCES:
                missing.append(f"{name}.{column.name}")
    assert sorted(missing) == []
    stale = [
        f"{name}.{column}"
        for name, column in UNCHECKED_REFERENCES
        if column not in Base.metadata.tables[name].columns or column in WALLS[name].judged
    ]
    assert stale == []


def test_every_reference_from_a_walled_table_to_another_is_judged() -> None:
    """A row written under the wall must not be attached to a row the session cannot see."""
    open_to_all = {"read"}
    missing: list[str] = []
    # A column that is no foreign key may hold something else than a row's id: checking it would refuse that.
    for name, wall in WALLS.items():
        keys = {key.parent.name for key in Base.metadata.tables[name].foreign_keys}
        assert [column for column, _ in wall.references if column not in keys] == [], name
    for name, table in Base.metadata.tables.items():
        wall = WALLS[name]
        if wall.verdict in {"read", "closed", "appended", "trigger"}:
            continue
        judged = {column for column, _ in wall.references} | set(wall.links) | set(wall.judged)
        for key in table.foreign_keys:
            column, target = key.parent.name, key.column.table.name
            if WALLS[target].verdict in open_to_all or target in {"users", "projects"} or column in judged:
                continue
            if (name, column) not in UNCHECKED_REFERENCES:
                missing.append(f"{name}.{column} -> {target}")
    assert sorted(missing) == []
    assert [key for key, why in UNCHECKED_REFERENCES.items() if len(why) < 10] == []


def _trees() -> list[tuple[str, ast.Module]]:
    return [
        (path.relative_to(SOURCES).as_posix(), ast.parse(path.read_text(encoding="utf-8")))
        for path in SOURCES.rglob("*.py")
    ]


def test_only_three_callers_lift_the_wall() -> None:
    """Any mention counts, not only a call: an import under another name is a lift too."""
    assert dict(LIFTS_THE_WALL) == {
        "services/apps/account.py": "who_administers_the_organisation",
        "services/apps/conversations.py": "the_organisations_models",
        "services/apps/organisation_spend.py": "the_organisations_spend",
    }
    callers, renamed = set(), []
    for path, tree in _trees():
        if path == "db/session.py":
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.alias) and node.name == "without_the_project_wall":
                callers.add(path)
                if node.asname:
                    renamed.append(path)
            elif getattr(node, "id", getattr(node, "attr", None)) == "without_the_project_wall":
                callers.add(path)
    assert callers <= set(LIFTS_THE_WALL), "lifting the wall is decided in db/session.py, not by the caller"
    assert renamed == []


def test_the_project_is_stated_in_one_place() -> None:
    """A second `set_config('app.current_project'` would be a lift, or a wall, nobody reviews."""
    naming = {
        path
        for path, tree in _trees()
        if not path.startswith("migrations/")
        and any(
            isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and "app.current_project" in node.value
            for node in ast.walk(tree)
        )
    }
    assert naming <= {"db/session.py", "db/project_wall.py"}
    private = {
        path
        for path, tree in _trees()
        for node in ast.walk(tree)
        if path != "db/session.py"
        and getattr(node, "id", getattr(node, "attr", getattr(node, "name", None))) == "_set_project"
    }
    assert private == set()
