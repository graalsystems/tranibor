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
import typing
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
TABLE = "work_item_responsibility"

#: The statement that reads the people a page's work items are held by: one, whatever the page's size.
PEOPLE_BY_ID = re.compile(r"\bFROM users\b.*\bWHERE users\.id IN \(", re.DOTALL)


async def _person(email: str, name: str) -> str:
    """A contributor of `northwind`: a holder is a member of the item's organisation (ADR 0247 §3), and under
    the row-level security of `users` only a member is seen by another member."""
    from tranibor_api.db.models import Membership, Organization, User
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        user = User(email=email, display_name=name)
        session.add(user)
        await session.flush()
        org = (
            await session.execute(select(Organization).where(Organization.slug == "northwind"))
        ).scalar_one()
        session.add(Membership(org_id=org.id, user_id=user.id, role="contributor"))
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
        lines = _initiated_by_writes(ast.parse(file.read_text(encoding="utf-8")))
        writes += [f"{file.relative_to(ROOT)}:{line}" for line in lines]
    assert not writes, f"`initiated_by` is written after birth: {writes}"


#: An SQL statement that sets an `initiated_by` column, written as a string.
SQL_SETS_INITIATED_BY = re.compile(
    r"\bUPDATE\b[^;]*\bSET\b[^;]*\binitiated_by\s*=", re.IGNORECASE | re.DOTALL
)


def _names_initiated_by(node: ast.expr | None) -> bool:
    """A key that names the column: the string `initiated_by`, or a model's `X.initiated_by`."""
    if isinstance(node, ast.Constant):
        return node.value == "initiated_by"
    return isinstance(node, ast.Attribute) and node.attr == "initiated_by"


def _a_run_s_copy(node: ast.AST) -> bool:
    """`run.initiated_by = item.initiated_by`: the run a stage starts copies its work item's initiator (ADR
    0077 §2), the one write of a run's initiator after its constructor: a plain assignment to `run` alone,
    of a name's `initiated_by`. Any other value, an augmented or an annotated assignment, is a rewrite."""
    if not (isinstance(node, ast.Assign) and len(node.targets) == 1):
        return False
    target, value = node.targets[0], node.value
    return (
        isinstance(target, ast.Attribute)
        and isinstance(target.value, ast.Name)
        and target.value.id == "run"
        and isinstance(value, ast.Attribute)
        and value.attr == "initiated_by"
        and isinstance(value.value, ast.Name)
    )


def _initiated_by_writes(tree: ast.AST, *, runs_copy: bool = False) -> list[int]:
    """The lines of `tree` that write an `initiated_by` after birth: an assignment to the attribute, a
    `setattr`, the column handed to `.values()` or `.update()` as a keyword, a dict or a dict spread, and raw
    SQL that sets it. A model's constructor is a birth and is not one; with `runs_copy` (the orchestrator,
    which starts the runs), neither is a run's copy of its work item's initiator (`_a_run_s_copy`)."""
    lines = []
    for node in ast.walk(tree):
        targets = node.targets if isinstance(node, ast.Assign) else []
        if isinstance(node, ast.AugAssign | ast.AnnAssign):
            targets = [node.target]
        written = any(isinstance(t, ast.Attribute) and t.attr == "initiated_by" for t in targets)
        if written and not (runs_copy and _a_run_s_copy(node)):
            lines.append(node.lineno)
        if (
            isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and SQL_SETS_INITIATED_BY.search(node.value)
        ):
            lines.append(node.lineno)
        if not isinstance(node, ast.Call):
            continue
        setattr_call = isinstance(node.func, ast.Name) and node.func.id == "setattr" and len(node.args) > 1
        if setattr_call and _names_initiated_by(node.args[1]):
            lines.append(node.lineno)
        if not (isinstance(node.func, ast.Attribute) and node.func.attr in ("values", "update")):
            continue
        given = [k.value for k in node.keywords if k.arg is None] + list(node.args)
        keys = [key for value in given if isinstance(value, ast.Dict) for key in value.keys]
        if any(k.arg == "initiated_by" for k in node.keywords) or any(_names_initiated_by(k) for k in keys):
            lines.append(node.lineno)
    return lines


