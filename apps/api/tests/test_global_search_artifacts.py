# SPDX-License-Identifier: Apache-2.0
"""The organisation's search finds a person's artifacts (S95-16, ADR 0266, ADR 0295 §8 and §9).

The owner finds those they kept, by the title they have now; a reader finds those shared with them, by the
title they were PUBLISHED under. What the caller would not find in the two lists of the Artifacts page is not
found here either, and nothing in the answer says that it exists: not the title the owner wrote since, not
an artifact nobody shared with them (an administrator included), not one of another organisation, not one
whose grant, whose owner or whose organisation's permission is gone.

The whole module runs a second time on PostgreSQL under row-level security
(`TRANIBOR_TEST_SUITE_ON_POSTGRES=1`), where a reader's session sees a shared head only once it has said who
it is.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Awaitable, Callable, Iterator
from contextlib import AsyncExitStack
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import event, select, update
from tranibor_adapters.fakes import FakeObjectStore

from .kits.person_artifacts import _ids, _rows, _write
from .kits.shared_outputs import KEY, OUTSIDE, a_ticket, mark, output, restricted_base, shared
from .test_knowledge_rights import _as, _checkout, _shape

API = "/api/v1"
OWNER = "dev@northwind.dev"
READER = "reader@northwind.dev"
ORIGIN = "conv-1"

Enter = Callable[..., Awaitable[AsyncClient]]


@pytest.fixture(autouse=True)
def store() -> Iterator[FakeObjectStore]:
    from tranibor_api.object_store import use_object_store

    fake = FakeObjectStore()
    use_object_store(fake)
    yield fake
    use_object_store(None)


@pytest.fixture
async def enter(client: AsyncClient, admin: str) -> AsyncIterator[Enter]:
    """Signs people in, with exactly these memberships, for the length of the test."""
    async with AsyncExitStack() as stack:

        async def entered(email: str, *, org_role: str | None = "viewer", **shape: Any) -> AsyncClient:
            return await stack.enter_async_context(_as(client, email, org_role=org_role, **shape))

        yield entered


async def _artifact(
    store: FakeObjectStore,
    name: str,
    title: str | None,
    *,
    kept: bool = True,
    email: str = OWNER,
    **what: Any,
) -> str:
    """An artifact as the assistant's tools write it, kept as its owner would; its head's id."""
    from tranibor_api.db.models import ArtifactHead
    from tranibor_api.db.session import session_scope
    from tranibor_core import utcnow

    what.setdefault("content", f"# {title}\n")
    what.setdefault("layout", "document")
    head, _ = await _write(store, email, ORIGIN, name, title=title, **what)
    if kept:
        async with session_scope(orgs="*") as session:
            await session.execute(
                update(ArtifactHead).where(ArtifactHead.id == head).values(kept_at=utcnow())
            )
    return head


async def _share(owner: AsyncClient, head: str, subject_type: str = "org", **body: Any) -> str:
    """Shares the artifact; the new grant's id."""
    shared = await owner.post(f"{API}/artifacts/{head}/grants", json={"subject_type": subject_type, **body})
    assert shared.status_code == 201, shared.text
    return str(next(g["id"] for g in shared.json()["grants"] if g["subject_type"] == subject_type))


async def _group(person: AsyncClient, q: str, *, org: str = "northwind", **params: Any) -> dict[str, Any]:
    """What the search answers `person` of artifacts for `q`; an absent kind is an empty group."""
    answer = await person.get(f"{API}/orgs/{org}/search", params={"q": q, **params})
    assert answer.status_code == 200, answer.text
    groups = [group for group in answer.json()["groups"] if group["kind"] == "artifact"]
    assert len(groups) <= 1 and all(group["items"] for group in groups), "an empty kind is absent"
    return dict(groups[0]) if groups else {"items": [], "more": False}


async def _found(person: AsyncClient, q: str, **params: Any) -> list[str]:
    return [hit["key"] for hit in (await _group(person, q, **params))["items"]]


# ───────────────────────── what each is answered ─────────────────────────


