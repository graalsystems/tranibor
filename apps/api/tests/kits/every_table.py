# SPDX-License-Identifier: Apache-2.0
"""One organisation, two customers' projects, and in every table the project wall judges a row of each
(S112-11, ADR 0393). Built from the models: a new table that has a wall is seeded with no line here, unless
a column needs a value the database or the wall reads.

`mine` and `theirs` are the two projects; `org` is a row of the organisation's own (no project), for the
tables whose verdict tells the two apart."""

from __future__ import annotations

import itertools
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from typing import Any

from sqlalchemy import Column, Table, insert, select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_api.db.base import Base, uuid7

SIDES = ("mine", "theirs")
#: The tables whose rows of the organisation's own (no project) are seeded too.
WITH_ORG_ROWS = frozenset(
    {
        "agents",
        "agent_versions",
        "agent_releases",
        "model_profiles",
        "memory_stores",
        "memory_facts",
        "scoped_skills",
        "scoped_skill_versions",
        "standing_acceptances",
        "org_connectors",
        "connector_operations",
        "outposts",
        "events",
        "cost_ledger",
        "memberships",
        "api_tokens",
    }
)
_count = itertools.count(1)


def token() -> str:
    return f"{next(_count):06d}"


@dataclass
class World:
    org: str = ""
    org_slug: str = "a"
    project: dict[str, str] = field(default_factory=dict)
    user: dict[str, str] = field(default_factory=dict)
    #: (table, side) → the rows seeded, one per parent where a table has several.
    rows: dict[tuple[str, str], list[dict[str, Any]]] = field(default_factory=dict)

    def first(self, table: str, side: str) -> dict[str, Any]:
        found = self.rows.get((table, side)) or self.rows.get((table, "mine" if side == "org" else side))
        if not found and (table, "mine") in self.rows:
            found = self.rows[table, "mine"]  # a table of the organisation's: one row, for either side
        assert found, f"nothing seeded in {table} for {side}: add it to `order`"
        return found[0]

    def key(self, table: str, row: dict[str, Any]) -> dict[str, Any]:
        return {column.name: row[column.name] for column in Base.metadata.tables[table].primary_key}


def _plain(column: Column[Any]) -> Any:
    kind = column.type
    kind = getattr(kind, "impl", kind)
    name = type(kind).__name__.lower()
    if "json" in name:
        return {}
    if "bool" in name:
        return False
    if "integer" in name:
        return int(token())
    if "float" in name or "numeric" in name:
        return 0
    if "datetime" in name:
        return datetime.now(UTC)
    if name == "date":
        return date(2026, 1, 1)
    if "binary" in name:
        return b"x"
    if "vector" in name:
        return None
    length = getattr(kind, "length", None)
    value = f"x{token()}"
    return value[-length:] if length else value


Overrides = Callable[[World, str], list[dict[str, Any]]]


def _one(make: Callable[[World, str], dict[str, Any]]) -> Overrides:
    return lambda world, side: [make(world, side)]


def _id(world: World, table: str, side: str) -> str:
    return str(world.first(table, side)["id"])


def _head(world: World, side: str) -> dict[str, Any]:
    return {"owner_user_id": world.user[side], "published_version": 1}


def _secret_names(world: World, side: str) -> list[dict[str, Any]]:
    prefixes = (
        f"project/customer-{side}/tracker",
        f"connector/{world.first('org_connectors', side)['name']}",
        f"user/{world.user[side]}",
        f"agent-session/{_id(world, 'agent_sessions', side)}",
        f"run/{_id(world, 'runs', side)}",
        f"notices/{world.project[side]}",
        f"a2a/push/{_id(world, 'a2a_push_configs', side)}",
        f"outpost/{_id(world, 'outposts', side)}/call/{_id(world, 'outpost_calls', side)}",
    )
    return [{"name": f"{prefix}/{token()}"} for prefix in prefixes]


