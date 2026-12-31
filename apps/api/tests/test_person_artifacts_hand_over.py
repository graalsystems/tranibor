# SPDX-License-Identifier: Apache-2.0
"""What someone shared goes to one of its readers when they leave the organisation (ADR 0295 §7, amended):
who may hold it, what they receive, what they are told, and what stays the leaver's. Every test runs on
SQLite and, where a PostgreSQL is given, under row-level security."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator
from contextlib import AsyncExitStack, asynccontextmanager
from datetime import timedelta
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, event, select, update
from tranibor_adapters.fakes import FakeObjectStore
from tranibor_adapters.storage import ObjectStoreError
from tranibor_core import utcnow
from tranibor_core.restricted import WITHHELD

from .conftest import login, without_postgres
from .kits.on_postgres import on_postgres  # noqa: F401 - a fixture, asked for by name
from .kits.person_artifacts import _days_go_by, _ids, _revisions, _rows, _the_week_passes, _write

API = "/api/v1"
ORG = f"{API}/orgs/northwind"
ADMIN = "admin@northwind.dev"
OWNER = "dev@northwind.dev"
READER = "reader@northwind.dev"
OTHER = "other@northwind.dev"
ORIGIN = "conv-hand-over"
V1 = "# Launch plan\n\nShip on the first Tuesday of MARMOTFALCON.\n"
V2 = "# Launch plan\n\nShip on the second Tuesday of OCELOTHERON.\n"

Enter = Callable[..., Awaitable[AsyncClient]]


@pytest.fixture(params=["sqlite", pytest.param("postgres", marks=without_postgres)])
def database(request: pytest.FixtureRequest) -> str:
    if request.param == "postgres":
        request.getfixturevalue("on_postgres")
    return str(request.param)


pytestmark = pytest.mark.usefixtures("database")


class Store(FakeObjectStore):
    """Refuses to write once `full`."""

    full = False
    #: Seconds a write takes.
    slow = 0.0
    #: How many writes were asked.
    writes = 0

    async def put(self, key: str, data: bytes, media_type: str) -> str:
        self.writes += 1
        await asyncio.sleep(self.slow)
        if self.full:
            raise ObjectStoreError("no room left")
        return await super().put(key, data, media_type)


@pytest.fixture(autouse=True)
def store() -> Iterator[Store]:
    from tranibor_api.object_store import use_object_store
    from tranibor_api.services import artifact_exports

    fake = Store()
    use_object_store(fake)
    artifact_exports.CACHE.clear()
    yield fake
    use_object_store(None)
    artifact_exports.CACHE.clear()


async def _shape(email: str, org_role: str | None, projects: dict[str, str], groups: list[str]) -> None:
    from tranibor_api.db.models import Membership, Project, User
    from tranibor_api.db.session import session_scope

    org_id, user_id = await _ids(email)
    async with session_scope(orgs="*") as session:
        user = await session.get(User, user_id)
        assert user is not None
        user.groups = groups
        await session.execute(delete(Membership).where(Membership.user_id == user_id))
        if org_role:
            session.add(Membership(user_id=user_id, org_id=org_id, role=org_role))
        for slug, role in projects.items():
            project = (await session.execute(select(Project).where(Project.slug == slug))).scalar_one()
            session.add(Membership(user_id=user_id, org_id=org_id, project_id=project.id, role=role))


@asynccontextmanager
async def _person(
    client: AsyncClient,
    email: str,
    org_role: str | None = "viewer",
    projects: dict[str, str] | None = None,
    groups: list[str] | None = None,
) -> AsyncIterator[AsyncClient]:
    transport = ASGITransport(app=client._transport.app)  # type: ignore[attr-defined]
    async with AsyncClient(transport=transport, base_url="http://test") as other:
        await login(other, email)
        await _shape(email, org_role, projects or {}, groups or [])
        yield other


@pytest.fixture
async def enter(client: AsyncClient, admin: str) -> AsyncIterator[Enter]:
    """Signs people in, the oldest member first: `await enter(email, org_role=..., groups=...)`."""
    async with AsyncExitStack() as stack:

        async def entered(email: str, **shape: Any) -> AsyncClient:
            return await stack.enter_async_context(_person(client, email, **shape))

        yield entered


async def _user_id(email: str) -> str:
    return (await _ids(email))[1]


async def _plan(store: Store, **what: Any) -> str:
    what.setdefault("content", V1)
    what.setdefault("title", "Launch plan")
    head, _ = await _write(store, OWNER, ORIGIN, **what)
    return head


async def _share(owner: AsyncClient, head: str, subject_type: str = "org", **body: Any) -> None:
    shared = await owner.post(f"{API}/artifacts/{head}/grants", json={"subject_type": subject_type, **body})
    assert shared.status_code == 201, shared.text


async def _leaves(client: AsyncClient, email: str = OWNER, query: str = "") -> None:
    removed = await client.delete(f"{ORG}/members/{await _user_id(email)}{query}")
    assert removed.status_code == 204, removed.text


async def _leaves_for_good(client: AsyncClient, email: str = OWNER) -> None:
    await _leaves(client, email)
    await _the_week_passes()


async def _head(head_id: str) -> Any:
    from tranibor_api.db.models import ArtifactHead

    (row,) = await _rows(ArtifactHead, id=head_id)
    return row


async def _left_with(email: str = OWNER) -> list[Any]:
    from tranibor_api.db.models import ArtifactHead

    return await _rows(ArtifactHead, owner_user_id=await _user_id(email))


async def _owner_is(head_id: str, email: str) -> None:
    assert (await _head(head_id)).owner_user_id == await _user_id(email)


async def _not_handed_over(head_id: str) -> None:
    """As before there was a hand-over: still the leaver's, shared with nobody."""
    from tranibor_api.db.models import ArtifactGrant

    row = await _head(head_id)
    assert (row.owner_user_id, row.published_version) == (await _user_id(OWNER), None)
    assert await _rows(ArtifactGrant, head_id=head_id) == []
    assert await _audited("artifact.hand_over") == []


