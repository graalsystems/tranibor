"""A work item has a responsible person, beside its initiator, with a history (S89-75, ADR 0247 §1 and §5).

`work_items` carries who holds the work item (`responsible_user_id`), whether they were only offered it or
accepted it (`responsible_state`), since when and through what (`responsible_since`, `responsible_source`);
`work_item_responsibility` keeps one row per change, under forced row-level security like `work_items`, and
the API's role may only add to it. `WorkItem.responsible` serves the holder, read for a whole page in one
query (`work_item_dtos`), and `initiated_by` stays what the door wrote at birth.

No gesture sets a holder yet (S89-76): these tests write the columns as a gesture will.
"""

from __future__ import annotations

import ast
import pathlib
import re
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
import tranibor_contracts as contracts
from httpx import ASGITransport, AsyncClient
from jsonschema import Draft202012Validator
from sqlalchemy import event, select

from .conftest import login, without_postgres

ROOT = pathlib.Path(__file__).resolve().parents[3]
SINCE = datetime(2026, 11, 27, 9, 30, tzinfo=UTC)

#: The statement that reads the people a page's work items are held by: one, whatever the page's size.
PEOPLE_BY_ID = re.compile(r"\bFROM users\b.*\bWHERE users\.id IN \(", re.DOTALL)


async def _person(email: str, name: str) -> str:
    from tranibor_api.db.models import User
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        user = User(email=email, display_name=name)
        session.add(user)
        await session.flush()
        return str(user.id)


async def _hold(item_id: str, user_id: str | None, state: str | None, source: str | None) -> None:
    """What a gesture of S89-76 writes on the work item: the holder, the state, since when, the source."""
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        row = await session.get(WorkItem, item_id)
        assert row is not None
        row.responsible_user_id = user_id
        row.responsible_state = state
        row.responsible_since = SINCE if user_id else None
        row.responsible_source = source


async def _born(client: AsyncClient, project: dict[str, Any], title: str) -> dict[str, Any]:
    """A work item the console creates, as a person: its initiator is that person (ADR 0077 §2)."""
    pid = project["id"]
    await client.put(f"/api/v1/projects/{pid}/connectors/tracker", json={"type": "internal", "config": {}})
    created = await client.post(f"/api/v1/projects/{pid}/work-items", json={"title": title, "start": False})
    assert created.status_code == 201, created.text
    return dict(created.json())


def _when(value: str) -> datetime:
    """A served date, compared without its zone: SQLite gives back naive dates."""
    return datetime.fromisoformat(value).replace(tzinfo=None)