#: What a column must hold for a row to be one of its side's, or to pass the table's own checks.
OVERRIDES: dict[str, Overrides] = {
    "work_items": _one(lambda w, s: {}),
    "outposts": _one(lambda w, s: {"owner_user_id": None}),
    "memory_facts": lambda w, s: [{"memory_store_id": _id(w, "memory_stores", s)}],
    "runs": _one(lambda w, s: {"id": f"run-{token()}", "executed_at": "platform", "credential": "gateway"}),
    "agents": _one(lambda w, s: {"scope": "org" if s == "org" else "project", "candidate_percent": 0}),
    "project_agents": _one(lambda w, s: {"version": 1, "channel": None}),
    "memory_stores": _one(
        lambda w, s: {
            "scope": "org" if s == "org" else "project",
            "kind": "facts",
            "user_id": None,
            "projects": [],
        }
    ),
    # Ids and names held as text, which the wall checks on a write (`project_wall.JUDGED`).
    "decision_records": _one(lambda w, s: {"project_slug": f"customer-{s}"}),
    "hand_off_receipts": _one(lambda w, s: {"run_id": _id(w, "runs", s)}),
    "write_batches": _one(lambda w, s: {"run_id": _id(w, "runs", s)}),
    "outpost_runs": _one(lambda w, s: {"project_slug": f"customer-{s}"}),
    "erased_projects": _one(lambda w, s: {"slug": f"gone-{s}"}),
    "scoped_skills": _one(
        lambda w, s: {
            "scope": "personal" if s == "org" else "project",
            "owner_id": w.user["mine"] if s == "org" else None,
            "status": "active",
        }
    ),
    "scoped_skill_versions": _one(lambda w, s: {"risk": "low"}),
    "standing_acceptances": _one(
        lambda w, s: {
            "openers": "mine",
            "max_open": 10,
            "via": "cookie",
            "expires_at": datetime.now(UTC) + timedelta(days=30),
        }
    ),
    "agent_promotion_requests": _one(lambda w, s: {"target_scope": "project", "status": "pending"}),
    "skill_share_requests": _one(lambda w, s: {"target_scope": "project", "status": "pending"}),
    "agent_suite_checks": _one(lambda w, s: {"state": "pending"}),
    "agent_sessions": _one(lambda w, s: {"placement": "platform", "user_id": w.user[s]}),
    "code_sessions": _one(
        lambda w, s: {"status": "open", "tool": "opencode", "place": "local", "credential": "gateway"}
    ),
    "change_requests": _one(lambda w, s: {"state": "open"}),
    "work_item_dependencies": _one(lambda w, s: {"blocked_by_id": w.rows["work_items", s][1]["id"]}),
    "work_item_responsibility": _one(lambda w, s: {"state": None, "source": None, "to_user_id": None}),
    "artifacts": lambda w, s: [
        {"work_item_id": _id(w, "work_items", s), "head_id": None, "run_id": _id(w, "runs", s)},
        {"work_item_id": None, "head_id": _id(w, "artifact_heads", s), "run_id": _id(w, "runs", s)},
    ],
    "artifact_heads": lambda w, s: [
        {**_head(w, s), "source_work_item_id": _id(w, "work_items", s), "origin": "task:x"},
        {**_head(w, s), "source_work_item_id": None, "origin": _id(w, "agent_sessions", s)},
    ],
    "artifact_records": _one(lambda w, s: {"scope": "shared", "owner_user_id": None}),
    "artifact_reads": _one(lambda w, s: {"reader_user_id": w.user[s], "version": 1}),
    "artifact_schedules": _one(
        lambda w, s: {"artifact_id": _id(w, "artifact_heads", s), "owner_user_id": w.user[s]}
    ),
    "tool_offers": _one(
        lambda w, s: {"artifact_id": _id(w, "artifact_heads", s), "owner_user_id": w.user[s]}
    ),
    "knowledge_bases": _one(lambda w, s: {"owner_project": f"customer-{s}"}),
    "knowledge_conflicts": _one(lambda w, s: {"state": "open", "verdict": "outdated"}),
    "knowledge_update_proposals": _one(lambda w, s: {"kind": "add", "status": "proposed"}),
    "org_connectors": _one(
        lambda w, s: {
            "exclusive_project_id": None if s == "org" else w.project[s],
            "serves_as": None,
            "outpost_id": _id(w, "outposts", s),
        }
    ),
    "org_secrets": _secret_names,
    "webhook_deliveries": _one(lambda w, s: {"delivery_id": f"{w.project[s]}:trigger:{token()}"}),
    "budget_alerts": _one(lambda w, s: {"scope": "project", "subject": f"customer-{s}"}),
    "org_egress_rules": _one(
        lambda w, s: {"status": "allowed", "origin": f"org-connector:{w.first('org_connectors', s)['name']}"}
    ),
    "user_sessions": _one(
        lambda w, s: {"kind": "app", "app_installation_id": _id(w, "app_installations", s)}
    ),
    "push_subscriptions": _one(lambda w, s: {"installation_id": _id(w, "app_installations", s)}),
    "object_deletions": _one(lambda w, s: {"key": f"knowledge/{token()}"}),
    "memberships": _one(lambda w, s: {"role": "viewer"}),
    "installation": lambda w, s: [],  # its one row is written at the first start
    "work_item_messages": _one(lambda w, s: {"via": "message"}),
}