async def _audited(action: str) -> list[Any]:
    from tranibor_api.db.models import AuditLog

    return await _rows(AuditLog, action=action)


# ───────────────────────── what the holder receives ─────────────────────────


async def test_the_holder_receives_the_published_version_and_nothing_else_the_leaver_wrote(
    client: AsyncClient, admin: str, enter: Enter, store: Store
) -> None:
    from tranibor_api.db.models import ArtifactRecord
    from tranibor_api.db.session import session_scope

    owner = await enter(OWNER, org_role="contributor")
    reader = await enter(READER)
    head = await _plan(store)
    async with session_scope(orgs="*") as session:
        await session.execute(
            update(ArtifactRecord)
            .where(ArtifactRecord.head_id == head)
            .values(recipe={"script": "IBISWALRUS"}, checks={"status": "IBISWALRUS"})
        )
    await _share(owner, head, "user", subject=await _user_id(READER))
    await _plan(store, content=V2, title="Draft OCELOTHERON")

    await _leaves_for_good(client)

    await _owner_is(head, READER)
    mine = await reader.get(f"{API}/artifacts/{head}")
    assert mine.status_code == 200 and mine.json()["title"] == "Launch plan", mine.text
    assert (await reader.get(f"{API}/artifacts/{head}/versions/1")).status_code == 200
    assert (await reader.get(f"{API}/artifacts/{head}/versions/2")).status_code == 404
    (held,) = await _revisions(head)
    assert (held.recipe, held.checks, held.run_id) == (None, None, "assistant:")
    assert "OCELOTHERON" not in mine.text

    # The leaver keeps an artifact of their own with everything they wrote, shared with nobody.
    (own,) = await _left_with()
    assert (own.published_version, own.title, own.origin) == (None, "Draft OCELOTHERON", ORIGIN)
    kept = await _revisions(own.id)
    assert [(r.version, bool(r.recipe)) for r in kept] == [(1, True), (2, False)]
    assert (await reader.get(f"{API}/artifacts/{own.id}")).status_code == 404

    (handed,) = await _audited("artifact.hand_over")
    assert (handed.target_id, handed.payload["before"]) == (head, await _user_id(OWNER))
    assert handed.payload["after"] == await _user_id(READER)
    assert "MARMOTFALCON" not in json.dumps(handed.payload)

    # Back in the organisation: what was handed over stays with its holder, and their own is there.
    back = await client.post(f"{ORG}/members", json={"email": OWNER, "role": "contributor"})
    assert back.status_code in (200, 201), back.text
    await _owner_is(head, READER)
    listed = (await owner.get(f"{API}/me/artifacts")).json()["items"]
    assert [item["id"] for item in listed] == [own.id]


async def test_a_file_has_bytes_of_its_own_for_each_so_erasing_one_keeps_the_other(
    client: AsyncClient, admin: str, enter: Enter, store: Store
) -> None:
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import person_artifacts

    owner = await enter(OWNER, org_role="contributor")
    reader = await enter(READER)
    head, _ = await _write(store, OWNER, ORIGIN, "deck", type_="pdf", data=b"%PDF-one")
    await _share(owner, head, "user", subject=await _user_id(READER))
    await _leaves_for_good(client)

    org_id, owner_id = await _ids(OWNER)
    reader_id = await _user_id(READER)
    (held,) = await _revisions(head)
    assert f"/people/{reader_id}/" in held.storage_key
    async with session_scope(orgs="*") as session:
        gone = await person_artifacts.erase_of_space(session, store, org_id, owner_id)
    assert (gone.heads, gone.files) == (1, 1)
    assert await _left_with() == [] and list(store.objects) == [held.storage_key]
    content = await reader.get(f"{API}/artifacts/{head}/versions/1/content")
    assert content.status_code == 200 and content.content == b"%PDF-one"


async def test_a_file_that_cannot_be_copied_is_tried_again_for_a_week_then_unshared(
    client: AsyncClient, admin: str, enter: Enter, store: Store
) -> None:
    owner = await enter(OWNER, org_role="contributor")
    reader = await enter(READER)
    head, _ = await _write(store, OWNER, ORIGIN, "deck", type_="pdf", data=b"%PDF-one")
    await _share(owner, head, "user", subject=await _user_id(READER))
    grants = await _grants_of(head)
    store.full = True
    await _leaves_for_good(client)
    await _the_week_passes(6)
    await _owner_is(head, OWNER)
    assert await _grants_of(head) == grants, "an outage unshares nothing"
    assert not await _reads_it(reader, head), "nor does it make the week longer for the readers"
    await _the_week_passes(1)
    await _not_handed_over(head)
    assert [row.id for row in await _left_with()] == [head]


async def test_a_file_the_store_copies_a_few_days_later_is_handed_over_then(
    client: AsyncClient, admin: str, enter: Enter, store: Store
) -> None:
    owner = await enter(OWNER, org_role="contributor")
    reader = await enter(READER)
    third = await enter("third@northwind.dev")
    head, _ = await _write(store, OWNER, ORIGIN, "deck", type_="pdf", data=b"%PDF-one")
    await _share(owner, head, "user", subject=await _user_id(READER))
    await _share(owner, head, "user", subject=await _user_id("third@northwind.dev"))
    store.full = True
    await _leaves_for_good(client)
    store.full = False
    await _the_week_passes(3)
    await _owner_is(head, READER)
    assert (await reader.get(f"{API}/artifacts/{head}")).status_code == 200
    assert await _reads_it(third, head), "their share was kept"