async def test_the_owner_finds_their_own_by_the_title_they_have_now(
    enter: Enter, store: FakeObjectStore
) -> None:
    owner = await enter(OWNER, org_role="contributor")
    plan = await _artifact(store, "plan", "Launch plan", layout="slides")
    untitled = await _artifact(store, "launch-notes", None, layout=None)
    emptied = await _artifact(store, "launch-budget", "", layout="sheet")
    await _artifact(store, "other", "Quarterly review")

    group = await _group(owner, "LAUNCH")
    assert group["more"] is False
    hits = {hit.pop("key"): hit for hit in group["items"]}
    assert hits == {
        plan: {
            "kind": "artifact",
            "title": "Launch plan",
            "detail": "slides",
            "project": None,
            "layout": "slides",
        },
        # Without a title an artifact is shown by its name, and found by it.
        untitled: {
            "kind": "artifact",
            "title": "launch-notes",
            "detail": None,
            "project": None,
            "layout": None,
        },
        emptied: {
            "kind": "artifact",
            "title": "launch-budget",
            "detail": "sheet",
            "project": None,
            "layout": "sheet",
        },
    }
    # Found by what it is called on the screen: not by the name a title hides.
    assert await _found(owner, "other") == []
    await _artifact(store, "plan", "Arrival plan", content="# Two\n")
    assert await _found(owner, "Arrival") == [plan] and plan not in await _found(owner, "Launch")


async def test_an_artifact_its_owner_did_not_keep_is_not_found(
    client: AsyncClient, enter: Enter, store: FakeObjectStore
) -> None:
    """The Artifacts page lists what was kept (ADR 0295 §6): the search finds that, and keeping is enough."""
    owner = await enter(OWNER, org_role="contributor")
    head = await _artifact(store, "plan", "Launch plan", kept=False)
    assert await _found(owner, "launch") == []
    assert (await owner.put(f"{API}/artifacts/{head}/keep")).status_code == 200
    assert await _found(owner, "launch") == [head]


async def test_a_reader_finds_what_is_shared_with_them_by_the_title_it_was_published_under(
    enter: Enter, store: FakeObjectStore
) -> None:
    owner = await enter(OWNER, org_role="contributor")
    reader = await enter(READER)
    head = await _artifact(store, "plan", "Launch plan")
    await _share(owner, head, "user", subject=(await _ids(READER))[1])
    (hit,) = (await _group(reader, "launch"))["items"]
    assert hit == {
        "kind": "artifact",
        "key": head,
        "title": "Launch plan",
        "detail": "dev",
        "project": None,
        "layout": None,
    }
    # The result opens the artifact's page: its key is what that page reads it by.
    opened = await reader.get(f"{API}/artifacts/{hit['key']}")
    assert (opened.status_code, opened.json()["title"]) == (200, "Launch plan")

    # The owner writes another version under another title, and does not publish it.
    await _artifact(store, "plan", "Layoffs", content="# Two\n", layout="slides")
    assert await _found(reader, "layoffs") == [], (
        "searching the new title says nothing, that it exists included"
    )
    (still,) = (await _group(reader, "launch"))["items"]
    assert still == hit
    assert await _found(owner, "layoffs") == [head] and await _found(owner, "launch") == []
    # Published, it is the title its readers find.
    published = await owner.post(f"{API}/artifacts/{head}/publish", json={"version": 2})
    assert published.status_code == 200, published.text
    assert await _found(reader, "layoffs") == [head] and await _found(reader, "launch") == []


async def test_a_reader_is_told_a_name_or_nothing_never_an_address(
    enter: Enter, store: FakeObjectStore
) -> None:
    from tranibor_api.db.models import User
    from tranibor_api.db.session import session_scope

    owner = await enter(OWNER, org_role="contributor")
    reader = await enter(READER)
    await _share(owner, await _artifact(store, "plan", None))
    async with session_scope(orgs="*") as session:
        await session.execute(update(User).where(User.email == OWNER).values(display_name=" "))
    answer = await reader.get(f"{API}/orgs/northwind/search", params={"q": "plan"})
    (group,) = answer.json()["groups"]
    assert [(hit["title"], hit["detail"]) for hit in group["items"]] == [("plan", None)]
    assert OWNER not in answer.text and ORIGIN not in answer.text
    # A person named like a layout: the hit says a name and no layout, so neither is taken for the other.
    async with session_scope(orgs="*") as session:
        await session.execute(update(User).where(User.email == OWNER).values(display_name="document"))
    (hit,) = (await _group(reader, "plan"))["items"]
    assert (hit["detail"], hit["layout"]) == ("document", None)
    (own,) = (await _group(owner, "plan"))["items"]
    assert (own["detail"], own["layout"]) == ("document", "document")