#: Each way a line of code could rewrite a work item's initiator after birth, which the guard must see.
INITIATED_BY_WRITES = {
    "an assignment": "item.initiated_by = who",
    "an augmented assignment": "item.initiated_by += who",
    "an annotated assignment": "item.initiated_by: str = who",
    "a keyword of `.values()`": "update(WorkItem).values(initiated_by=who)",
    "a `setattr`": 'setattr(item, "initiated_by", who)',
    "a dict given to `.values()`": 'update(WorkItem).values({"initiated_by": who})',
    "a column given to `.values()`": "update(WorkItem).values({WorkItem.initiated_by: who})",
    "a dict spread into `.values()`": 'update(WorkItem).values(**{"initiated_by": who})',
    "a dict given to `.update()`": 'session.query(WorkItem).update({"initiated_by": who})',
    "raw SQL": 'text("UPDATE work_items SET title = :t, initiated_by = :who WHERE id = :id")',
    "a run's initiator rewritten": "run.initiated_by = who",
    "a run's initiator rewritten from a call": "run.initiated_by = (await lookup(who)).initiated_by",
    "a run's initiator augmented": "run.initiated_by += item.initiated_by",
    "a run's initiator annotated": "run.initiated_by: str = who",
}
#: What writes no work item's initiator after birth: a birth, a read, a run's copy (ADR 0077 §2), prose.
NOT_INITIATED_BY_WRITES = {
    "a birth": 'WorkItem(title="T", initiated_by=initiator("tracker", "sync"))',
    "a read": "who = item.initiated_by",
    "a run's copy of its work item's initiator": "run.initiated_by = item.initiated_by",
    "prose": '"""The door sets initiated_by once; nothing updates it after birth."""',
}


def test_the_guard_sees_every_way_to_write_initiated_by() -> None:
    """`test_no_gesture_writes_initiated_by` reads the code: a `setattr`, a dict handed to `.values()` or
    raw SQL would get past a guard that only looked for `x.initiated_by = ...`; and the orchestrator's scan,
    which lets a run copy its work item's initiator, still sees a run's initiator rewritten. The API starts
    no run by a copy, so its scan lets none through."""
    for runs_copy in (False, True):
        missed = [
            way
            for way, code in INITIATED_BY_WRITES.items()
            if not _initiated_by_writes(ast.parse(code), runs_copy=runs_copy)
        ]
        assert not missed, f"the guard (runs_copy={runs_copy}) does not see: {missed}"
    flagged = [
        way
        for way, code in NOT_INITIATED_BY_WRITES.items()
        if _initiated_by_writes(ast.parse(code), runs_copy=True)
    ]
    assert not flagged, f"the guard flags what writes nothing: {flagged}"
    copy = ast.parse(NOT_INITIATED_BY_WRITES["a run's copy of its work item's initiator"])
    assert _initiated_by_writes(copy), "the API's scan lets no run's copy through"