# ───────────────────────── who may hold it ──────────────────────────────


async def test_only_someone_who_already_read_it_holds_it(
    client: AsyncClient, admin: str, enter: Enter, store: Store
) -> None:
    """Shared with one group: the administrator and an older member are not in it, so neither holds it nor
    reads it, before or after."""
    owner = await enter(OWNER, org_role="contributor", groups=["sales"])
    bystander = await enter(OTHER)
    reader = await enter(READER, groups=["sales"])
    head = await _plan(store)
    await _share(owner, head, "group", subject="sales")
    for person in (client, bystander):
        assert (await person.get(f"{API}/artifacts/{head}")).status_code == 404
    await _leaves_for_good(client)
    await _owner_is(head, READER)
    for person in (client, bystander):
        assert (await person.get(f"{API}/artifacts/{head}")).status_code == 404
    assert (await reader.get(f"{API}/artifacts/{head}/grants")).json()["grants"][0]["created_by"] is None


async def _in_a_group_of_the_table(email: str, slug: str = "sales") -> None:
    """A group the organisation keeps itself (ADR 0160), with that one member."""
    from tranibor_api.db.models import OrgGroup, OrgGroupMember
    from tranibor_api.db.session import session_scope

    org_id, user_id = await _ids(email)
    async with session_scope(orgs="*") as session:
        group = OrgGroup(org_id=org_id, slug=slug, name=slug, source="internal")
        session.add(group)
        await session.flush()
        session.add(OrgGroupMember(org_id=org_id, group_id=group.id, user_id=user_id))