# ───────────────────────── who finds nothing ─────────────────────────


async def test_an_artifact_with_no_grant_is_absent_for_everyone_else(
    client: AsyncClient, enter: Enter, store: FakeObjectStore
) -> None:
    await _checkout(client)
    owner = await enter(OWNER, org_role="contributor")
    administrator = await enter("boss@northwind.dev", org_role="org_admin")
    member = await enter(READER)
    of_a_project = await enter("maker@northwind.dev", org_role=None, projects={"checkout-web": "contributor"})
    others = {"the signed-in administrator": client, "another": administrator, "a member": member}
    others["of one project only"] = of_a_project
    head = await _artifact(store, "plan", "Launch plan")
    assert await _found(owner, "launch") == [head]
    for who, person in others.items():
        answer = await person.get(f"{API}/orgs/northwind/search", params={"q": "launch"})
        assert answer.json() == {"q": "launch", "groups": []}, who

    # One grant, to the project: its member finds it, an administrator who reads every project does not.
    grant = await _share(owner, head, "project", subject="checkout-web")
    assert await _found(of_a_project, "launch") == [head]
    assert await _found(administrator, "launch") == await _found(member, "launch") == []
    # Removed, it is not found at the next request.
    assert (await owner.delete(f"{API}/artifacts/{head}/grants/{grant}")).status_code == 204
    assert await _found(of_a_project, "launch") == []
    assert await _found(owner, "launch") == [head]


async def test_the_organisations_setting_stops_what_the_search_finds(
    client: AsyncClient, enter: Enter, store: FakeObjectStore
) -> None:
    owner = await enter(OWNER, org_role="contributor")
    reader = await enter(READER)
    plain = await _artifact(store, "plan", "Launch plan")
    restricted = await _artifact(store, "deals", "Launch deals", restricted=True)
    await _share(owner, plain)
    await _share(owner, restricted, version=1, confirm_restricted=True)
    for setting, expected in (
        ("all", {plain, restricted}),
        ("not_restricted", {plain}),
        ("off", set()),
        ("all", {plain, restricted}),
    ):
        changed = await client.patch(f"{API}/orgs/northwind", json={"artifacts_sharing": setting})
        assert changed.status_code == 200, changed.text
        assert set(await _found(reader, "launch")) == expected, setting
        assert set(await _found(owner, "launch")) == {plain, restricted}, "its owner still finds both"


async def test_an_owner_who_left_is_found_by_nobody_and_finds_nothing(
    client: AsyncClient, enter: Enter, store: FakeObjectStore
) -> None:
    """The memberships are taken away under the grants, which the paths that end one remove as well."""
    await _checkout(client)
    owner = await enter(OWNER, org_role="contributor")
    reader = await enter(READER)
    head = await _artifact(store, "plan", "Launch plan")
    await _share(owner, head)
    assert await _found(reader, "launch") == [head]
    await _shape(OWNER, None, {"checkout-web": "contributor"}, [])
    assert await _found(reader, "launch") == []
    # Left with a project only, they have no list of their own in the organisation (`listMyArtifacts`).
    assert (await owner.get(f"{API}/me/artifacts")).json()["items"] == []
    assert await _found(owner, "launch") == []