def test_the_orchestrator_writes_no_initiator_after_birth() -> None:
    """The orchestrator writes through the API's models (ADR 0248 will give it the work owner): it copies a
    work item's initiator onto the run it starts, and writes no work item's."""
    writes = []
    for file in sorted((ROOT / "apps/orchestrator/src").rglob("*.py")):
        lines = _initiated_by_writes(ast.parse(file.read_text(encoding="utf-8")), runs_copy=True)
        writes += [f"{file.relative_to(ROOT)}:{line}" for line in lines]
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
    # The DTO serves every value the columns hold: a source it did not list would answer 500.
    served = ResponsibleDto.model_fields
    assert typing.get_args(served["state"].annotation) == RESPONSIBLE_STATES
    assert typing.get_args(served["source"].annotation) == RESPONSIBLE_SOURCES

    created = await _born(client, project, "Book the room")
    ada = await _person("ada@northwind.dev", "Ada Lovelace")
    validator = Draft202012Validator({"components": components, "$ref": "#/components/schemas/WorkItem"})
    validator.validate((await client.get(f"/api/v1/work-items/{created['id']}")).json())
    await _hold(created["id"], ada, "accepted", "claim")
    validator.validate((await client.get(f"/api/v1/work-items/{created['id']}")).json())

    written = f"{contracts.wire.EVENT_TYPE_PREFIX}workitem.responsible_changed"
    assert written == EventType.WORKITEM_RESPONSIBLE_CHANGED
    assert EVENT_TYPES.check(written) is EventType.WORKITEM_RESPONSIBLE_CHANGED
    event_schema = contracts.load_schema("event.schema.json")["properties"]["type"]
    assert EventType.WORKITEM_RESPONSIBLE_CHANGED.value in event_schema["description"]
    assert RESPONSIBILITY_GESTURES == ("birth", "claim", "handover", "assign", "accept", "refuse", "release")
    assert RESPONSIBILITY_AUDIT_ACTIONS == {
        "birth": "workitem.responsible.birth",
        "claim": "workitem.responsible.claim",
        "handover": "workitem.responsible.handover",
        "assign": "workitem.responsible.assign",
        "accept": "workitem.responsible.accept",
        "refuse": "workitem.responsible.refuse",
        "release": "workitem.responsible.release",
    }, "the audit actions ADR 0247 §5 names, which an audit reader filters on"


#: The operations ADR 0247's contract-change adds (Consequences), each with its path, its verb and the story
#: that serves it (`CONTRACT_ONLY` of `test_contract_conformance.py` until then).
RESPONSIBILITY_OPERATIONS = {
    "claimWorkItem": ("/work-items/{id}/responsible/claim", "post", "S89-76"),
    "offerWorkItem": ("/work-items/{id}/responsible/offer", "post", "S89-76"),
    "acceptWorkItem": ("/work-items/{id}/responsible/accept", "post", "S89-76"),
    "refuseWorkItem": ("/work-items/{id}/responsible/refuse", "post", "S89-76"),
    "releaseWorkItem": ("/work-items/{id}/responsible/release", "post", "S89-76"),
    "listWorkItemResponsibility": ("/work-items/{id}/responsibility", "get", "S89-76"),
    "listMyWorkItems": ("/me/work-items", "get", "S89-80"),
}


def _body(operation: dict[str, Any]) -> dict[str, Any]:
    schemas = contracts.load_openapi()["components"]["schemas"]
    reference = operation["requestBody"]["content"]["application/json"]["schema"]["$ref"]
    found: dict[str, Any] = schemas[reference.rsplit("/", 1)[-1]]
    return found