@pytest.fixture
def resolved(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """The address of each member whose rights were resolved, once per resolution, by their address or by
    their id."""
    from tranibor_api.knowledge import on_behalf

    asked: list[str] = []
    by_address = on_behalf.principal_in_org
    by_id = on_behalf.principal_of_member

    async def counted(session: Any, org_id: str, email: str) -> Any:
        asked.append(email)
        return await by_address(session, org_id, email)

    async def counted_by_id(session: Any, org_id: str, user_id: str) -> Any:
        principal = await by_id(session, org_id, user_id)
        asked.append(principal.email if principal is not None else user_id)
        return principal

    monkeypatch.setattr(on_behalf, "principal_in_org", counted)
    monkeypatch.setattr(on_behalf, "principal_of_member", counted_by_id)
    return asked


@pytest.fixture
def statements(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Every statement sent to the database while what a leaver shared is handed over."""
    from tranibor_api.db.session import get_engine
    from tranibor_api.services import person_artifacts

    seen: list[str] = []
    hand_over = person_artifacts.hand_over_shared

    def count(conn: Any, cursor: Any, statement: str, *rest: Any) -> None:
        seen.append(statement)

    async def counted(*args: Any, **kwargs: Any) -> Any:
        engine = get_engine().sync_engine
        event.listen(engine, "before_cursor_execute", count)
        try:
            return await hand_over(*args, **kwargs)
        finally:
            event.remove(engine, "before_cursor_execute", count)

    monkeypatch.setattr(person_artifacts, "hand_over_shared", counted)
    return seen


#: How many members the organisation has besides the people a test names: more than the statements a
#: hand-over that asks nobody sends.
MANY = 40
#: The statements a hand-over of one artifact sends when it asks nobody, however many members there are:
#: the heads, the members, the grants, the published version, and what holding it takes.
ASKING_NOBODY = 8


async def _many_members(count: int = MANY) -> None:
    """Members of the organisation, older than anyone who enters after them, on no project."""
    from tranibor_api.db.models import Membership, User
    from tranibor_api.db.session import session_scope

    org_id, _ = await _ids(ADMIN)
    async with session_scope(orgs="*") as session:
        people = [User(email=f"member{number}@northwind.dev") for number in range(count)]
        session.add_all(people)
        await session.flush()
        session.add_all(Membership(user_id=one.id, org_id=org_id, role="viewer") for one in people)


async def test_when_nobody_can_hold_it_only_those_a_grant_reaches_have_their_rights_resolved(
    client: AsyncClient,
    admin: str,
    enter: Enter,
    store: Store,
    project: dict[str, Any],
    resolved: list[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Two artifacts nobody can hold, each of their readers losing their role at that very moment, which only
    asking them tells: the rights of the four people their grants reach are resolved, once each for both, and
    those of the members no grant reaches are not (each resolution is several queries, with the heads
    held)."""
    from tranibor_api.services import person_artifacts

    async def being_removed(*_: Any) -> bool:
        return False

    slug = project["slug"]
    reached = [f"{how}@northwind.dev" for how in ("named", "claimed", "tabled", "project")]
    owner = await enter(OWNER, org_role="contributor", projects={slug: "contributor"}, groups=["sales"])
    for number in range(6):
        await enter(f"bystander{number}@northwind.dev")
    await enter(reached[0])
    await enter(reached[1], groups=["sales"])
    await enter(reached[2])
    await _in_a_group_of_the_table(reached[2])
    await enter(reached[3], projects={slug: "viewer"})
    # The project's creator holds a role on it: taken away, so that no grant reaches the administrator.
    await _shape(ADMIN, "org_admin", {}, [])
    head = await _plan(store)
    await _share(owner, head, "user", subject=await _user_id(reached[0]))
    await _share(owner, head, "group", subject="sales")
    await _share(owner, head, "project", subject=slug)
    other, _ = await _write(store, OWNER, ORIGIN, name="notes", content=V2, title="Notes")
    await _share(owner, other, "group", subject="sales")
    monkeypatch.setattr(person_artifacts, "_stays_a_member", being_removed)
    await _leaves_for_good(client)
    assert sorted(resolved) == sorted(reached)
    for one in (head, other):
        await _not_handed_over(one)


@pytest.mark.parametrize("carried", ["claimed", "namespaced", "former prefix", "table", "project"])
async def test_whoever_a_grant_reaches_through_a_group_or_a_project_still_holds_it(
    client: AsyncClient,
    admin: str,
    enter: Enter,
    store: Store,
    project: dict[str, Any],
    resolved: list[str],
    carried: str,
) -> None:
    """However the reader carries the group the grant names (the identity provider's claim, bare or
    namespaced under either prefix, or a group of the organisation's own), and for a project's member: they
    are asked, and nobody else is."""
    from tranibor_contracts import wire

    slug = project["slug"]
    claims = {
        "claimed": ["sales"],
        "namespaced": [wire.group("northwind", "sales")],
        "former prefix": [f"{wire.GROUP_PREFIXES[1]}northwind:sales"],
    }
    owner = await enter(OWNER, org_role="contributor", projects={slug: "contributor"}, groups=["sales"])
    await enter(OTHER, groups=[wire.group("contoso", "sales")])  # older, and of another organisation's group
    await enter(
        READER, groups=claims.get(carried, []), projects={slug: "viewer"} if carried == "project" else {}
    )
    if carried == "table":
        await _in_a_group_of_the_table(READER)
    await _shape(ADMIN, "org_admin", {}, [])
    head = await _plan(store)
    if carried == "project":
        await _share(owner, head, "project", subject=slug)
    else:
        await _share(owner, head, "group", subject="sales")
    await _leaves_for_good(client)
    await _owner_is(head, READER)
    assert resolved == [READER]


async def test_an_organisation_that_stopped_sharing_has_no_reader_to_hand_it_to(
    client: AsyncClient, admin: str, enter: Enter, store: Store
) -> None:
    from tranibor_api.db.models import Organization
    from tranibor_api.db.session import session_scope
    from tranibor_core.artifact_sharing import ORG_SETTING

    owner = await enter(OWNER, org_role="contributor")
    await enter(READER)
    head = await _plan(store)
    await _share(owner, head, "user", subject=await _user_id(READER))
    async with session_scope(orgs="*") as session:
        organisation = (await session.execute(select(Organization))).scalar_one()
        organisation.settings = {**(organisation.settings or {}), ORG_SETTING: "off"}
    await _leaves_for_good(client)
    await _not_handed_over(head)


async def _in_a_confidential_project(project: dict[str, Any]) -> None:
    """The discussion `ORIGIN` is the owner's, in the project, which is kept to its members."""
    from tranibor_api.db.models import AgentSessionRecord, Project
    from tranibor_api.db.session import session_scope

    org_id, owner_id = await _ids(OWNER)
    async with session_scope(orgs="*") as session:
        row = (await session.execute(select(Project).where(Project.slug == project["slug"]))).scalar_one()
        row.confidential = True
        session.add(
            AgentSessionRecord(
                id=ORIGIN,
                org_id=org_id,
                project_id=row.id,
                agent_slug="helper",
                agent_version=1,
                user_id=owner_id,
                kind="conversation",
                expires_at=utcnow() + timedelta(days=1),
            )
        )


@pytest.mark.parametrize("a_member_reads", [True, False])
async def test_a_confidential_projects_artifact_goes_to_a_member_of_that_project_only(
    client: AsyncClient,
    admin: str,
    enter: Enter,
    store: Store,
    project: dict[str, Any],
    a_member_reads: bool,
) -> None:
    slug = project["slug"]
    owner = await enter(OWNER, org_role="contributor", projects={slug: "contributor"})
    await enter(OTHER)  # an older reader, through the organisation, on no project
    if a_member_reads:
        await enter(READER, projects={slug: "viewer"})
    await _in_a_confidential_project(project)
    head = await _plan(store)
    await _share(owner, head)
    # The project's creator holds a role on it: taken away, so that the member is the only one.
    await _shape(ADMIN, "org_admin", {}, [])
    await _leaves_for_good(client)
    if a_member_reads:
        await _owner_is(head, READER)
    else:
        await _not_handed_over(head)


@pytest.mark.parametrize("why", ["sharing turned off", "restricted, and restricted sharing turned off"])
async def test_what_the_organisation_lets_nobody_read_is_answered_once_and_no_member_is_asked(
    client: AsyncClient,
    admin: str,
    enter: Enter,
    store: Store,
    resolved: list[str],
    statements: list[str],
    why: str,
) -> None:
    """Shared with the whole organisation, which no longer lets that version be shared: what
    `artifact_access.readable` would answer each member is known before anyone is asked (#4018). Nobody's
    rights are resolved, and the statements do not grow with the members."""
    from tranibor_api.db.models import ArtifactRecord
    from tranibor_api.db.session import session_scope

    await _many_members()
    owner = await enter(OWNER, org_role="contributor")
    reader = await enter(READER)
    head = await _plan(store)
    await _share(owner, head)
    assert await _reads_it(reader, head)
    if why == "sharing turned off":
        await _sharing("off")
    else:
        async with session_scope(orgs="*") as session:
            await session.execute(
                update(ArtifactRecord).where(ArtifactRecord.head_id == head).values(restricted=True)
            )
        await _sharing("not_restricted")
    assert not await _reads_it(reader, head)
    await _leaves_for_good(client)
    await _not_handed_over(head)
    assert resolved == []
    assert 0 < len(statements) <= ASKING_NOBODY < MANY, len(statements)


@pytest.mark.parametrize("a_member_is_left", [False, True])
async def test_a_confidential_projects_artifact_asks_the_members_of_that_project_and_nobody_else(
    client: AsyncClient,
    admin: str,
    enter: Enter,
    store: Store,
    project: dict[str, Any],
    resolved: list[str],
    statements: list[str],
    a_member_is_left: bool,
) -> None:
    """Written in a confidential project and shared with the whole organisation: only a member of that project
    can hold it (ADR 0372), so only they are asked, the youngest of the organisation though they are. With
    none of them left, nobody is asked (#4018)."""
    slug = project["slug"]
    await _many_members()
    owner = await enter(OWNER, org_role="contributor", projects={slug: "contributor"})
    await enter(OTHER)
    if a_member_is_left:
        await enter(READER, projects={slug: "viewer"})
    await _in_a_confidential_project(project)
    head = await _plan(store)
    await _share(owner, head)
    await _shape(ADMIN, "org_admin", {}, [])
    await _leaves_for_good(client)
    if a_member_is_left:
        await _owner_is(head, READER)
        assert resolved == [READER]
    else:
        await _not_handed_over(head)
        assert resolved == []
        assert 0 < len(statements) <= ASKING_NOBODY < MANY, len(statements)


async def test_whose_own_space_a_confidential_artifact_was_written_in_still_holds_it(
    client: AsyncClient, admin: str, enter: Enter, store: Store, resolved: list[str]
) -> None:
    """A space is its owner's by no membership row (ADR 0348 §4): kept to its members, its owner is still
    one of those asked."""
    from tranibor_api.db.models import AgentSessionRecord, Project
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.spaces import PERSONAL, personal_slug

    owner = await enter(OWNER, org_role="contributor")
    await enter(OTHER)
    await enter(READER)
    org_id, owner_id = await _ids(OWNER)
    reader_id = await _user_id(READER)
    async with session_scope(orgs="*") as session:
        await session.execute(delete(Project).where(Project.owner_user_id == reader_id))
        space = Project(
            org_id=org_id,
            slug=personal_slug(reader_id),
            name="A space",
            kind=PERSONAL,
            owner_user_id=reader_id,
            confidential=True,
        )
        session.add(space)
        await session.flush()
        session.add(
            AgentSessionRecord(
                id=ORIGIN,
                org_id=org_id,
                project_id=space.id,
                agent_slug="helper",
                agent_version=1,
                user_id=owner_id,
                kind="conversation",
                expires_at=utcnow() + timedelta(days=1),
            )
        )
    head = await _plan(store)
    await _share(owner, head)
    await _leaves_for_good(client)
    await _owner_is(head, READER)
    assert resolved == [READER]


async def test_nobody_without_a_role_on_the_organisation_nor_a_machine_is_chosen(
    client: AsyncClient, admin: str, enter: Enter, store: Store, project: dict[str, Any]
) -> None:
    """Deactivated or gone: no role on the organisation is left, whatever is left on a project."""
    from tranibor_api.db.models import User
    from tranibor_api.db.session import session_scope

    slug = project["slug"]
    owner = await enter(OWNER, org_role="contributor", projects={slug: "contributor"})
    await enter(OTHER, projects={slug: "viewer"})
    await enter("robot@northwind.dev")
    await enter(READER)
    head = await _plan(store)
    for email, role in ((OTHER, "editor"), ("robot@northwind.dev", "editor"), (READER, "viewer")):
        await _share(owner, head, "user", subject=await _user_id(email), role=role)
    await _shape(OTHER, None, {slug: "viewer"}, [])
    async with session_scope(orgs="*") as session:
        await session.execute(update(User).where(User.email == "robot@northwind.dev").values(is_service=True))
    await _leaves_for_good(client)
    await _owner_is(head, READER)


async def test_whoever_loses_their_role_on_the_organisation_hands_over_though_a_project_keeps_them(
    client: AsyncClient, admin: str, enter: Enter, store: Store, project: dict[str, Any]
) -> None:
    owner = await enter(OWNER, org_role="contributor", projects={project["slug"]: "contributor"})
    reader = await enter(READER)
    head = await _plan(store)
    await _share(owner, head, "user", subject=await _user_id(READER))
    await _leaves_for_good(client)
    await _owner_is(head, READER)
    assert (await reader.get(f"{API}/artifacts/{head}")).status_code == 200


async def test_a_person_who_holds_one_of_the_same_name_is_passed_over(
    client: AsyncClient, admin: str, enter: Enter, store: Store
) -> None:
    """The leaver comes back, writes on in the same discussion, shares and leaves again: whoever holds the
    first cannot hold the second."""
    owner = await enter(OWNER, org_role="contributor")
    await enter(READER)
    head = await _plan(store)
    await _share(owner, head, "user", subject=await _user_id(READER))
    await _leaves_for_good(client)
    (own,) = await _left_with()
    back = await client.post(f"{ORG}/members", json={"email": OWNER, "role": "contributor"})
    assert back.status_code in (200, 201), back.text
    await _share(owner, own.id, "user", subject=await _user_id(READER))
    await _leaves_for_good(client)
    await _not_handed_over_again(own.id)


async def _not_handed_over_again(head_id: str) -> None:
    """No second hand-over, and the pass settled it all the same: it is shared with nobody."""
    assert (await _head(head_id)).owner_user_id == await _user_id(OWNER)
    assert len(await _audited("artifact.hand_over")) == 1
    assert await _grants_of(head_id) == set()


@without_postgres
async def test_someone_being_removed_at_the_same_moment_is_not_chosen(
    database: str, client: AsyncClient, admin: str, enter: Enter, store: Store
) -> None:
    if database != "postgres":
        pytest.skip("SQLite has one writer: two departures never overlap")
    from tranibor_api.db.models import Membership
    from tranibor_api.db.session import session_scope

    owner = await enter(OWNER, org_role="contributor")
    await enter(READER)
    await enter(OTHER)
    head = await _plan(store)
    for email in (READER, OTHER):
        await _share(owner, head, "user", subject=await _user_id(email))
    reader_id = await _user_id(READER)
    await _leaves(client)
    async with session_scope(orgs="*") as leaving:
        await leaving.execute(delete(Membership).where(Membership.user_id == reader_id))
        await asyncio.wait_for(_the_week_passes(), timeout=30)  # not waited for, so no deadlock either
    await _owner_is(head, OTHER)


# ───────────────────────── what ends, and what is said ─────────────────────


@pytest.mark.parametrize("keeps_a_project", [False, True])
async def test_the_schedule_and_the_delegation_of_the_leaver_end_and_their_offer_follows_their_own(
    client: AsyncClient,
    admin: str,
    enter: Enter,
    store: Store,
    project: dict[str, Any],
    keeps_a_project: bool,
) -> None:
    """With a role left on a project, no space freezes: the departure itself stops them."""
    from tranibor_api.db.models import ArtifactSchedule, AssistantInstallation, Delegation, ToolOffer
    from tranibor_api.db.session import session_scope

    roles = {project["slug"]: "contributor"} if keeps_a_project else {}
    owner = await enter(OWNER, org_role="contributor", projects=roles)
    await enter(READER)
    head = await _plan(store)
    await _share(owner, head, "user", subject=await _user_id(READER))
    org_id, owner_id = await _ids(OWNER)
    async with session_scope(orgs="*") as session:
        installation = AssistantInstallation(
            org_id=org_id,
            slug="helper",
            plugin="helper",
            plugin_version="0.1.0",
            manifest_digest="sha256:0",
            assistant_name="helper",
        )
        session.add(installation)
        await session.flush()
        session.add(
            ArtifactSchedule(org_id=org_id, artifact_id=head, owner_user_id=owner_id, cron="0 7 * * 1")
        )
        session.add(
            Delegation(
                org_id=org_id,
                installation_id=installation.id,
                user_id=owner_id,
                task="make",
                needs=[],
                granted_at=utcnow(),
                expires_at=utcnow() + timedelta(days=1),
                manifest_digest="sha256:0",
                artifact_id=head,
            )
        )
        session.add(
            ToolOffer(
                org_id=org_id,
                owner_user_id=owner_id,
                artifact_id=head,
                version=1,
                script_digest="sha256:0",
                recipe={},
                title="A tool",
                description="",
            )
        )
    await _leaves(client)
    (schedule,) = await _rows(ArtifactSchedule)
    assert schedule.enabled is False
    (delegation,) = await _rows(Delegation)
    assert delegation.revoked_at is not None
    await _owner_is(head, OWNER)

    await _the_week_passes()
    (own,) = await _left_with()
    assert await _rows(ArtifactSchedule) == []
    (offer,) = await _rows(ToolOffer)
    assert offer.artifact_id == own.id


async def test_the_page_its_readers_run_keeps_its_records(
    client: AsyncClient, admin: str, enter: Enter, store: Store
) -> None:
    """The channel a page has to the artifact's records waits for its owner to have opened it: what the
    former owner opened stays opened, on the revision the holder has."""
    from tranibor_api.db.models import ArtifactPageOpening
    from tranibor_api.db.session import session_scope

    owner = await enter(OWNER, org_role="contributor")
    await enter(READER)
    head = await _plan(store)
    await _share(owner, head, "user", subject=await _user_id(READER))
    (before,) = await _revisions(head)
    async with session_scope(orgs="*") as session:
        session.add(
            ArtifactPageOpening(org_id=before.org_id, head_id=head, revision_id=before.id, opened_at=utcnow())
        )
    await _leaves_for_good(client)
    (held,) = await _revisions(head)
    (opening,) = await _rows(ArtifactPageOpening)
    assert held.id != before.id and opening.revision_id == held.id


@pytest.mark.parametrize("restricted", [False, True])
async def test_the_holder_is_told_which_artifact_and_why_in_their_language(
    client: AsyncClient, admin: str, enter: Enter, store: Store, restricted: bool
) -> None:
    from tranibor_api.db.models import PersonalNotice
    from tranibor_api.services.notice_words import translated

    owner = await enter(OWNER, org_role="contributor")
    await enter(READER)
    head = await _plan(store, restricted=restricted)
    await _share(
        owner, head, "user", subject=await _user_id(READER), version=1, confirm_restricted=restricted
    )
    await _leaves_for_good(client)
    (notice,) = await _rows(PersonalNotice, kind="artifact_handed_over")
    assert notice.user_id == await _user_id(READER)
    assert notice.payload["url"].endswith(f"/artifacts/{head}")
    said = json.dumps(notice.payload)
    assert "MARMOTFALCON" not in said and OWNER not in said
    french = translated(notice.payload, "fr")
    assert french["title"] == "Un artefact est désormais le vôtre"  # lang: fr-ok
    if restricted:
        assert notice.payload["line"] == WITHHELD and "Launch plan" not in said
    else:
        assert notice.payload["line"].startswith("Launch plan: the person who shared it left")
        assert french["line"].startswith("Launch plan : la personne")  # lang: fr-ok


async def test_the_notice_still_waits_while_the_holder_holds_it(
    client: AsyncClient, admin: str, enter: Enter, store: Store
) -> None:
    from tranibor_api.db.models import ArtifactHead, PersonalNotice, User
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import personal_notices

    owner = await enter(OWNER, org_role="contributor")
    await enter(READER)
    head = await _plan(store)
    await _share(owner, head, "user", subject=await _user_id(READER))
    await _leaves_for_good(client)
    async with session_scope(orgs="*") as session:
        found = await session.execute(
            select(PersonalNotice).where(PersonalNotice.kind == "artifact_handed_over")
        )
        notice = found.scalar_one()
        user = await session.get(User, notice.user_id)
        assert user is not None
        assert await personal_notices._still_waits(session, notice, user)
    async with session_scope(orgs="*") as session:
        notice = (
            await session.execute(select(PersonalNotice).where(PersonalNotice.id == notice.id))
        ).scalar_one()
        user = await session.get(User, notice.user_id)
        assert user is not None
        await session.execute(delete(ArtifactHead).where(ArtifactHead.id == head))
        assert not await personal_notices._still_waits(session, notice, user)


# ───────────────────────── the week before anything changes ─────────────────────


async def _sharing(value: str) -> None:
    from tranibor_api.db.models import Organization
    from tranibor_api.db.session import session_scope
    from tranibor_core.artifact_sharing import ORG_SETTING

    async with session_scope(orgs="*") as session:
        organisation = (await session.execute(select(Organization))).scalar_one()
        organisation.settings = {**(organisation.settings or {}), ORG_SETTING: value}


async def _grants_of(head_id: str) -> set[tuple[str, str]]:
    from tranibor_api.db.models import ArtifactGrant

    return {(g.subject_type, g.subject) for g in await _rows(ArtifactGrant, head_id=head_id)}


async def _reads_it(person: AsyncClient, head: str) -> bool:
    answer = await person.get(f"{API}/artifacts/{head}")
    assert answer.status_code in (200, 404), answer.text
    listed = (await person.get(f"{API}/me/artifacts/shared")).json()["items"]
    assert [item["id"] for item in listed] == ([head] if answer.status_code == 200 else [])
    return answer.status_code == 200


async def _a_shared_plan(client: AsyncClient, enter: Enter, store: Store, **shape: Any) -> Any:
    """(owner, reader, head): shared with the reader in person, and with a group of one other person."""
    shape.setdefault("org_role", "contributor")
    shape.setdefault("groups", ["sales"])  # one shares with a group of one's own
    owner = await enter(OWNER, **shape)
    reader = await enter(READER)
    await enter("third@northwind.dev", groups=["sales"])
    head = await _plan(store)
    await _share(owner, head, "user", subject=await _user_id(READER))
    await _share(owner, head, "group", subject="sales")
    return owner, reader, head


@pytest.mark.parametrize("keeps_a_project", [False, True])
async def test_for_a_week_nothing_changes_hands_and_readers_go_on_reading(
    client: AsyncClient,
    admin: str,
    enter: Enter,
    store: Store,
    project: dict[str, Any],
    keeps_a_project: bool,
) -> None:
    roles = {project["slug"]: "contributor"} if keeps_a_project else {}
    owner, reader, head = await _a_shared_plan(client, enter, store, projects=roles)
    before, grants = await _head(head), await _grants_of(head)

    await _leaves(client)
    await _the_week_passes(6.9)

    row = await _head(head)
    assert (row.owner_user_id, row.published_version) == (before.owner_user_id, 1)
    assert await _grants_of(head) == grants
    assert await _audited("artifact.hand_over") == [] and await _audited("artifact.unshare") == []
    assert await _reads_it(reader, head)
    assert (await reader.get(f"{API}/artifacts/{head}/versions/1")).status_code == 200
    # The leaver reads nothing of it, as before.
    assert (await owner.get(f"{API}/artifacts/{head}")).status_code in (401, 404)


async def test_the_grants_that_name_the_leaver_as_a_reader_go_at_once(
    client: AsyncClient, admin: str, enter: Enter, store: Store
) -> None:
    owner = await enter(OWNER, org_role="contributor")
    head, _ = await _write(store, ADMIN, ORIGIN, "deck", content=V1, title="Deck")
    await _share(client, head, "user", subject=await _user_id(OWNER))
    assert (await owner.get(f"{API}/artifacts/{head}")).status_code == 200
    await _leaves(client)
    assert await _grants_of(head) == set()


@pytest.mark.parametrize("what", ["sharing_turned_off", "reader_left_the_group"])
async def test_what_applies_to_any_reading_applies_during_the_week(
    client: AsyncClient, admin: str, enter: Enter, store: Store, what: str
) -> None:
    owner = await enter(OWNER, org_role="contributor", groups=["sales"])
    reader = await enter(READER, groups=["sales"])
    head = await _plan(store)
    await _share(owner, head, "group", subject="sales")
    await _leaves(client)
    assert await _reads_it(reader, head)
    if what == "sharing_turned_off":
        await _sharing("off")
    else:
        await _shape(READER, "viewer", {}, [])
    assert not await _reads_it(reader, head)
    # ... and whom it may go to is asked when the week is over, not when its owner left.
    await _the_week_passes()
    await _not_handed_over(head)


async def test_the_readers_stop_a_day_after_the_week_should_no_pass_run(
    client: AsyncClient, admin: str, enter: Enter, store: Store
) -> None:
    _owner, reader, head = await _a_shared_plan(client, enter, store)
    await _leaves(client)
    await _days_go_by(7.9)
    assert await _reads_it(reader, head)
    await _days_go_by(0.2)
    assert not await _reads_it(reader, head)


async def test_who_comes_back_after_an_hour_finds_what_they_shared_as_it_was(
    client: AsyncClient, admin: str, enter: Enter, store: Store, project: dict[str, Any]
) -> None:
    from tranibor_api.db.models import ArtifactSchedule
    from tranibor_api.db.session import session_scope

    owner, reader, head = await _a_shared_plan(client, enter, store)
    org_id, owner_id = await _ids(OWNER)
    async with session_scope(orgs="*") as session:
        session.add(
            ArtifactSchedule(org_id=org_id, artifact_id=head, owner_user_id=owner_id, cron="0 7 * * 1")
        )
    grants = await _grants_of(head)

    await _leaves(client)
    await _days_go_by(1 / 24)
    back = await client.post(f"{ORG}/members", json={"email": OWNER, "role": "contributor"})
    assert back.status_code in (200, 201), back.text
    await _the_week_passes(30)

    row = await _head(head)
    assert (row.owner_user_id, row.published_version, row.owner_left_at) == (owner_id, 1, None)
    assert await _grants_of(head) == grants and await _reads_it(reader, head)
    mine = (await owner.get(f"{API}/artifacts/{head}/grants")).json()["grants"]
    assert len(mine) == 2
    (schedule,) = await _rows(ArtifactSchedule)
    assert schedule.enabled is False, "what ran in their name stays stopped"


async def test_a_role_in_a_project_that_ends_later_does_not_start_the_week_again(
    client: AsyncClient, admin: str, enter: Enter, store: Store, project: dict[str, Any]
) -> None:
    roles = {project["slug"]: "contributor"}
    _owner, _reader, head = await _a_shared_plan(client, enter, store, projects=roles)
    await _leaves(client)
    await _days_go_by(5)
    await _leaves(client, query=f"?project={project['slug']}")
    await _the_week_passes(2.1)
    await _owner_is(head, READER)


async def test_an_owner_who_is_gone_and_says_no_date_is_held_a_week_from_the_next_pass(
    client: AsyncClient, admin: str, enter: Enter, store: Store
) -> None:
    """A membership that ended on a path of its own."""
    from tranibor_api.db.models import Membership
    from tranibor_api.db.session import session_scope

    _owner, reader, head = await _a_shared_plan(client, enter, store)
    async with session_scope(orgs="*") as session:
        await session.execute(delete(Membership).where(Membership.user_id == await _user_id(OWNER)))
    assert not await _reads_it(reader, head)
    await _the_week_passes(0)
    await _owner_is(head, OWNER)
    assert (await _head(head)).owner_left_at is not None and await _reads_it(reader, head)
    await _the_week_passes()
    await _owner_is(head, READER)


async def test_a_space_erased_during_the_week_hands_over_first(
    client: AsyncClient, admin: str, enter: Enter, store: Store
) -> None:
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import person_artifacts

    _owner, reader, head = await _a_shared_plan(client, enter, store)
    org_id, owner_id = await _ids(OWNER)
    await _leaves(client)
    async with session_scope(orgs="*") as session:
        await person_artifacts.erase_of_space(session, store, org_id, owner_id)
    assert await _left_with() == []
    await _owner_is(head, READER)
    assert (await reader.get(f"{API}/artifacts/{head}")).status_code == 200


async def test_a_hand_over_that_fails_after_the_copy_leaves_no_file_behind(
    client: AsyncClient, admin: str, enter: Enter, store: Store, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_api.services import person_artifacts

    owner = await enter(OWNER, org_role="contributor")
    await enter(READER)
    head, _ = await _write(store, OWNER, ORIGIN, "deck", type_="pdf", data=b"%PDF-one")
    await _share(owner, head, "user", subject=await _user_id(READER))
    await _leaves(client)
    (original,) = store.objects

    async def fails(*_: Any, **__: Any) -> None:
        raise RuntimeError("the transaction does not commit")

    with monkeypatch.context() as broken:
        broken.setattr(person_artifacts, "_tell_the_holder", fails)
        await _the_week_passes()
    await _owner_is(head, OWNER)
    assert list(store.objects) == [original]

    await _the_week_passes(0)  # the next pass
    await _owner_is(head, READER)
    (held,) = await _revisions(head)
    assert sorted(store.objects) == sorted([original, held.storage_key])


@without_postgres
async def test_two_passes_at_once_hand_over_once(
    database: str, client: AsyncClient, admin: str, enter: Enter, store: Store
) -> None:
    if database != "postgres":
        pytest.skip("SQLite has one writer: two passes never overlap")
    from tranibor_api.services.artifact_grants import settle_departures

    owner = await enter(OWNER, org_role="contributor")
    await enter(READER)
    head, _ = await _write(store, OWNER, ORIGIN, "deck", type_="pdf", data=b"%PDF-one")
    await _share(owner, head, "user", subject=await _user_id(READER))
    await _leaves(client)
    await _days_go_by(8)
    store.slow, store.writes = 0.5, 0
    first, second = await asyncio.wait_for(asyncio.gather(settle_departures(), settle_departures()), 60)
    assert sorted([first, second]) == [0, 1]
    assert len(await _audited("artifact.hand_over")) == 1
    # The second waits and finds nothing to do: it does not try, fail and take its copy back.
    assert store.writes == 1 and len(store.objects) == 2
    await _owner_is(head, READER)


async def test_the_erasure_of_someone_still_a_member_hands_nothing_over(
    client: AsyncClient, admin: str, enter: Enter, store: Store
) -> None:
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import person_artifacts

    _owner, reader, head = await _a_shared_plan(client, enter, store)
    org_id, owner_id = await _ids(OWNER)
    async with session_scope(orgs="*") as session:
        await person_artifacts.erase_of_space(session, store, org_id, owner_id)
    assert await _audited("artifact.hand_over") == []
    assert (await reader.get(f"{API}/artifacts/{head}")).status_code == 404