async def test_another_organisations_artifacts_are_not_found_in_this_one(
    enter: Enter, store: FakeObjectStore
) -> None:
    """The search is of ONE organisation: a person who belongs to two finds in each what lives there."""
    from tranibor_api.db.models import ArtifactGrant, ArtifactHead, ArtifactRecord, Membership, Organization
    from tranibor_api.db.session import session_scope

    owner = await enter(OWNER, org_role="contributor")
    reader = await enter(READER)
    here, _ = await _ids(OWNER)
    head = await _artifact(store, "plan", "Launch plan")
    await _share(owner, head)
    async with session_scope(orgs="*") as session:
        acme = Organization(slug="acme", name="Acme")
        session.add(acme)
        await session.flush()
        for email in (OWNER, READER):
            session.add(Membership(user_id=(await _ids(email))[1], org_id=acme.id, role="viewer"))
    for person in (owner, reader):
        assert await _found(person, "launch") == [head]
        assert await _found(person, "launch", org="acme") == []
    # The same artifact, moved there with its grant: found there, and no longer here.
    async with session_scope(orgs="*") as session:
        there = (
            await session.execute(select(Organization.id).where(Organization.slug == "acme"))
        ).scalar_one()
        await session.execute(update(ArtifactHead).values(org_id=there))
        await session.execute(update(ArtifactRecord).values(org_id=there))
        await session.execute(
            update(ArtifactGrant).where(ArtifactGrant.org_id == here).values(org_id=there, subject=there)
        )
    for person in (owner, reader):
        assert await _found(person, "launch", org="acme") == [head]
        assert await _found(person, "launch") == []