def test_the_contract_carries_every_gesture_the_record_decides() -> None:
    """ADR 0247, Consequences: one contract-change adds the gestures, the history's route, my work, the
    `responsible` of a creation and of a list, and the pending kind `item_offered`, all new or optional (ADR
    0168 §2), each operation declared before a story serves it (ADR 0001, `CONTRACT_ONLY`)."""
    from tranibor_api.db.models import RESPONSIBILITY_GESTURES, RESPONSIBLE_SOURCES, RESPONSIBLE_STATES

    from .test_contract_conformance import CONTRACT_ONLY

    spec = contracts.load_openapi()
    schemas = spec["components"]["schemas"]
    for operation_id, (path, verb, story) in RESPONSIBILITY_OPERATIONS.items():
        assert path in spec["paths"] and verb in spec["paths"][path], operation_id
        assert spec["paths"][path][verb]["operationId"] == operation_id
        if story == "S89-76":  # served since S89-76: no longer contract-only
            assert operation_id not in CONTRACT_ONLY, f"{operation_id} is served by {story}"
        else:
            assert CONTRACT_ONLY.get(operation_id) == story, f"{operation_id} is served by {story}"
    gestures = {op: spec["paths"][path][verb] for op, (path, verb, _) in RESPONSIBILITY_OPERATIONS.items()}

    # Accepting is the person's own gesture, freshly authenticated (§2); so is a claim that accepts.
    for operation_id in ("acceptWorkItem", "claimWorkItem"):
        assert {"401", "403", "409"} <= set(gestures[operation_id]["responses"]), operation_id
    # A hand-over or an assignment names the person and gives a reason (§4); a refusal's reason is optional,
    # and a release's is asked only when it is not the holder's own.
    offer = _body(gestures["offerWorkItem"])
    assert set(offer["required"]) == {"to", "reason"} and offer["properties"]["reason"]["minLength"] == 1
    assert "422" in gestures["offerWorkItem"]["responses"], "cannot_hold"
    for operation_id in ("refuseWorkItem", "releaseWorkItem"):
        assert not gestures[operation_id]["requestBody"]["required"], operation_id
        assert _body(gestures[operation_id]).get("required", []) == [], operation_id
    for operation_id, operation in gestures.items():
        if operation_id.startswith("list"):
            continue
        answer = operation["responses"]["200"]["content"]["application/json"]["schema"]
        assert answer == {"$ref": "#/components/schemas/WorkItem"}, operation_id

    # The history (§5): one entry per change, paged like every list (ADR 0206), its values the columns'.
    page = gestures["listWorkItemResponsibility"]["responses"]["200"]["content"]["application/json"]["schema"]
    assert page == {"$ref": "#/components/schemas/WorkItemResponsibilityPage"}
    change = schemas["WorkItemResponsibilityChange"]["properties"]
    assert tuple(change["gesture"]["enum"]) == RESPONSIBILITY_GESTURES
    assert tuple(change["state"]["enum"]) == (*RESPONSIBLE_STATES, None)
    assert tuple(change["source"]["enum"]) == (*RESPONSIBLE_SOURCES, None)
    validator = Draft202012Validator(
        {"components": spec["components"], "$ref": "#/components/schemas/WorkItemResponsibilityChange"}
    )
    ada = {"user_id": "u-ada", "email": "ada@northwind.dev", "display_name": "Ada Lovelace"}
    for entry in (
        {"from": None, "to": ada, "state": "offered", "gesture": "birth", "source": "tracker", "by": None,
         "via": "system", "reason": "assigned in the tracker"},
        {"from": ada, "to": ada, "state": "accepted", "gesture": "accept", "source": "assign", "by": ada,
         "via": "cookie", "reason": None},
        {"from": ada, "to": None, "state": None, "gesture": "release", "source": None, "by": ada,
         "via": "surface", "reason": None},
    ):  # fmt: skip
        validator.validate({"id": "c1", "work_item_id": "w1", "at": "2026-11-27T09:30:00Z", **entry})

    # My work (§11): a page of work items, across my organisations and my personal space.
    mine = gestures["listMyWorkItems"]["responses"]["200"]["content"]["application/json"]["schema"]
    assert mine == {"$ref": "#/components/schemas/WorkItemPage"}
    listed = spec["paths"]["/projects/{id}/work-items"]["get"]["parameters"]
    assert "responsible" in {parameter.get("name") for parameter in listed}, "the board's Mine and Unheld"
    # Each door's `responsible` at birth (§7), optional; the pending kind of an offer (§11, ADR 0246).
    creation = schemas["WorkItemCreate"]
    assert "responsible" in creation["properties"] and "responsible" not in creation["required"]
    assert "item_offered" in schemas["PendingItem"]["properties"]["kind"]["enum"]
    # A holder who no longer meets §3's conditions is shown so ("who can no longer hold it"), optionally.
    responsible = schemas["Responsible"]
    assert responsible["properties"]["can_hold"]["type"] == "boolean"
    assert "can_hold" not in responsible["required"]