async def test_a_work_item_shows_its_responsible_person(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    created = await _born(client, project, "Renew the lease")
    assert created["responsible"] is None, "a work item nobody holds names nobody"
    ada = await _person("ada@northwind.dev", "Ada Lovelace")

    await _hold(created["id"], ada, "offered", "assign")
    alone = (await client.get(f"/api/v1/work-items/{created['id']}")).json()
    held = alone["responsible"]
    assert {k: v for k, v in held.items() if k != "since"} == {
        "user_id": ada,
        "email": "ada@northwind.dev",
        "display_name": "Ada Lovelace",
        "state": "offered",
        "source": "assign",
    }
    assert _when(held["since"]) == SINCE.replace(tzinfo=None)
    listed = (await client.get(f"/api/v1/projects/{project['id']}/work-items")).json()["items"]
    assert [entry["responsible"] for entry in listed if entry["id"] == created["id"]] == [held], (
        "a work item reads the same alone and in a page (#2285)"
    )

    await _hold(created["id"], ada, "accepted", "claim")
    accepted = (await client.get(f"/api/v1/work-items/{created['id']}")).json()["responsible"]
    assert (accepted["state"], accepted["source"]) == ("accepted", "claim")

    await _hold(created["id"], None, None, None)
    released = (await client.get(f"/api/v1/work-items/{created['id']}")).json()
    assert released["responsible"] is None, "a released work item names nobody"


async def test_no_gesture_writes_initiated_by(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    """The responsible person is a column of its own: holding a work item leaves its initiator and its
    reporter as the door wrote them (ADR 0077 §2, ADR 0247 §1), and no code of the API writes
    `initiated_by` after birth: a gesture that did would turn this guard red."""
    created = await _born(client, project, "Order chairs")
    door = (created["initiated_by"], created["reporter"])
    assert door[0] == "person:admin@northwind.dev"
    grace = await _person("grace@northwind.dev", "Grace Hopper")
    await _hold(created["id"], grace, "accepted", "claim")
    after = (await client.get(f"/api/v1/work-items/{created['id']}")).json()
    assert (after["initiated_by"], after["reporter"]) == door
    assert after["responsible"]["user_id"] == grace

    writes = []
    for file in sorted((ROOT / "apps/api/src").rglob("*.py")):
        if "migrations" in file.parts:
            continue
        for node in ast.walk(ast.parse(file.read_text(encoding="utf-8"))):
            targets = node.targets if isinstance(node, ast.Assign) else []
            if isinstance(node, ast.AugAssign | ast.AnnAssign):
                targets = [node.target]
            if any(isinstance(t, ast.Attribute) and t.attr == "initiated_by" for t in targets):
                writes.append(f"{file.relative_to(ROOT)}:{node.lineno}")
            called = isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
            if called and node.func.attr == "values" and any(k.arg == "initiated_by" for k in node.keywords):
                writes.append(f"{file.relative_to(ROOT)}:{node.lineno}")
    assert not writes, f"`initiated_by` is written after birth: {writes}"


async def _seed(project: dict[str, Any], people: list[str], prefix: str, count: int) -> dict[str, str | None]:
    """`count` work items titled `<prefix> <n>`: three in four held, by a person cycling over `people`,
    offered or accepted; the fourth held by nobody. Gives each title's holder."""
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope

    holders: dict[str, str | None] = {}
    now = datetime.now(UTC)
    async with session_scope(orgs="*") as session:
        for n in range(count):
            holder = None if n % 4 == 3 else people[n % len(people)]
            item = WorkItem(
                project_id=project["id"],
                tracker_key=f"{prefix.upper()}-{n}",
                title=f"{prefix} {n}",
                state="ready",
                created_at=now - timedelta(minutes=count - n),
                responsible_user_id=holder,
                responsible_state=None if holder is None else ("offered", "accepted")[n % 2],
                responsible_since=None if holder is None else SINCE,
                responsible_source=None if holder is None else ("assign", "claim")[n % 2],
            )
            session.add(item)
            holders[item.title] = holder
    return holders


async def _statements(client: AsyncClient, url: str) -> tuple[list[str], list[dict[str, Any]]]:
    from tranibor_api.db.session import get_engine

    seen: list[str] = []

    def count(conn: Any, cursor: Any, statement: str, *rest: Any) -> None:
        seen.append(statement)

    engine = get_engine().sync_engine
    event.listen(engine, "before_cursor_execute", count)
    try:
        listed = await client.get(url)
    finally:
        event.remove(engine, "before_cursor_execute", count)
    assert listed.status_code == 200, listed.text
    return seen, list(listed.json()["items"])


async def test_a_page_reads_its_responsible_people_in_one_query(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    people = [await _person(f"p{n}@northwind.dev", f"Person {n}") for n in range(5)]
    emails = {uid: f"p{n}@northwind.dev" for n, uid in enumerate(people)}
    small_holders = await _seed(project, people, "small", 4)
    large_holders = await _seed(project, people, "large", 40)
    url = f"/api/v1/projects/{project['id']}/work-items?limit=50"

    small, few = await _statements(client, f"{url}&q=small")
    large, many = await _statements(client, f"{url}&q=large")
    assert (len(few), len(many)) == (4, 40)
    assert len(large) == len(small), (
        f"a page of 40 work items read {len(large)} statements and a page of 4 read {len(small)}: "
        "the responsible people are read once per work item"
    )
    reads = [statement for statement in large if PEOPLE_BY_ID.search(statement)]
    assert len(reads) == 1, f"the responsible people of a page are read in one query, not {len(reads)}"
    for entries, holders in ((few, small_holders), (many, large_holders)):
        for entry in entries:
            holder = holders[entry["title"]]
            if holder is None:
                assert entry["responsible"] is None, entry["title"]
            else:
                assert entry["responsible"]["user_id"] == holder, entry["title"]
                assert entry["responsible"]["email"] == emails[holder], entry["title"]


async def test_the_contract_names_what_the_api_serves(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    """`WorkItem.responsible` is an addition (ADR 0168 §2): optional, nullable, and the DTO answers exactly
    the fields the contract names; its states and sources are the columns' own; the event type and the
    audit actions are named."""
    from tranibor_api.db.models import (
        RESPONSIBILITY_AUDIT_ACTIONS,
        RESPONSIBILITY_GESTURES,
        RESPONSIBLE_SOURCES,
        RESPONSIBLE_STATES,
    )
    from tranibor_api.schemas import ResponsibleDto, WorkItemDto
    from tranibor_contracts import EVENT_TYPES, EventType

    components = contracts.load_openapi()["components"]
    schemas = components["schemas"]
    work_item, responsible = schemas["WorkItem"], schemas["Responsible"]
    assert set(WorkItemDto.model_fields) == set(work_item["properties"])
    assert set(ResponsibleDto.model_fields) == set(responsible["properties"])
    assert "responsible" not in work_item["required"], "an addition is never required (ADR 0168 §2)"
    assert work_item["properties"]["responsible"]["oneOf"] == [
        {"$ref": "#/components/schemas/Responsible"},
        {"type": "null"},
    ]
    assert tuple(responsible["properties"]["state"]["enum"]) == RESPONSIBLE_STATES == ("offered", "accepted")
    assert tuple(responsible["properties"]["source"]["enum"]) == RESPONSIBLE_SOURCES
    assert set(RESPONSIBLE_SOURCES) == {
        "door", "claim", "handover", "assign", "tracker", "trigger", "launch", "event"
    }  # fmt: skip

    created = await _born(client, project, "Book the room")
    ada = await _person("ada@northwind.dev", "Ada Lovelace")
    validator = Draft202012Validator({"components": components, "$ref": "#/components/schemas/WorkItem"})
    validator.validate((await client.get(f"/api/v1/work-items/{created['id']}")).json())
    await _hold(created["id"], ada, "accepted", "claim")
    validator.validate((await client.get(f"/api/v1/work-items/{created['id']}")).json())

    assert EventType.WORKITEM_RESPONSIBLE_CHANGED == "choregos.workitem.responsible_changed"
    assert (
        EVENT_TYPES.check("choregos.workitem.responsible_changed") is EventType.WORKITEM_RESPONSIBLE_CHANGED
    )
    event_schema = contracts.load_schema("event.schema.json")["properties"]["type"]
    assert EventType.WORKITEM_RESPONSIBLE_CHANGED.value in event_schema["description"]
    named = {gesture: f"workitem.responsible.{gesture}" for gesture in RESPONSIBILITY_GESTURES}
    assert named == RESPONSIBILITY_AUDIT_ACTIONS
    assert set(RESPONSIBILITY_GESTURES) >= {"claim", "handover", "assign", "accept", "refuse", "release"}


# ───────────────────── the history, on a REAL PostgreSQL, under forced RLS ─────────────────────


async def _organisations() -> dict[str, dict[str, str]]:
    """`a` and `b`: each an organisation, a project, a work item and a member; and, in `a`, `ua`'s
    personal space with a work item of its own."""
    from tranibor_api.db.models import Membership, Organization, Project, User, WorkItem
    from tranibor_api.db.session import session_scope

    ids: dict[str, dict[str, str]] = {}
    async with session_scope(orgs="*") as session:
        for slug in ("a", "b"):
            org = Organization(slug=slug, name=slug.upper())
            user = User(email=f"u{slug}@{slug}.test", display_name=f"U{slug}")
            session.add_all([org, user])
            await session.flush()
            session.add(Membership(org_id=org.id, user_id=user.id, role="contributor"))
            project = Project(
                org_id=org.id,
                slug="billing-api",
                name="Billing",
                status="active",
                config={"slug": "billing-api"},
            )
            session.add(project)
            await session.flush()
            item = WorkItem(project_id=project.id, tracker_key=f"{slug}-1", title="T", state="ready")
            session.add(item)
            await session.flush()
            ids[slug] = {"org": org.id, "user": user.id, "project": project.id, "item": item.id}
        personal = Project(
            org_id=ids["a"]["org"],
            slug="ua-space",
            name="Ua",
            status="active",
            config={"slug": "ua-space"},
            kind="personal",
            owner_user_id=ids["a"]["user"],
        )
        session.add(personal)
        await session.flush()
        mine = WorkItem(project_id=personal.id, tracker_key="mine-1", title="Mine", state="ready")
        session.add(mine)
        await session.flush()
        ids["personal"] = {"project": personal.id, "item": mine.id, "user": ids["a"]["user"]}
    return ids


def _change(where: dict[str, str], reason: str) -> Any:
    from tranibor_api.db.models import WorkItemResponsibility

    return WorkItemResponsibility(
        work_item_id=where["item"],
        project_id=where["project"],
        from_user_id=None,
        to_user_id=where["user"],
        state="offered",
        gesture="assign",
        source="assign",
        reason=reason,
        by_user_id=where["user"],
        via="cookie",
        at=SINCE,
    )


@without_postgres
async def test_the_history_stays_in_its_organisation_and_is_only_added_to(pg_app: Any) -> None:
    from sqlalchemy import delete, text, update
    from sqlalchemy.exc import DBAPIError
    from tranibor_api.db.models import WorkItem, WorkItemResponsibility
    from tranibor_api.db.session import name_the_user, session_scope

    ids = await _organisations()
    async with session_scope(orgs="*") as session:
        session.add_all(
            [_change(ids["a"], "a's"), _change(ids["b"], "b's"), _change(ids["personal"], "mine")]
        )

    async with session_scope() as session:  # no scope: nothing
        assert (await session.execute(select(WorkItemResponsibility))).scalars().all() == []
    async with session_scope(orgs=["a"]) as session:
        await name_the_user(session, ids["b"]["user"])  # a person of `a` other than the space's owner
        reasons = (await session.execute(select(WorkItemResponsibility.reason))).scalars().all()
        assert reasons == ["a's"], "another organisation's history, and another person's space, are hidden"
    async with session_scope(orgs=["a"]) as session:
        await name_the_user(session, ids["a"]["user"])
        reasons = sorted((await session.execute(select(WorkItemResponsibility.reason))).scalars())
        assert reasons == ["a's", "mine"], "the owner of a personal space reads its history"

    with pytest.raises(DBAPIError, match="row-level security"):
        async with session_scope(orgs=["a"]) as session:
            session.add(_change(ids["b"], "forged"))

    # Only added to: under the platform's own scope, no update and no delete reaches a row.
    async with session_scope(orgs="*") as session:
        changed = await session.execute(update(WorkItemResponsibility).values(reason="rewritten"))
        removed = await session.execute(delete(WorkItemResponsibility))
        assert (changed.rowcount, removed.rowcount) == (0, 0)  # type: ignore[attr-defined]
    async with session_scope(orgs="*") as session:
        reasons = sorted((await session.execute(select(WorkItemResponsibility.reason))).scalars())
        assert reasons == ["a's", "b's", "mine"]
        # A work item's deletion takes its history with it (its foreign key's cascade).
        await session.execute(delete(WorkItem).where(WorkItem.id == ids["b"]["item"]))
    async with session_scope(orgs="*") as session:
        reasons = sorted((await session.execute(select(WorkItemResponsibility.reason))).scalars())
        assert reasons == ["a's", "mine"]
        forced = (
            await session.execute(
                text("SELECT relforcerowsecurity FROM pg_class WHERE relname = 'work_item_responsibility'")
            )
        ).scalar_one()
        assert forced is True


@without_postgres
async def test_a_holder_the_caller_cannot_see_is_served_without_their_address(pg_app: Any) -> None:
    """Under RLS a member of `a` does not see a person of `b` alone: a work item of `a` that such a person
    holds (a state S89-76 refuses to create) still names its holder's id, never another organisation's
    address or name."""
    ids = await _organisations()
    await _hold(ids["a"]["item"], ids["b"]["user"], "offered", "assign")
    async with AsyncClient(transport=ASGITransport(app=pg_app), base_url="http://test") as client:
        await login(client, "admin@a.test")
        served = await client.get(f"/api/v1/work-items/{ids['a']['item']}")
        assert served.status_code == 200, served.text
        held = served.json()["responsible"]
    assert (held["user_id"], held["email"], held["display_name"]) == (ids["b"]["user"], None, None)