async def test_the_search_asks_the_one_function(
    enter: Enter, store: FakeObjectStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_api.services import artifact_access

    owner = await enter(OWNER, org_role="contributor")
    reader = await enter(READER)
    head = await _artifact(store, "plan", "Launch plan")
    await _share(owner, head)
    assert await _found(owner, "launch") == await _found(reader, "launch") == [head]
    monkeypatch.setattr(artifact_access, "readable", lambda *_: None)
    assert await _found(owner, "launch") == await _found(reader, "launch") == []


# ───────────────────────── the words, the limit, the cost ─────────────────────────


async def test_a_wildcard_is_the_character_typed(enter: Enter, store: FakeObjectStore) -> None:
    owner = await enter(OWNER, org_role="contributor")
    reader = await enter(READER)
    percent = await _artifact(store, "a", "Up 40% in March")
    underscore = await _artifact(store, "b", "snake_case rules")
    plain = await _artifact(store, "c", "Plain words")
    for head in (percent, underscore, plain):
        await _share(owner, head)
    for person in (owner, reader):
        assert await _found(person, "%") == [percent]
        assert await _found(person, "_") == [underscore]
        assert await _found(person, "40% in") == [percent]
        assert await _found(person, "u%march") == await _found(person, "snake_case_") == []
        assert await _found(person, "\\") == []


async def test_the_group_is_cut_to_the_limit_and_counts_only_what_the_caller_reads(
    client: AsyncClient, enter: Enter, store: FakeObjectStore
) -> None:
    owner = await enter(OWNER, org_role="contributor")
    reader = await enter(READER)
    shared = [await _artifact(store, f"plan-{n}", f"Plan {n}") for n in range(3)]
    for head in shared:
        await _share(owner, head)
    # Two more the reader may not read: one not shared, one whose restricted version the setting now refuses.
    await _artifact(store, "plan-secret", "Plan secret")
    refused = await _artifact(store, "plan-deals", "Plan deals", restricted=True)
    await _share(owner, refused, version=1, confirm_restricted=True)
    changed = await client.patch(f"{API}/orgs/northwind", json={"artifacts_sharing": "not_restricted"})
    assert changed.status_code == 200, changed.text

    group = await _group(reader, "plan", limit=3)
    assert ([hit["key"] for hit in group["items"]], group["more"]) == (shared[::-1], False), (
        "the last published first, and `more` says nothing of what they may not read"
    )
    cut = await _group(reader, "plan", limit=2)
    assert ([hit["key"] for hit in cut["items"]], cut["more"]) == (shared[:0:-1], True)
    assert (
        len((await _group(owner, "plan", limit=5))["items"]),
        len(await _found(owner, "plan", limit=4)),
    ) == (
        5,
        4,
    )
    assert (await _group(owner, "plan", limit=4))["more"] is True
    assert (await _group(owner, "plan", limit=5))["more"] is False

    # One's own and what is shared with them are one group, the latest first: neither hides the other.
    mine = await _artifact(store, "plan-mine", "Plan of mine", email=READER)
    latest = await _artifact(store, "plan-last", "Plan last")
    await _share(owner, latest)
    assert await _found(reader, "plan", limit=3) == [latest, mine, shared[2]]


async def test_the_service_answers_no_more_than_it_was_asked_and_reads_no_more_than_its_bound(
    enter: Enter, store: FakeObjectStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Own and shared are each read up to the limit, then cut together: no owner is looked up for a result
    that is not given."""
    from tranibor_api.db.models import Organization
    from tranibor_api.db.session import name_the_user, session_scope
    from tranibor_api.rbac import Principal, Role
    from tranibor_api.services import person_artifacts

    owner = await enter(OWNER, org_role="contributor")
    await enter(READER)
    for n in range(2):
        await _artifact(store, f"mine-{n}", f"Plan mine {n}", email=READER)
        await _share(owner, await _artifact(store, f"plan-{n}", f"Plan {n}"))
    org_id, reader_id = await _ids(READER)
    principal = Principal(user_id=reader_id, email=READER, org_roles={"northwind": Role.VIEWER})
    async with session_scope(orgs=["northwind"]) as session:
        await name_the_user(session, reader_id)
        organisation = await session.get(Organization, org_id)
        assert organisation is not None
        for limit, expected in ((1, 1), (3, 3), (9, 4)):
            found = await person_artifacts.search_heads(session, principal, organisation, "plan", limit)
            assert len(found) == expected
        monkeypatch.setattr(person_artifacts, "SEARCH_SCAN", 1)
        found = await person_artifacts.search_heads(session, principal, organisation, "plan", 9)
        assert sum(one.access == "reader" for one in found) == 1 and len(found) == 3


async def test_finding_notes_no_read_and_costs_the_same_whatever_is_found(
    enter: Enter, store: FakeObjectStore
) -> None:
    from tranibor_api.db.models import ArtifactRead, AuditLog
    from tranibor_api.db.session import get_engine

    owner = await enter(OWNER, org_role="contributor")
    reader = await enter(READER)
    heads = [await _artifact(store, f"plan-{n}", f"Plan {n}") for n in range(6)]

    async def statements(expected: int) -> int:
        seen: list[str] = []

        def note(_c: Any, _cur: Any, statement: str, *_: Any) -> None:
            if "artifact" in statement or "users.display_name" in statement:
                seen.append(statement)

        engine = get_engine().sync_engine
        event.listen(engine, "before_cursor_execute", note)
        try:
            assert len(await _found(reader, "plan", limit=20)) == expected
        finally:
            event.remove(engine, "before_cursor_execute", note)
        return len(seen)

    await _share(owner, heads[0])
    one = await statements(1)
    for head in heads[1:]:
        await _share(owner, head)
    assert one > 0 and await statements(6) == one
    assert await _rows(ArtifactRead) == []
    assert [row for row in await _rows(AuditLog) if row.action == "artifact.read"] == []


async def test_the_copy_of_a_work_items_output_is_found_by_its_name_until_its_work_item_is_marked(
    client: AsyncClient, project: dict[str, Any], enter: Enter, store: FakeObjectStore
) -> None:
    """A copied output has no title (S95-11): its name is what the page shows and what the search finds. A
    restricted mark put on its work item since closes it to its readers here as it does on its page."""
    await _checkout(client)
    ticket = await a_ticket(project)
    await output(ticket, name="heronledger-report")
    owner = await enter(OWNER)
    reader = await enter(READER, **OUTSIDE)
    head = await shared(owner, ticket, READER, "heronledger-report")
    (hit,) = (await _group(reader, "heronledger"))["items"]
    assert (hit["key"], hit["title"], hit["project"]) == (head, "heronledger-report", None)
    assert await _found(reader, KEY) == [], "a reader is told nothing of the work item"

    await restricted_base(client, OWNER)
    await mark(ticket, "hr")
    assert await _found(reader, "heronledger") == []
    assert (await reader.get(f"{API}/artifacts/{head}")).status_code == 404