def _values(world: World, table: Table, side: str, extra: dict[str, Any]) -> dict[str, Any]:
    owner = world.user["mine" if side == "org" else side]
    values: dict[str, Any] = {}
    for column in table.columns:
        name = column.name
        if name in extra:
            values[name] = extra[name]
            continue
        if name == "org_id":
            values[name] = world.org
        elif name == "project_id":
            values[name] = None if side == "org" else world.project[side]
        elif name == "id" and column.primary_key:
            values[name] = uuid7() if getattr(column.type, "length", None) else int(token())
        elif column.foreign_keys:
            target = next(iter(column.foreign_keys)).column.table.name
            if target == "organizations":
                values[name] = world.org
            elif target == "users":
                values[name] = owner if not column.nullable or name in ("user_id", "owner_user_id") else None
            elif target == "projects":
                values[name] = None if side == "org" else world.project[side]
            elif column.nullable and name not in ("work_item_id", "outpost_id"):
                values[name] = None
            else:
                values[name] = world.first(target, side)[next(iter(column.foreign_keys)).column.name]
        elif name in ("user_id", "owner_user_id"):
            values[name] = owner
        elif column.default is not None or column.server_default is not None:
            continue
        elif column.nullable:
            values[name] = None
        else:
            values[name] = _plain(column)
    return values


def fresh(world: World, table: str, row: dict[str, Any]) -> dict[str, Any]:
    """`row` again under another key and other unique values: what an INSERT of its side would write."""
    model = Base.metadata.tables[table]
    unique = {column.name for column in model.primary_key}
    copy = {name: value for name, value in row.items() if name in model.columns}
    if table in ("users", "projects"):
        other = "email" if table == "users" else "slug"
        copy[other] = f"x{token()}"
    for name in unique:
        if name == "id":
            copy[name] = uuid7() if isinstance(row[name], str) else int(token())
    return copy


#: The tables a column names without a foreign key, which must be seeded before it.
_AFTER = {
    "artifact_heads": ("work_items", "agent_sessions"),
    "tool_offers": ("artifact_heads",),
    "org_secrets": ("org_connectors", "agent_sessions", "runs", "a2a_push_configs", "outpost_calls"),
    "org_egress_rules": ("org_connectors",),
}


def order(wanted: set[str]) -> list[Table]:
    done: list[Table] = []
    seen: set[str] = {"organizations", "users", "projects"}

    def visit(table: Table) -> None:
        if table.name in seen:
            return
        seen.add(table.name)
        for key in table.foreign_keys:
            if not key.parent.nullable or key.parent.name in (
                "work_item_id",
                "outpost_id",
                "head_id",
                "run_id",
            ):
                visit(key.column.table)
        for name in _AFTER.get(table.name, ()):
            visit(Base.metadata.tables[name])
        for name in _NEEDS.get(table.name, ()):
            visit(Base.metadata.tables[name])
        done.append(table)

    for name in sorted(wanted):
        visit(Base.metadata.tables[name])
    return done


#: What an override reads from another table's row.
_NEEDS = {
    "memory_facts": ("memory_stores",),
    "artifacts": ("work_items", "runs", "artifact_heads"),
    "user_sessions": ("app_installations",),
    "push_subscriptions": ("app_installations",),
    "hand_off_receipts": ("runs",),
    "write_batches": ("runs",),
    "org_connectors": ("outposts",),
    "artifact_schedules": ("artifact_heads",),
}


async def seed(session: AsyncSession, walled: set[str]) -> World:
    """Write it all through `session`, which the caller opened on the platform's scope with no project."""
    from tranibor_api.db.models import Organization, Project, User
    from tranibor_api.db.project_wall import WALLS
    from tranibor_api.db.session import name_the_outpost

    world = World()
    org = Organization(slug=world.org_slug, name="A")
    session.add(org)
    await session.flush()
    world.org = org.id
    for side in SIDES:
        user = User(email=f"{side}@customer.test", display_name=side)
        project = Project(
            org_id=org.id,
            slug=f"customer-{side}",
            name=side,
            status="active",
            config={"slug": f"customer-{side}", "org": world.org_slug},
        )
        session.add_all([user, project])
        await session.flush()
        world.user[side], world.project[side] = user.id, project.id
        for table, key in ((User.__table__, user.id), (Project.__table__, project.id)):
            found = await session.execute(select(table).where(table.c.id == key))
            world.rows[table.name, side] = [dict(found.mappings().one())]
    for table in order(walled - {"users", "projects"}):
        sides = (*SIDES, "org") if table.name in WITH_ORG_ROWS else SIDES
        if WALLS[table.name].verdict == "read":
            sides = ("mine",)  # the organisation's: one row is enough, and some tables hold only one
        for side in sides:
            make = OVERRIDES.get(table.name, _one(lambda w, s: {}))
            extras = make(world, side)
            if table.name == "work_items":
                extras = [{}, {}]  # a second one: what a dependency is blocked by
            written = []
            for extra in extras:
                values = _values(world, table, side, extra)
                # The outposts' own rows are written only by a session that names their outpost.
                await name_the_outpost(session, values.get("outpost_id"))
                result = await session.execute(insert(table).values(**values).returning(*table.columns))
                written.append(dict(result.mappings().one()))
                if table.name == "org_secrets" and values["name"].startswith("outpost/"):
                    written[-1]["outpost_id"] = values["name"].split("/")[1]  # not a column: whom to name
            world.rows[table.name, side] = written
    return world