async def test_a_declared_input_is_refused_until_it_is_served(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    """The contract declares a holder at birth (§7, S89-77) and the board's `responsible` filter (§11,
    S89-80) on operations the API serves today (`CONTRACT_ONLY_INPUTS`). Until each is served the API refuses
    it: a creation that names a holder is not filed with nobody holding it, and a board asked for its Mine
    view is not answered with every work item. `null`, which names nobody, is the contract's default."""
    from .test_contract_conformance import CONTRACT_ONLY_INPUTS

    assert CONTRACT_ONLY_INPUTS == {
        ("createWorkItem", "responsible"): "S89-77",
        ("listWorkItems", "responsible"): "S89-80",
    }, "a story that serves an input removes it from here, with this test's refusal"
    held = await _born(client, project, "Paint the hall")
    url = f"/api/v1/projects/{project['id']}/work-items"
    for named in ("me", "ada@northwind.dev"):
        refused = await client.post(url, json={"title": "Fix the gate", "start": False, "responsible": named})
        assert refused.status_code == 422, refused.text
        assert "responsible" in refused.json()["detail"]
    nobody = await client.post(url, json={"title": "Fix the gate", "start": False, "responsible": None})
    assert nobody.status_code == 201, nobody.text
    assert nobody.json()["responsible"] is None
    titles = [entry["title"] for entry in (await client.get(url)).json()["items"]]
    assert sorted(titles) == ["Fix the gate", "Paint the hall"], "a refused creation files nothing"
    for chosen in ("me", "none", held["id"]):
        filtered = await client.get(url, params={"responsible": chosen})
        assert filtered.status_code == 422, f"responsible={chosen}: {filtered.text}"
        assert "responsible" in filtered.json()["detail"]


async def test_a_redacted_entry_names_nobody(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    """Who holds a marked work item is personal data, as its reporter is (ADR 0114 point B): a member who
    may not read the item sees it listed, and not who holds it; a reader of the base does."""
    from .test_knowledge_rights import _as, _uid
    from .test_restricted_outputs import MEMBER, READER, STRANGER, _marked

    item = await _marked(client, project)
    reader = await _uid(client, READER, **MEMBER)
    await _hold(item["id"], reader, "accepted", "claim")
    url = f"/api/v1/projects/{project['id']}/work-items"
    async with _as(client, STRANGER, **MEMBER) as stranger:
        (entry,) = (await stranger.get(url)).json()["items"]
    assert entry["redacted"] is True
    assert entry["responsible"] is None, "a redacted entry names nobody: not the holder's id, address or name"
    async with _as(client, READER, **MEMBER) as reader_client:
        (entry,) = (await reader_client.get(url)).json()["items"]
    assert entry["redacted"] is False
    assert (entry["responsible"]["user_id"], entry["responsible"]["email"]) == (reader, READER)


#: Writes to `work_items` the database refuses (ADR 0247 §1): a holder named by halves, or a state or a
#: source outside their lists. Each is laid over a whole offer. Each part of `ck_work_items_responsible_named`
#: is the only one that refuses two of them, a holder without it and it without a holder, so that none of
#: the three can be removed with the suite green.
HALF_HOLDERS: dict[str, dict[str, Any]] = {
    "a holder without a state, a date or a source": {
        "responsible_state": None,
        "responsible_since": None,
        "responsible_source": None,
    },
    "a holder without a state": {"responsible_state": None},
    "a holder without a date": {"responsible_since": None},
    "a holder without a source": {"responsible_source": None},
    "a state without a holder": {
        "responsible_user_id": None,
        "responsible_since": None,
        "responsible_source": None,
    },
    "a date without a holder": {
        "responsible_user_id": None,
        "responsible_state": None,
        "responsible_source": None,
    },
    "a source without a holder": {
        "responsible_user_id": None,
        "responsible_state": None,
        "responsible_since": None,
    },
    "a state outside the list": {"responsible_state": "pending"},
    "a source outside the list": {"responsible_source": "rumour"},
}
#: Rows of the history the database refuses (ADR 0247 §2 and §5), each laid over a whole offer an
#: administrator made: a holder named by halves, a value outside the lists, and an acceptance that is not
#: the person's own gesture from their own session (`cookie`, `frame`, `surface`).
FORGED_CHANGES: dict[str, dict[str, Any]] = {
    "a holder without a state": {"state": None},
    "a state without a holder": {"to_user_id": None},
    "a holder without a source": {"source": None},
    "a source without a holder": {"to_user_id": None, "state": None},
    "a state outside the list": {"state": "pending"},
    "a source outside the list": {"source": "rumour"},
    "an acceptance for someone else": {"state": "accepted"},
    "an acceptance nobody made": {"state": "accepted", "by_user_id": None},
    "an acceptance through an API token": {"state": "accepted", "by_user_id": "HOLDER", "via": "api_token"},
    "an acceptance the system made": {"state": "accepted", "by_user_id": "HOLDER", "via": "system"},
}
#: Rows the database keeps: an offer, the person's own acceptance from each session, a release.
KEPT_CHANGES: dict[str, dict[str, Any]] = {
    "an offer through a token": {"via": "api_token"},
    "an offer the system made": {"by_user_id": None, "via": "system"},
    **{
        f"an acceptance from a {via} session": {"state": "accepted", "by_user_id": "HOLDER", "via": via}
        for via in ("cookie", "frame", "surface")
    },
    "a release": {"to_user_id": None, "state": None, "source": None, "gesture": "release"},
}


async def _what_the_database_lets_through(item: str, project: str, holder: str, other: str) -> list[str]:
    """Each refusal of `HALF_HOLDERS` and `FORGED_CHANGES` the database let through, written as the
    application's role, and each row of `KEPT_CHANGES` it refused."""
    from sqlalchemy.exc import IntegrityError
    from tranibor_api.db.models import WorkItem, WorkItemResponsibility
    from tranibor_api.db.session import session_scope

    let_through = []
    whole = {
        "responsible_user_id": holder,
        "responsible_state": "offered",
        "responsible_since": SINCE,
        "responsible_source": "assign",
    }
    for case, over in HALF_HOLDERS.items():
        try:
            async with session_scope(orgs="*") as session:
                row = await session.get(WorkItem, item)
                assert row is not None
                for column, value in (whole | over).items():
                    setattr(row, column, value)
        except IntegrityError:
            continue
        let_through.append(f"work_items: {case}")

    offer = {
        "work_item_id": item,
        "project_id": project,
        "to_user_id": holder,
        "state": "offered",
        "gesture": "assign",
        "source": "assign",
        "by_user_id": other,
        "via": "cookie",
    }

    def change(over: dict[str, Any]) -> WorkItemResponsibility:
        values = offer | {k: holder if v == "HOLDER" else v for k, v in over.items()}
        return WorkItemResponsibility(**values)

    for case, over in FORGED_CHANGES.items():
        try:
            async with session_scope(orgs="*") as session:
                session.add(change(over))
        except IntegrityError:
            continue
        let_through.append(f"work_item_responsibility: {case}")
    for case, over in KEPT_CHANGES.items():
        try:
            async with session_scope(orgs="*") as session:
                session.add(change(over))
        except IntegrityError:
            let_through.append(f"refused, though it must be kept: {case}")
    return let_through


async def test_the_database_keeps_a_holder_whole_and_an_acceptance_the_person_s_own(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    """The schema the API runs on (`create_all` on SQLite, the migrations on PostgreSQL in the suite's
    second run) refuses a holder named by halves, an unknown state or source, and an acceptance anyone but
    the person made, or made from a token (ADR 0247 §1, §2, §5): a gesture that tried would fail, never
    write a row the DTO answers 500 on or a history that says someone accepted for someone else."""
    from tranibor_api.db.models import PERSON_SESSION_CREDENTIALS
    from tranibor_api.decision_session import PERSON_CREDENTIALS

    assert set(PERSON_SESSION_CREDENTIALS) == PERSON_CREDENTIALS, (
        "the check names a person session's credentials"
    )
    created = await _born(client, project, "Fix the boiler")
    holder = await _person("ada@northwind.dev", "Ada Lovelace")
    other = await _person("grace@northwind.dev", "Grace Hopper")
    let_through = await _what_the_database_lets_through(created["id"], project["id"], holder, other)
    assert not let_through, f"the database gets these wrong: {let_through}"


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
    from tranibor_api.db.models import Project, WorkItem, WorkItemResponsibility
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
    # A row of `a`'s project that names `b`'s work item: refused, under `a`'s scope as under the platform's,
    # so a history never names another organisation's work item (ADR 0247 §5, keyed on the item's project).
    for scope in (["a"], "*"):
        with pytest.raises(DBAPIError, match="row-level security"):
            async with session_scope(orgs=scope) as session:
                session.add(_change(ids["a"] | {"item": ids["b"]["item"]}, "crossed"))

    # Only added to: under the platform's own scope, an update is refused and a delete reaches no row.
    for refused in (update(WorkItemResponsibility).values(reason="rewritten"), text("TRUNCATE " + TABLE)):
        with pytest.raises(DBAPIError, match="permission denied"):
            async with session_scope(orgs="*") as session:
                await session.execute(refused)
    async with session_scope(orgs="*") as session:
        removed = await session.execute(delete(WorkItemResponsibility))
        assert removed.rowcount == 0  # type: ignore[attr-defined]
    # Nor once the API's role, which owns the table, lifted the forced row-level security off itself and
    # granted itself `UPDATE` back: the trigger refuses both (ADR 0182's precedent for evidence).
    lifted = (f"ALTER TABLE {TABLE} NO FORCE ROW LEVEL SECURITY", f"GRANT UPDATE ON {TABLE} TO CURRENT_USER")
    for statement in (f"UPDATE {TABLE} SET reason = 'rewritten'", f"DELETE FROM {TABLE}"):
        with pytest.raises(DBAPIError, match="append-only"):
            async with session_scope(orgs="*") as session:
                for lift in lifted:
                    await session.execute(text(lift))
                await session.execute(text(statement))
    async with session_scope(orgs="*") as session:
        reasons = sorted((await session.execute(select(WorkItemResponsibility.reason))).scalars())
        assert reasons == ["a's", "b's", "mine"]
        # A work item's deletion takes its history with it (its foreign key's cascade).
        await session.execute(delete(WorkItem).where(WorkItem.id == ids["b"]["item"]))
    async with session_scope(orgs="*") as session:
        reasons = sorted((await session.execute(select(WorkItemResponsibility.reason))).scalars())
        assert reasons == ["a's", "mine"]
        # And a project's: its history goes, through its own foreign key and through its work items'.
        await session.execute(delete(Project).where(Project.id == ids["personal"]["project"]))
    async with session_scope(orgs="*") as session:
        reasons = sorted((await session.execute(select(WorkItemResponsibility.reason))).scalars())
        assert reasons == ["a's"]
        forced = (
            await session.execute(
                text("SELECT relforcerowsecurity FROM pg_class WHERE relname = 'work_item_responsibility'")
            )
        ).scalar_one()
        assert forced is True


@without_postgres
async def test_the_migrated_schema_keeps_a_holder_whole_and_an_acceptance_the_person_s_own(
    pg_app: Any,
) -> None:
    """The same refusals as `test_the_database_keeps_a_holder_whole_and_an_acceptance_the_person_s_own`,
    on the schema the migrations build, as the application's role: the one a deployment runs on."""
    ids = await _organisations()
    a = ids["a"]
    let_through = await _what_the_database_lets_through(a["item"], a["project"], a["user"], ids["b"]["user"])
    assert not let_through, f"the migrated schema gets these wrong: {let_through}"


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
