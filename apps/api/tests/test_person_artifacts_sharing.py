# SPDX-License-Identifier: Apache-2.0
"""An artifact is shared by grant, and a reader reads its published version (S95-06, ADR 0295 §7 to §11).

The owner shares with a person, a group, a project or the organisation; each member of the subject reads the
ONE published version, its exports and its provenance, and nothing else of the head or of the discussion.
Everyone else is answered 404 on every route, as for an artifact that does not exist. A version written
after sharing stays its owner's until it is published; a removed grant answers 404 at the next request,
whatever was cached. The organisation's setting decides what may be shared, and a restricted version takes a
second confirmation. A person is told once (a link, never a content), and every gesture leaves one audit row.

The whole module runs a second time on PostgreSQL under row-level security
(`TRANIBOR_TEST_SUITE_ON_POSTGRES=1`): there the reader's session is shown the head and its published
revision by the policies of `20261213_1800_artifact_grants`, and nothing else.
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator
from contextlib import AsyncExitStack, asynccontextmanager
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient, Response
from sqlalchemy import select
from tranibor_adapters.fakes import FakeObjectStore

from .conftest import login
from .kits.person_artifacts import DECK, _digest, _ids, _revisions, _rows, _write
from .test_knowledge_rights import _checkout, _shape

API = "/api/v1"
OWNER = "dev@northwind.dev"
READER = "reader@northwind.dev"
OTHER = "other@northwind.dev"
STRANGER = "stranger@acme.dev"
ORIGIN = "conv-secret-origin"
V1 = "# Launch plan\n\nShip on the first Tuesday of MARMOTFALCON.\n"
V2 = "# Launch plan\n\nShip on the second Tuesday of OCELOTHERON.\n"
MADE_FROM = {
    "sources": [
        {
            "kind": "web",
            "ref": {"host": "example.org"},
            "label": "example.org handbook",
            "label_key": None,
            "label_params": None,
            "restricted": False,
        },
        {
            "kind": "connector",
            "ref": {"connector": "crm", "operation": "list_deals"},
            "label": "CRM: deals",
            "label_key": None,
            "label_params": None,
            "restricted": True,
        },
    ],
    "truncated": False,
    "tainted": True,
}
#: What a reader is answered of a shared artifact, and nothing more (ADR 0295 §9).
READER_KEYS = {
    "id",
    "access",
    "title",
    "layout",
    "owner",
    "published_version",
    "published_at",
    "type",
    "media_type",
    "size",
    "restricted",
}
REVISION_KEYS = {
    "name",
    "type",
    "kind",
    "media_type",
    "version",
    "digest",
    "size",
    "produced_by",
    "storage_url",
    "created_at",
    "display",
    "value",
    "handed_by",
    "provenance",
    "restricted",
}

Enter = Callable[..., Awaitable[AsyncClient]]


@pytest.fixture(autouse=True)
def store() -> Iterator[FakeObjectStore]:
    from tranibor_api.object_store import use_object_store
    from tranibor_api.services import artifact_exports

    fake = FakeObjectStore()
    use_object_store(fake)
    artifact_exports.CACHE.clear()
    yield fake
    use_object_store(None)
    artifact_exports.CACHE.clear()


@asynccontextmanager
async def _person(
    client: AsyncClient,
    email: str,
    *,
    org_role: str | None = "viewer",
    projects: dict[str, str] | None = None,
    groups: list[str] | None = None,
    org: str = "northwind",
) -> AsyncIterator[AsyncClient]:
    """A signed-in person with exactly these memberships (the development sign-in adds one of its own)."""
    transport = ASGITransport(app=client._transport.app)  # type: ignore[attr-defined]
    async with AsyncClient(transport=transport, base_url="http://test") as other:
        await login(other, email)
        await _shape(email, org_role, projects or {}, groups or [], org)
        yield other


@pytest.fixture
async def enter(client: AsyncClient, admin: str) -> AsyncIterator[Enter]:
    """Signs people in for the length of the test: `await enter(email, org_role=..., groups=...)`."""
    async with AsyncExitStack() as stack:

        async def entered(email: str, **shape: Any) -> AsyncClient:
            return await stack.enter_async_context(_person(client, email, **shape))

        yield entered


async def _another_organisation(slug: str = "acme") -> str:
    from tranibor_api.db.models import Organization
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        organisation = Organization(slug=slug, name=slug.title())
        session.add(organisation)
        await session.flush()
        return str(organisation.id)


async def _user_id(email: str) -> str:
    return (await _ids(email))[1]


async def _plan(store: FakeObjectStore, email: str = OWNER, content: str = V1, **what: Any) -> str:
    """The owner's artifact `plan`, written as the assistant's tools write it; its head's id."""
    what.setdefault("layout", "document")
    what.setdefault("title", "Launch plan")
    head, _ = await _write(store, email, ORIGIN, content=content, **what)
    return head


async def _share(person: AsyncClient, head: str, subject_type: str = "user", **body: Any) -> Response:
    return await person.post(f"{API}/artifacts/{head}/grants", json={"subject_type": subject_type, **body})


async def _shared_with(owner: AsyncClient, head: str, email: str, **body: Any) -> str:
    """Shares with one person; the grant's id."""
    user_id = await _user_id(email)
    shared = await _share(owner, head, subject=user_id, **body)
    assert shared.status_code == 201, shared.text
    return next(str(g["id"]) for g in shared.json()["grants"] if g["subject"] == user_id)


async def _audited(*actions: str) -> list[Any]:
    from tranibor_api.db.models import AuditLog
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        found = await session.execute(
            select(AuditLog).where(AuditLog.action.like("artifact.%")).order_by(AuditLog.ts)
        )
        return [row for row in found.scalars() if not actions or row.action in actions]


async def _setting(value: str | None) -> None:
    from tranibor_api.db.models import Organization
    from tranibor_api.db.session import session_scope
    from tranibor_core.artifact_sharing import ORG_SETTING

    async with session_scope(orgs="*") as session:
        organisation = (
            await session.execute(select(Organization).where(Organization.slug == "northwind"))
        ).scalar_one()
        settings = dict(organisation.settings or {})
        settings.pop(ORG_SETTING, None)
        if value is not None:
            settings[ORG_SETTING] = value
        organisation.settings = settings


def _reads(head: str, version: int = 1) -> list[str]:
    """Every route a reader reads the published version through."""
    return [
        f"/artifacts/{head}",
        f"/artifacts/{head}/versions/{version}",
        f"/artifacts/{head}/versions/{version}/content",
        f"/artifacts/{head}/versions/{version}/export?format=md",
    ]


async def _refused_everywhere(person: AsyncClient, head: str, grant: str, *, status: int = 404) -> None:
    """`person` is answered `status` on every route of the artifact, learns nothing and changes nothing."""
    for path in _reads(head):
        refused = await person.get(f"{API}{path}")
        assert refused.status_code == status, (path, refused.status_code, refused.text)
        assert "MARMOTFALCON" not in refused.text and "Launch plan" not in refused.text
    await _decides_nothing(person, head, grant, status=status)
    listing = await person.get(f"{API}/me/artifacts/shared")
    if status == 404:
        assert listing.status_code == 200 and listing.json()["items"] == [], listing.text
        mine = await person.get(f"{API}/me/artifacts")
        assert all(item["id"] != head for item in mine.json()["items"])
    else:
        assert listing.status_code == status


async def _decides_nothing(person: AsyncClient, head: str, grant: str, *, status: int = 404) -> None:
    """The owner's gestures are refused `person` as if the artifact did not exist."""
    gestures = [
        ("GET", f"/artifacts/{head}/grants", None),
        ("POST", f"/artifacts/{head}/grants", {"subject_type": "org"}),
        ("DELETE", f"/artifacts/{head}/grants/{grant}", None),
        ("POST", f"/artifacts/{head}/publish", {"version": 1}),
        ("PUT", f"/artifacts/{head}/keep", None),
        ("DELETE", f"/artifacts/{head}/keep", None),
        ("DELETE", f"/artifacts/{head}", None),
    ]
    for method, path, body in gestures:
        refused = await person.request(method, f"{API}{path}", json=body)
        assert refused.status_code == status, (method, path, refused.status_code, refused.text)
        # `instance` is the address the caller asked: what the answer adds to it names nothing
        said = json.dumps({key: value for key, value in refused.json().items() if key != "instance"})
        assert "MARMOTFALCON" not in said and grant not in said and "Launch plan" not in said


# ───────────────────────── the four subjects: who reads, who does not ─────────────────────────


SUBJECTS = {
    # the subject a grant names; who it covers; who it does not, inside the organisation
    "user": {
        "covered": {"org_role": "viewer"},
        "uncovered": [{"org_role": "viewer"}, {"org_role": "org_admin"}],
    },
    "group": {
        "subject": "writers",
        "covered": {"org_role": "viewer", "groups": ["writers"]},
        "uncovered": [
            {"org_role": "viewer", "groups": ["readers"]},
            # namespaced for ANOTHER organisation: not this one's `writers`
            {"org_role": "org_admin", "groups": ["tranibor:acme:writers"]},
        ],
    },
    "project": {
        "subject": "checkout-web",
        # a member of the project and of nothing else in the organisation
        "covered": {"org_role": None, "projects": {"checkout-web": "viewer"}},
        "uncovered": [{"org_role": "viewer"}, {"org_role": "org_admin"}],
    },
    "org": {
        # a member at any level: here of one project only
        "covered": {"org_role": None, "projects": {"checkout-web": "viewer"}},
        "uncovered": [],
    },
}


@pytest.mark.parametrize("subject_type", sorted(SUBJECTS))
async def test_a_grant_lets_the_members_of_its_subject_read_and_nobody_else(
    client: AsyncClient, admin: str, enter: Enter, store: FakeObjectStore, subject_type: str
) -> None:
    """Subject type × (covered member, uncovered member, another organisation's member, nobody signed in) ×
    every route: the covered member reads the published version; everyone else is answered 404 (401 without
    a session) on every route, the owner's gestures included; and the covered member decides nothing."""
    case = SUBJECTS[subject_type]
    await _checkout(client)
    await _another_organisation()
    owner = await enter(OWNER, org_role="contributor", groups=["writers"])
    head = await _plan(store, provenance=MADE_FROM)
    covered = await enter(READER, **case["covered"])
    subject = await _user_id(READER) if subject_type == "user" else case.get("subject")
    shared = await _share(owner, head, subject_type, subject=subject)
    assert shared.status_code == 201, shared.text
    (grant,) = shared.json()["grants"]
    assert (grant["subject_type"], grant["role"]) == (subject_type, "viewer")
    assert shared.json()["published_version"] == 1

    # The covered member reads the published version on every reading route, and finds it shared with them.
    for path in _reads(head):
        read = await covered.get(f"{API}{path}")
        assert read.status_code == 200, (path, read.status_code, read.text)
    assert (await covered.get(f"{API}/artifacts/{head}/versions/1/content")).text == V1
    (listed,) = (await covered.get(f"{API}/me/artifacts/shared")).json()["items"]
    assert (listed["id"], listed["access"], listed["published_version"]) == (head, "reader", 1)
    assert (await covered.get(f"{API}/me/artifacts")).json()["items"] == [], "shared is not owned"
    # ... and decides nothing: sharing, publishing, keeping and erasing are the owner's.
    await _decides_nothing(covered, head, grant["id"])
    assert (await owner.get(f"{API}/me/artifacts/shared")).json()["items"] == [], (
        "its owner's own is not shared WITH them"
    )

    for index, shape in enumerate(case["uncovered"]):
        uncovered = await enter(f"uncovered{index}@northwind.dev", **shape)
        await _refused_everywhere(uncovered, head, grant["id"])
    # The same group name, the same role, in another organisation: a grant never crosses organisations.
    stranger = await enter(STRANGER, org_role="org_admin", groups=["writers"], org="acme")
    await _refused_everywhere(stranger, head, grant["id"])
    transport = ASGITransport(app=client._transport.app)  # type: ignore[attr-defined]
    async with AsyncClient(transport=transport, base_url="http://test") as nobody:
        await _refused_everywhere(nobody, head, grant["id"], status=401)

    # Nothing was changed by the refusals: one grant, version 1 published, the artifact still there.
    after = (await owner.get(f"{API}/artifacts/{head}/grants")).json()
    assert [g["id"] for g in after["grants"]] == [grant["id"]] and after["published_version"] == 1
    assert [row.version for row in await _revisions(head)] == [1]
    assert [row.action for row in await _audited("artifact.erase", "artifact.unshare")] == []


async def test_a_machine_account_named_like_a_reader_reads_nothing() -> None:
    """A reader is a person, a member now: the rule itself, whatever the door."""
    from tranibor_api.db.models import ArtifactGrant, ArtifactHead, ArtifactRecord
    from tranibor_api.rbac import Principal
    from tranibor_api.services.artifact_access import Access, Shared, readable, subjects
    from tranibor_contracts import Role

    head = ArtifactHead(
        id="h", org_id="o1", owner_user_id="ann", origin="c", name="plan", published_version=2
    )
    published = ArtifactRecord(head_id="h", version=2, restricted=False)
    grants = [
        ArtifactGrant(head_id="h", org_id="o1", owner_user_id="ann", subject_type=kind, subject=subject)
        for kind, subject in (("user", "bob"), ("group", "writers"), ("project", "web"), ("org", "o1"))
    ]
    shared = Shared(org="northwind", sharing="all", grants=grants, published=published)
    member = {"northwind": Role.VIEWER}
    bob = Principal(user_id="bob", email="bob@t.test", org_roles=member)
    assert readable(bob, head, shared) is Access.READER
    assert readable(Principal(user_id="ann", email="ann@t.test"), head) is Access.OWNER

    # not a person; not a member; a member of another organisation only; nobody
    machine = Principal(
        user_id="bob", email="bob@t.test", org_roles=member, kind="machine", groups=["writers"]
    )
    left = Principal(user_id="bob", email="bob@t.test", groups=["writers"])
    elsewhere = Principal(user_id="bob", email="bob@t.test", org_roles={"acme": Role.ORG_ADMIN})
    for principal in (machine, left, elsewhere, Principal(user_id="", email="")):
        assert readable(principal, head, shared) is None, principal
        assert subjects(principal, "northwind", "o1") == frozenset()

    # each grant alone covers who it names, and nobody it does not name
    writer = Principal(user_id="eve", email="eve@t.test", org_roles=member, groups=["writers"])
    on_web = Principal(user_id="dan", email="dan@t.test", project_roles={"northwind/web": Role.VIEWER})
    on_api = Principal(user_id="fay", email="fay@t.test", project_roles={"northwind/api": Role.VIEWER})
    plain = Principal(user_id="gil", email="gil@t.test", org_roles=member)
    expected = {
        "user": {"bob"},
        "group": {"eve"},
        "project": {"dan"},
        "org": {"bob", "eve", "dan", "fay", "gil"},
    }
    for grant in grants:
        only = Shared(org="northwind", sharing="all", grants=[grant], published=published)
        reads = {p.user_id for p in (bob, writer, on_web, on_api, plain) if readable(p, head, only)}
        assert reads == expected[grant.subject_type], grant.subject_type

    # a person is named by their id, never by an address that happens to be stored
    by_address = ArtifactGrant(
        head_id="h", org_id="o1", owner_user_id="ann", subject_type="user", subject="bob@t.test"
    )
    assert readable(bob, head, Shared("northwind", "all", [by_address], published)) is None
    # nothing published, a revision that is not the published one, another head's grant, a setting that
    # no longer lets it be shared: nobody reads
    unpublished = ArtifactHead(id="h", org_id="o1", owner_user_id="ann", origin="c", name="plan")
    assert readable(bob, unpublished, shared) is None
    stale = ArtifactRecord(head_id="h", version=1, restricted=False)
    assert readable(bob, head, Shared("northwind", "all", grants, stale)) is None
    foreign = ArtifactGrant(head_id="x", org_id="o1", owner_user_id="ann", subject_type="user", subject="bob")
    assert readable(bob, head, Shared("northwind", "all", [foreign], published)) is None
    assert readable(bob, head, Shared("northwind", "off", grants, published)) is None
    restricted = ArtifactRecord(head_id="h", version=2, restricted=True)
    assert readable(bob, head, Shared("northwind", "not_restricted", grants, restricted)) is None
    assert readable(bob, head, Shared("northwind", "all", grants, restricted)) is Access.READER
    assert readable(bob, head) is None, "without what the door read, only the owner reads"


async def test_a_reader_handed_the_head_still_decides_nothing(
    client: AsyncClient, admin: str, enter: Enter, store: FakeObjectStore
) -> None:
    """Below the routes: the door that hands a head to decide on refuses a reader, and each gesture asks who
    owns again, so a caller that got the head another way shares, unshares, publishes and keeps nothing."""
    from tranibor_api.db.models import ArtifactGrant, ArtifactHead
    from tranibor_api.db.session import session_scope
    from tranibor_api.errors import ApiError
    from tranibor_api.rbac import Principal
    from tranibor_api.services import artifact_grants, person_artifacts
    from tranibor_contracts import Role

    owner = await enter(OWNER, org_role="contributor")
    await enter(READER)
    head_id = await _plan(store)
    grant = await _shared_with(owner, head_id, READER)
    await _plan(store, content=V2)
    reader = Principal(user_id=await _user_id(READER), email=READER, org_roles={"northwind": Role.VIEWER})
    administrator = Principal(user_id="someone", email="a@t.test", org_roles={"northwind": Role.ORG_ADMIN})

    gestures = {
        "the door": lambda session, head, who: person_artifacts.owned_head(session, who, head.id),
        "grants": artifact_grants.grants_of,
        "share": lambda session, head, who: artifact_grants.share(session, head, who, subject_type="org"),
        "unshare": lambda session, head, who: artifact_grants.unshare(session, head, who, grant),
        "publish": lambda session, head, who: artifact_grants.publish(session, head, who, version=2),
        "keep": person_artifacts.keep_head,
        "unkeep": person_artifacts.unkeep_head,
    }
    for who in (reader, administrator):
        for name, gesture in gestures.items():
            async with session_scope(orgs="*") as session:
                head = await session.get(ArtifactHead, head_id)
                assert head is not None
                with pytest.raises(ApiError) as refused:
                    await gesture(session, head, who)
                assert refused.value.status_code == 404, (who.user_id, name)
    after = (await owner.get(f"{API}/artifacts/{head_id}")).json()
    assert (after["published_version"], after["kept"], after["shared"]) == (1, True, True)
    assert [row.id for row in await _rows(ArtifactGrant)] == [grant]
    assert sorted(row.action for row in await _audited()) == ["artifact.keep", "artifact.share"]


async def test_the_owners_gestures_ask_who_owns_whatever_the_one_function_says(
    client: AsyncClient, admin: str, enter: Enter, store: FakeObjectStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With `artifact_access.readable` answering OWNER to everyone, a reader still erases nothing, keeps
    nothing and shares nothing: `owns` is asked beside it, and a wider rule for reading never widens these."""
    from tranibor_api.services import artifact_access

    owner = await enter(OWNER, org_role="contributor")
    reader = await enter(READER)
    head = await _plan(store)
    grant = await _shared_with(owner, head, READER)
    monkeypatch.setattr(artifact_access, "readable", lambda *_: artifact_access.Access.OWNER)
    await _decides_nothing(reader, head, grant)
    monkeypatch.undo()
    assert (await owner.get(f"{API}/artifacts/{head}/grants")).json()["published_version"] == 1
    assert [row.version for row in await _revisions(head)] == [1]


# ───────────────────────── the reader's view: the published version, nothing else ─────────────────────────


async def test_a_reader_reads_the_published_version_its_exports_and_its_provenance_and_nothing_else(
    client: AsyncClient, admin: str, enter: Enter, store: FakeObjectStore
) -> None:
    owner = await enter(OWNER, org_role="contributor")
    reader = await enter(READER)
    await enter(OTHER)
    head = await _plan(store, provenance=MADE_FROM)
    await _write(store, OWNER, ORIGIN, "deck", type_="pptx", data=DECK)  # another artifact, never shared
    grant = await _shared_with(owner, head, READER)
    other_grant = await _shared_with(owner, head, OTHER)
    await _plan(store, content=V2)  # written after sharing: version 2, not published
    owner_id, other_id = await _user_id(OWNER), await _user_id(OTHER)

    read = await reader.get(f"{API}/artifacts/{head}")
    assert read.status_code == 200, read.text
    body = read.json()
    assert set(body) == READER_KEYS | {"revision"}
    assert set(body["revision"]) <= REVISION_KEYS
    assert (body["id"], body["access"], body["title"], body["layout"]) == (
        head,
        "reader",
        "Launch plan",
        "document",
    )
    assert body["owner"] == {"id": owner_id, "display_name": "dev"}
    assert (body["published_version"], body["type"], body["size"]) == (1, "markdown", len(V1.encode()))
    revision = body["revision"]
    assert (revision["version"], revision["digest"]) == (1, _digest(V1.encode()))
    assert {v for k, v in revision["produced_by"].items() if k != "run_id"} == {None}
    assert revision["produced_by"]["run_id"] == "assistant", "an assistant, and not in which discussion"
    assert revision["storage_url"] is None and revision["created_at"]
    assert revision["provenance"] == MADE_FROM and revision["restricted"] is False

    alone = await reader.get(f"{API}/artifacts/{head}/versions/1")
    assert alone.status_code == 200 and alone.json() == revision
    content = await reader.get(f"{API}/artifacts/{head}/versions/1/content")
    assert content.status_code == 200 and content.text == V1
    source = await reader.get(f"{API}/artifacts/{head}/versions/1/export", params={"format": "md"})
    assert source.status_code == 200 and source.text == V1
    docx = await reader.get(f"{API}/artifacts/{head}/versions/1/export", params={"format": "docx"})
    assert docx.status_code == 200 and docx.content.startswith(b"PK"), "its exports too"
    listing = await reader.get(f"{API}/me/artifacts/shared")
    (listed,) = listing.json()["items"]
    assert set(listed) == READER_KEYS and listed == {k: v for k, v in body.items() if k != "revision"}

    # Nothing else: every answer the reader gets, bodies and headers, serialised and searched.
    unpublished = _digest(V2.encode())
    for answer in (read, alone, content, source, listing):
        told = answer.text + json.dumps(dict(answer.headers))
        assert ORIGIN not in told, "not the discussion that wrote it"
        assert "OCELOTHERON" not in told and unpublished not in told, "not the unpublished version"
        assert grant not in told and other_grant not in told and other_id not in told, "not who else reads"
        for key in ('"origin"', '"origin_exists"', '"kept"', '"kept_at"', '"versions"', '"version": 2'):
            assert key not in told and key.replace(": ", ":") not in told, key
        assert '"grants"' not in told and '"shared"' not in told and OTHER not in told

    # A version that is not the published one is answered as an artifact that does not exist, whether the
    # artifact has it (2) or not (9): the reader does not learn that a later version was written.
    for route in ("", "/content", "/export"):
        exists = await reader.get(f"{API}/artifacts/{head}/versions/2{route}")
        missing = await reader.get(f"{API}/artifacts/{head}/versions/9{route}")
        assert (exists.status_code, missing.status_code) == (404, 404), route
        said = [{k: v for k, v in r.json().items() if k != "instance"} for r in (exists, missing)]
        assert said[0] == said[1], route
    # ... while its owner reads both, with the discussion, and sees what is published and what is not.
    mine = (await owner.get(f"{API}/artifacts/{head}")).json()
    assert (mine["access"], mine["origin"], mine["version"], mine["published_version"]) == (
        "owner",
        ORIGIN,
        2,
        1,
    )
    assert mine["shared"] is True and mine["kept"] is True
    assert [v["version"] for v in mine["versions"]["items"]] == [2, 1]
    assert mine["versions"]["items"][0]["produced_by"]["run_id"] == f"assistant:{ORIGIN}"
    assert (await owner.get(f"{API}/artifacts/{head}/versions/2/content")).text == V2


async def test_a_version_written_after_sharing_is_not_read_until_the_owner_publishes_it(
    client: AsyncClient, admin: str, enter: Enter, store: FakeObjectStore
) -> None:
    owner = await enter(OWNER, org_role="contributor")
    reader = await enter(READER)
    head = await _plan(store)
    await _shared_with(owner, head, READER)
    await _plan(store, content=V2)

    assert (await reader.get(f"{API}/artifacts/{head}")).json()["published_version"] == 1
    assert (await reader.get(f"{API}/artifacts/{head}/versions/1/content")).text == V1
    assert (await reader.get(f"{API}/artifacts/{head}/versions/2/content")).status_code == 404
    (listed,) = (await owner.get(f"{API}/me/artifacts")).json()["items"]
    assert (listed["version"], listed["published_version"], listed["shared"]) == (2, 1, True)
    before = (await reader.get(f"{API}/me/artifacts/shared")).json()["items"][0]["published_at"]

    published = await owner.post(f"{API}/artifacts/{head}/publish", json={"version": 2})
    assert published.status_code == 200, published.text
    assert (published.json()["version"], published.json()["published_version"]) == (2, 2)
    now = (await reader.get(f"{API}/artifacts/{head}")).json()
    assert (now["published_version"], now["revision"]["digest"]) == (2, _digest(V2.encode()))
    assert now["published_at"] >= before
    assert (await reader.get(f"{API}/artifacts/{head}/versions/2/content")).text == V2
    assert (await reader.get(f"{API}/artifacts/{head}/versions/1/content")).status_code == 404, (
        "the reader reads ONE version: the earlier one is no longer theirs"
    )

    # Publishing is the owner's own gesture: the same version again changes nothing, an unknown one is 404,
    # and going back is allowed.
    again = await owner.post(f"{API}/artifacts/{head}/publish", json={"version": 2})
    assert again.status_code == 200
    assert (await owner.post(f"{API}/artifacts/{head}/publish", json={"version": 7})).status_code == 404
    assert (await owner.post(f"{API}/artifacts/{head}/publish", json={"version": 0})).status_code == 422
    back = await owner.post(f"{API}/artifacts/{head}/publish", json={"version": 1})
    assert back.status_code == 200 and back.json()["published_version"] == 1
    moves = [(row.payload["previous"], row.payload["version"]) for row in await _audited("artifact.publish")]
    assert moves == [(1, 2), (2, 1)], "one row per real change, none for the version already published"


async def test_the_first_share_publishes_and_keeps_and_a_later_one_adds_a_reader(
    client: AsyncClient, admin: str, enter: Enter, store: FakeObjectStore
) -> None:
    owner = await enter(OWNER, org_role="contributor")
    await enter(READER)
    await enter(OTHER)
    head = await _plan(store)
    await _plan(store, content=V2)
    before = (await owner.get(f"{API}/artifacts/{head}")).json()
    assert (before["shared"], before["published_version"], before["kept"]) == (False, None, False)
    empty = (await owner.get(f"{API}/artifacts/{head}/grants")).json()
    assert empty == {"sharing": "all", "published_version": None, "published_at": None, "grants": []}
    refused = await owner.post(f"{API}/artifacts/{head}/publish", json={"version": 1})
    assert (refused.status_code, refused.json()["code"]) == (409, "not_shared")
    unknown = await _share(owner, head, subject=await _user_id(READER), version=5)
    assert unknown.status_code == 404, "a version the artifact does not have"

    # The first share publishes the version asked for (the latest by default) and keeps the artifact.
    first = await _share(owner, head, subject=READER, version=1)
    assert first.status_code == 201, first.text
    told = first.json()
    assert (told["published_version"], len(told["grants"])) == (1, 1) and told["published_at"]
    assert told["grants"][0] == {
        "id": told["grants"][0]["id"],
        "subject_type": "user",
        "subject": await _user_id(READER),
        "display": "reader",
        "role": "viewer",
        "created_by": OWNER,
        "created_at": told["grants"][0]["created_at"],
    }, "an address names a member, and the grant stores their id"
    after = (await owner.get(f"{API}/artifacts/{head}")).json()
    assert (after["shared"], after["published_version"], after["kept"]) == (True, 1, True)
    assert after["updated_at"] == before["updated_at"], "sharing is not writing"

    # A later share adds a reader of the version already published; another version is its own gesture.
    other = await _share(owner, head, subject=await _user_id(OTHER), version=2)
    assert (other.status_code, other.json()["code"], other.json()["published_version"]) == (
        409,
        "already_published",
        1,
    )
    second = await _share(owner, head, subject=await _user_id(OTHER))
    assert second.status_code == 201 and second.json()["published_version"] == 1
    assert sorted(g["display"] for g in second.json()["grants"]) == ["other", "reader"]
    kept = [row.payload.get("why") for row in await _audited("artifact.keep")]
    assert kept == ["shared"], "kept once, by the first share"


async def test_a_removed_grant_answers_404_at_the_next_request_whatever_is_cached(
    client: AsyncClient, admin: str, enter: Enter, store: FakeObjectStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_api.services import artifact_exports

    rendered: list[str] = []
    real = artifact_exports.render_in_child

    async def counted(markdown: str, extension: str, **how: Any) -> bytes:
        rendered.append(extension)
        return await real(markdown, extension, **how)

    monkeypatch.setattr(artifact_exports, "render_in_child", counted)
    owner = await enter(OWNER, org_role="contributor")
    reader = await enter(READER)
    other = await enter(OTHER)
    head = await _plan(store)
    grant = await _shared_with(owner, head, READER)
    await _shared_with(owner, head, OTHER)
    export = f"{API}/artifacts/{head}/versions/1/export?format=docx"
    warm = await reader.get(export)
    assert warm.status_code == 200 and rendered == [".docx"]
    assert (await reader.get(export)).content == warm.content and rendered == [".docx"], "served from memory"

    assert (await owner.delete(f"{API}/artifacts/{head}/grants/unknown")).status_code == 404
    removed = await owner.delete(f"{API}/artifacts/{head}/grants/{grant}")
    assert removed.status_code == 204, removed.text
    for path in (*_reads(head), f"/artifacts/{head}/versions/1/export?format=docx"):
        gone = await reader.get(f"{API}{path}")
        assert gone.status_code == 404, (path, gone.status_code)
        assert "MARMOTFALCON" not in gone.text
    assert (await reader.get(f"{API}/me/artifacts/shared")).json()["items"] == []
    # The memory is still warm, and still serves who may read: the refusal was decided before it was read.
    assert (await other.get(export)).content == warm.content and rendered == [".docx"]
    assert (await owner.delete(f"{API}/artifacts/{head}/grants/{grant}")).status_code == 404, "already gone"

    # Removing the last grant publishes nothing to nobody; the artifact stays kept, and a share publishes
    # the latest again.
    await _plan(store, content=V2)
    (last,) = (await owner.get(f"{API}/artifacts/{head}/grants")).json()["grants"]
    assert (await owner.delete(f"{API}/artifacts/{head}/grants/{last['id']}")).status_code == 204
    assert (await other.get(f"{API}/artifacts/{head}")).status_code == 404
    mine = (await owner.get(f"{API}/artifacts/{head}")).json()
    assert (mine["shared"], mine["published_version"], mine["kept"]) == (False, None, True)
    again = await _share(owner, head, subject=await _user_id(READER))
    assert again.status_code == 201 and again.json()["published_version"] == 2
    assert (await reader.get(f"{API}/artifacts/{head}/versions/2/content")).text == V2
    remaining = [row.payload["remaining"] for row in await _audited("artifact.unshare")]
    assert remaining == [1, 0]


async def test_an_erased_artifact_takes_its_grants_and_its_readers_get_404(
    client: AsyncClient, admin: str, enter: Enter, store: FakeObjectStore
) -> None:
    from tranibor_api.db.models import ArtifactGrant, ArtifactRead

    owner = await enter(OWNER, org_role="contributor")
    reader = await enter(READER)
    head = await _plan(store)
    await _shared_with(owner, head, READER)
    await _share(owner, head, "org")
    assert (await reader.get(f"{API}/artifacts/{head}")).status_code == 200
    assert len(await _rows(ArtifactGrant)) == 2 and len(await _rows(ArtifactRead)) == 1

    assert (await owner.delete(f"{API}/artifacts/{head}")).status_code == 204
    for path in _reads(head):
        assert (await reader.get(f"{API}{path}")).status_code == 404, path
    assert (await reader.get(f"{API}/me/artifacts/shared")).json()["items"] == []
    assert await _rows(ArtifactGrant) == [] and await _rows(ArtifactRead) == [], "no grant is left dangling"
    (erased,) = await _audited("artifact.erase")
    assert erased.target_id == head and "MARMOTFALCON" not in json.dumps(erased.payload)


async def test_a_reader_who_leaves_the_organisation_reads_nothing(
    client: AsyncClient, admin: str, enter: Enter, store: FakeObjectStore
) -> None:
    """Membership is read at every request: a grant that still names a person who left opens nothing, for
    a person grant as for the organisation's."""
    owner = await enter(OWNER, org_role="contributor")
    reader = await enter(READER)
    head = await _plan(store)
    await _shared_with(owner, head, READER)
    await _share(owner, head, "org")
    assert (await reader.get(f"{API}/artifacts/{head}")).status_code == 200
    await _another_organisation()
    await _shape(READER, "org_admin", {}, [], "acme")
    for path in _reads(head):
        assert (await reader.get(f"{API}{path}")).status_code == 404, path
    assert (await reader.get(f"{API}/me/artifacts/shared")).json()["items"] == []


async def test_a_deleted_group_takes_its_grants_so_a_namesake_inherits_nothing(
    client: AsyncClient, admin: str, enter: Enter, store: FakeObjectStore
) -> None:
    """An organisation's own group (ADR 0160) is named by a grant; deleting it removes the grant, so a group
    created later under the same name reads nothing the first one read."""
    groups = f"{API}/orgs/northwind/groups"
    owner = await enter(OWNER, org_role="contributor")
    reader = await enter(READER)
    head = await _plan(store)
    assert (await client.post(groups, json={"slug": "captains", "name": "Captains"})).status_code == 201
    member = {"user_id": await _user_id(READER)}
    assert (await client.post(f"{groups}/captains/members", json=member)).status_code == 201
    shared = await _share(owner, head, "group", subject="captains")
    assert shared.status_code == 201, "the organisation's own group, which its owner does not carry"
    assert (await reader.get(f"{API}/artifacts/{head}/versions/1/content")).text == V1

    assert (await client.delete(f"{groups}/captains")).status_code in (200, 204)
    assert (await reader.get(f"{API}/artifacts/{head}")).status_code == 404
    assert (await owner.get(f"{API}/artifacts/{head}/grants")).json()["grants"] == []
    assert (await client.post(groups, json={"slug": "captains", "name": "Captains"})).status_code == 201
    assert (await client.post(f"{groups}/captains/members", json=member)).status_code == 201
    assert (await reader.get(f"{API}/artifacts/{head}")).status_code == 404, "the namesake inherits nothing"


# ───────────────────────── who may be named ─────────────────────────


async def test_a_subject_that_does_not_exist_and_one_the_owner_may_not_see_are_answered_alike(
    client: AsyncClient, admin: str, enter: Enter, store: FakeObjectStore
) -> None:
    from tranibor_api.db.models import ArtifactGrant, Organization, OrgGroup, PersonalNotice, Project, User
    from tranibor_api.db.session import session_scope

    await _checkout(client)
    await _another_organisation()
    owner = await enter(OWNER, org_role="contributor")
    await enter(STRANGER, org_role="org_admin", org="acme")
    await enter("solo@northwind.dev", org_role=None, projects={"checkout-web": "viewer"})
    assert (
        await client.post(f"{API}/orgs/northwind/groups", json={"slug": "captains", "name": "C"})
    ).is_success
    async with session_scope(orgs="*") as session:
        robot = User(email="robot@northwind.dev", display_name="Robot", is_service=True)
        session.add(robot)
        await session.flush()
        robot_id = robot.id
    await _shape("robot@northwind.dev", "viewer", {}, [])
    head = await _plan(store)
    async with session_scope(orgs="*") as session:
        acme = (await session.execute(select(Organization).where(Organization.slug == "acme"))).scalar_one()
        session.add(
            Project(org_id=acme.id, slug="vault", name="Vault", status="active", config={"org": "acme"})
        )
        session.add(OrgGroup(org_id=acme.id, slug="spies", name="Spies"))

    refused = {
        "a member of another organisation": ("user", await _user_id(STRANGER)),
        "a project of another organisation": ("project", "vault"),
        "a group of another organisation": ("group", "spies"),
        "their address": ("user", STRANGER),
        "nobody's id": ("user", "0f0f0f0f-0000-4000-8000-000000000000"),
        "nobody's address": ("user", "ghost@northwind.dev"),
        "a machine account": ("user", robot_id),
        "the owner": ("user", await _user_id(OWNER)),
        "not an address": ("user", "not an address@"),
        "no subject": ("user", None),
        "a project that does not exist": ("project", "nowhere"),
        "a group nobody has": ("group", "ghosts"),
        "another organisation": ("org", "acme"),
        "an unknown kind of subject": ("team", "writers"),
    }
    said: dict[str, str] = {}
    for what, (subject_type, subject) in refused.items():
        answer = await _share(owner, head, subject_type, subject=subject)
        assert answer.status_code == 422, (what, answer.status_code, answer.text)
        said[what] = json.dumps(answer.json().get("detail"))
    # The same words for what does not exist and for what the owner may not see: no oracle.
    assert said["a member of another organisation"].replace(await _user_id(STRANGER), "X") == said[
        "nobody's id"
    ].replace("0f0f0f0f-0000-4000-8000-000000000000", "X")
    assert said["their address"].replace(STRANGER, "X") == said["nobody's address"].replace(
        "ghost@northwind.dev", "X"
    )
    assert said["a machine account"].replace(robot_id, "X") == said["nobody's id"].replace(
        "0f0f0f0f-0000-4000-8000-000000000000", "X"
    )
    assert said["a group of another organisation"].replace("spies", "X") == said[
        "a group nobody has"
    ].replace("ghosts", "X")
    assert said["a project of another organisation"].replace("vault", "X") == said[
        "a project that does not exist"
    ].replace("nowhere", "X")
    assert await _rows(ArtifactGrant) == [] and await _rows(PersonalNotice) == []
    mine = (await owner.get(f"{API}/artifacts/{head}")).json()
    assert (mine["shared"], mine["published_version"], mine["kept"]) == (False, None, False)
    assert await _audited("artifact.share", "artifact.keep") == []

    # What the owner may name: a member (by id or address, whatever its case), a project they read, a group
    # of the organisation, the organisation itself (named or not).
    allowed = [
        ("user", "Solo@Northwind.dev"),
        ("project", "checkout-web"),
        ("group", "captains"),
        ("org", None),
    ]
    for subject_type, subject in allowed:
        answer = await _share(owner, head, subject_type, subject=subject)
        assert answer.status_code == 201, (subject_type, subject, answer.text)
    for subject_type, subject in (
        *allowed,
        ("org", "northwind"),
        ("user", await _user_id("solo@northwind.dev")),
    ):
        again = await _share(owner, head, subject_type, subject=subject)
        assert again.status_code == 200, (subject_type, subject, again.text)
    shown = {(g["subject_type"], g["display"]) for g in again.json()["grants"]}
    assert shown == {
        ("user", "solo"),
        ("project", "Checkout web"),
        ("group", "captains"),
        ("org", "Northwind"),
    }


async def test_an_owner_names_only_the_members_and_the_projects_they_may_read(
    client: AsyncClient, admin: str, enter: Enter, store: FakeObjectStore, project: dict[str, Any]
) -> None:
    """Every role reads the members and the projects of its organisation today, so the routes cannot show
    this: the gesture itself, for an owner whose only role is on one project. They name that project, and
    neither another project of the organisation nor a member, answered as what does not exist."""
    from tranibor_api.db.models import ArtifactGrant, ArtifactHead
    from tranibor_api.db.session import session_scope
    from tranibor_api.errors import ApiError
    from tranibor_api.rbac import Principal
    from tranibor_api.services import artifact_grants
    from tranibor_contracts import Role

    await _checkout(client)
    await enter(OWNER, org_role="contributor")
    await enter(READER)
    assert project["slug"] == "billing-api", "a project of the organisation the owner has no role on"
    head_id = await _plan(store)
    owner_id, reader_id = await _user_id(OWNER), await _user_id(READER)
    on_one_project = Principal(
        user_id=owner_id, email=OWNER, project_roles={"northwind/checkout-web": Role.CONTRIBUTOR}
    )
    said: dict[str, str] = {}
    for subject_type, subject in (("project", "billing-api"), ("project", "nowhere"), ("user", reader_id)):
        async with session_scope(orgs="*") as session:
            head = await session.get(ArtifactHead, head_id)
            assert head is not None
            with pytest.raises(ApiError) as refused:
                await artifact_grants.share(
                    session, head, on_one_project, subject_type=subject_type, subject=subject
                )
            assert refused.value.status_code == 422
            said[subject] = str(refused.value.detail).replace(subject, "X")
    assert said["billing-api"] == said["nowhere"], (
        "no oracle: a project that exists is answered as one that does not"
    )
    assert await _rows(ArtifactGrant) == []
    async with session_scope(orgs="*") as session:
        head = await session.get(ArtifactHead, head_id)
        assert head is not None
        grant, made = await artifact_grants.share(
            session, head, on_one_project, subject_type="project", subject="checkout-web"
        )
        assert made and (grant.subject_type, grant.subject) == ("project", "checkout-web")


async def test_a_personal_space_is_not_a_subject(
    client: AsyncClient, admin: str, enter: Enter, store: FakeObjectStore
) -> None:
    """A person's own space is a project row nobody else is a member of: naming it would share with one
    person under a slug that tells whose it is. The owner's own and another member's are both refused, as
    a project that does not exist."""
    from tranibor_api.db.models import ArtifactGrant, Organization, User
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.personal_spaces import personal_space

    owner = await enter(OWNER, org_role="contributor")
    await enter(READER)
    slugs: list[str] = []
    async with session_scope(orgs="*") as session:
        organisation = (
            await session.execute(select(Organization).where(Organization.slug == "northwind"))
        ).scalar_one()
        for email in (OWNER, READER):
            user = (await session.execute(select(User).where(User.email == email))).scalar_one()
            slugs.append((await personal_space(session, organisation, user)).slug)
    head = await _plan(store)
    said = []
    for slug in (*slugs, "nowhere"):
        refused = await _share(owner, head, "project", subject=slug)
        assert refused.status_code == 422, (slug, refused.text)
        said.append(json.dumps(refused.json().get("detail")).replace(slug, "X"))
    assert len(set(said)) == 1, "answered as a project that does not exist"
    assert await _rows(ArtifactGrant) == []


async def test_an_artifact_is_shared_with_a_hundred_subjects_at_most(
    client: AsyncClient, admin: str, enter: Enter, store: FakeObjectStore
) -> None:
    from tranibor_api.db.models import ArtifactGrant
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.artifact_grants import MAX_GRANTS

    owner = await enter(OWNER, org_role="contributor", groups=["writers"])
    head = await _plan(store)
    assert (await _share(owner, head, "org")).status_code == 201
    org_id, owner_id = await _ids(OWNER)
    async with session_scope(orgs="*") as session:
        for index in range(MAX_GRANTS - 1):
            session.add(
                ArtifactGrant(
                    org_id=org_id,
                    head_id=head,
                    owner_user_id=owner_id,
                    subject_type="group",
                    subject=f"g{index}",
                    role="viewer",
                )
            )
    full = await _share(owner, head, "group", subject="writers")
    assert (full.status_code, full.json()["code"]) == (409, "too_many_grants")
    assert (await _share(owner, head, "org")).status_code == 200, "a share that exists is still answered"
    listed = (await owner.get(f"{API}/artifacts/{head}/grants")).json()["grants"]
    assert len(listed) == MAX_GRANTS


# ───────────────────────── what the organisation lets be shared ─────────────────────────


POLICY = [
    # setting, restricted, confirmed -> status, code
    ("all", False, False, 201, None),
    ("all", False, True, 201, None),
    ("all", True, False, 409, "restricted_confirmation_required"),
    ("all", True, True, 201, None),
    ("not_restricted", False, False, 201, None),
    ("not_restricted", False, True, 201, None),
    ("not_restricted", True, False, 403, "restricted_not_shared"),
    ("not_restricted", True, True, 403, "restricted_not_shared"),
    ("off", False, False, 403, "sharing_off"),
    ("off", False, True, 403, "sharing_off"),
    ("off", True, False, 403, "sharing_off"),
    ("off", True, True, 403, "sharing_off"),
]


@pytest.mark.parametrize(("setting", "restricted", "confirmed", "status", "code"), POLICY)
async def test_the_setting_decides_what_is_shared_and_a_restricted_version_is_confirmed_twice(
    client: AsyncClient,
    admin: str,
    enter: Enter,
    store: FakeObjectStore,
    setting: str,
    restricted: bool,
    confirmed: bool,
    status: int,
    code: str | None,
) -> None:
    """Setting × restricted × confirmation, on a share."""
    from tranibor_api.db.models import ArtifactGrant, PersonalNotice

    owner = await enter(OWNER, org_role="contributor")
    reader = await enter(READER)
    head = await _plan(store, provenance=MADE_FROM, restricted=restricted)
    await _setting(None if setting == "all" else setting)
    answer = await _share(owner, head, subject=await _user_id(READER), confirm_restricted=confirmed)
    assert answer.status_code == status, answer.text
    if code is None:
        assert answer.json()["sharing"] == setting
        assert (await reader.get(f"{API}/artifacts/{head}/versions/1/content")).text == V1
        (row,) = await _audited("artifact.share")
        assert (row.payload["restricted"], row.payload["restricted_confirmed"]) == (restricted, restricted)
        return
    refusal = answer.json()
    assert refusal["code"] == code
    if code == "restricted_confirmation_required":
        assert refusal["restricted_sources"] == ["CRM: deals"], "the restricted sources, by their label"
        assert refusal["version"] == 1
    assert "MARMOTFALCON" not in answer.text
    assert await _rows(ArtifactGrant) == [] and await _rows(PersonalNotice) == []
    assert (await reader.get(f"{API}/artifacts/{head}")).status_code == 404
    mine = (await owner.get(f"{API}/artifacts/{head}")).json()
    assert (mine["shared"], mine["published_version"], mine["kept"]) == (False, None, False)
    assert await _audited("artifact.share", "artifact.keep") == []


@pytest.mark.parametrize(("setting", "restricted", "confirmed", "status", "code"), POLICY)
async def test_the_setting_decides_what_is_published_too(
    client: AsyncClient,
    admin: str,
    enter: Enter,
    store: FakeObjectStore,
    setting: str,
    restricted: bool,
    confirmed: bool,
    status: int,
    code: str | None,
) -> None:
    """Setting × restricted × confirmation, on a publish: version 1 is shared, version 2 is the one that
    is, or is not, restricted."""
    owner = await enter(OWNER, org_role="contributor")
    reader = await enter(READER)
    head = await _plan(store)
    await _shared_with(owner, head, READER)
    await _plan(store, content=V2, provenance=MADE_FROM, restricted=restricted)
    await _setting(None if setting == "all" else setting)
    answer = await owner.post(
        f"{API}/artifacts/{head}/publish", json={"version": 2, "confirm_restricted": confirmed}
    )
    assert answer.status_code == (200 if status == 201 else status), answer.text
    if code is None:
        assert answer.json()["published_version"] == 2
        assert (await reader.get(f"{API}/artifacts/{head}/versions/2/content")).text == V2
        (row,) = await _audited("artifact.publish")
        assert (row.payload["restricted"], row.payload["restricted_confirmed"]) == (restricted, restricted)
        return
    assert answer.json()["code"] == code and "OCELOTHERON" not in answer.text
    if code == "restricted_confirmation_required":
        assert answer.json()["restricted_sources"] == ["CRM: deals"]
    assert await _audited("artifact.publish") == []
    assert (await owner.get(f"{API}/artifacts/{head}")).json()["published_version"] == 1
    assert (await reader.get(f"{API}/artifacts/{head}/versions/2/content")).status_code == 404
    # Version 1 is not restricted: its reader still reads it unless sharing is off altogether.
    still = await reader.get(f"{API}/artifacts/{head}/versions/1/content")
    assert still.status_code == (404 if setting == "off" else 200)


async def test_a_setting_turned_down_stops_the_reads_and_turned_up_gives_them_back(
    client: AsyncClient, admin: str, enter: Enter, store: FakeObjectStore
) -> None:
    """The setting is read at every request, not only when a grant is made: an administrator who turns
    sharing off, or restricted sharing off, stops what was shared before."""
    owner = await enter(OWNER, org_role="contributor")
    reader = await enter(READER)
    plain = await _plan(store)
    restricted, _ = await _write(store, OWNER, ORIGIN, "notes", content=V2, restricted=True)
    await _shared_with(owner, plain, READER)
    await _shared_with(owner, restricted, READER, confirm_restricted=True)
    expected = {"all": {plain, restricted}, "not_restricted": {plain}, "off": set()}
    for setting in ("not_restricted", "off", "all"):
        await _setting(setting)
        listed = (await reader.get(f"{API}/me/artifacts/shared")).json()["items"]
        assert {item["id"] for item in listed} == expected[setting], setting
        for head in (plain, restricted):
            read = await reader.get(f"{API}/artifacts/{head}/versions/1/content")
            assert read.status_code == (200 if head in expected[setting] else 404), (setting, head)
        told = (await owner.get(f"{API}/artifacts/{plain}/grants")).json()
        assert told["sharing"] == setting and len(told["grants"]) == 1, "the grants stay; the dialog says why"
        assert (await owner.get(f"{API}/artifacts/{restricted}")).status_code == 200, "its owner still reads"


async def test_every_share_of_a_restricted_version_takes_the_confirmation(
    client: AsyncClient, admin: str, enter: Enter, store: FakeObjectStore
) -> None:
    owner = await enter(OWNER, org_role="contributor")
    await enter(READER)
    # restricted by a read that names no source: the refusal still asks, with nothing to list
    head = await _plan(store, restricted=True)
    asked = await _share(owner, head, subject=await _user_id(READER))
    assert (asked.status_code, asked.json()["restricted_sources"]) == (409, [])
    assert (
        await _share(owner, head, subject=await _user_id(READER), confirm_restricted=True)
    ).status_code == 201
    second = await _share(owner, head, "org")
    assert (second.status_code, second.json()["code"]) == (409, "restricted_confirmation_required"), (
        "the confirmation given for one reader is not given for the organisation"
    )
    assert (await _share(owner, head, "org", confirm_restricted=True)).status_code == 201
    confirmed = [row.payload["restricted_confirmed"] for row in await _audited("artifact.share")]
    assert confirmed == [True, True]


# ───────────────────────── the notice ─────────────────────────


async def _notices() -> list[Any]:
    from tranibor_api.db.models import PersonalNotice

    return await _rows(PersonalNotice)


async def test_sharing_with_a_person_queues_one_notice_with_a_link_and_no_content(
    client: AsyncClient, admin: str, enter: Enter, store: FakeObjectStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_api.services import personal_notices

    asked: list[tuple[str, str]] = []
    real = personal_notices.queue

    async def counted(session: Any, **what: Any) -> bool:
        asked.append((what["kind"], what["user_id"]))
        return await real(session, **what)

    monkeypatch.setattr(personal_notices, "queue", counted)
    owner = await enter(OWNER, org_role="contributor", groups=["writers"])
    await enter(READER, groups=["writers"])
    await _checkout(client)
    head = await _plan(store, provenance=MADE_FROM)
    grant = await _shared_with(owner, head, READER)

    (notice,) = await _notices()
    assert (notice.kind, notice.reference, notice.status) == ("artifact_shared", grant, "queued")
    assert notice.user_id == await _user_id(READER)
    payload = notice.payload
    assert set(payload) == {"kind", "title", "line", "url", "refs"}
    assert payload["title"] == personal_notices.TITLES["artifact_shared"]
    assert payload["line"] == personal_notices.ARTIFACT_SHARED_LINE
    assert payload["url"].endswith(f"/artifacts/{head}") and payload["url"].startswith("http")
    assert payload["refs"] == {"artifact_id": head, "grant_id": grant}
    told = json.dumps(payload)
    for secret in ("Launch plan", "MARMOTFALCON", 'plan"', ORIGIN, OWNER, "dev", "CRM", "handbook"):
        assert secret not in told.replace(head, "").replace(grant, ""), secret

    # A retried share queues none; a group, a project or the organisation is not told member by member; an
    # unshare tells nobody.
    assert (await _share(owner, head, subject=await _user_id(READER))).status_code == 200
    assert (await _share(owner, head, subject=READER)).status_code == 200
    for subject_type, subject in (("group", "writers"), ("project", "checkout-web"), ("org", None)):
        assert (await _share(owner, head, subject_type, subject=subject)).status_code == 201
    assert (await owner.post(f"{API}/artifacts/{head}/publish", json={"version": 1})).status_code == 200
    assert [n.id for n in await _notices()] == [notice.id]
    assert (await owner.delete(f"{API}/artifacts/{head}/grants/{grant}")).status_code == 204
    assert [n.id for n in await _notices()] == [notice.id]
    shares = await _audited("artifact.share")
    assert len(shares) == 4, "one audit row per grant made, none for the two retries"
    assert asked == [("artifact_shared", await _user_id(READER))], (
        "asked once, for the person, and for no subject else"
    )


class _Channel:
    """A channel that answers what it is told to, and keeps what it was sent."""

    def __init__(self, answer: str) -> None:
        self.answer = answer
        self.sent: list[dict[str, Any]] = []

    async def send(self, session: Any, who: Any, payload: dict[str, Any]) -> str:
        if self.answer == "sent":
            self.sent.append({"to": who.user.email, **payload})
        return self.answer


async def test_the_notice_is_delivered_once_and_not_at_all_when_the_share_was_undone(
    client: AsyncClient, admin: str, enter: Enter, store: FakeObjectStore
) -> None:
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import personal_notices

    owner = await enter(OWNER, org_role="contributor")
    await enter(READER)
    await enter(OTHER)
    head = await _plan(store)
    await _shared_with(owner, head, READER)
    undone = await _shared_with(owner, head, OTHER)
    assert (await owner.delete(f"{API}/artifacts/{head}/grants/{undone}")).status_code == 204
    email = _Channel("sent")
    personal_notices.set_channels(
        {name: email if name == "email" else _Channel("not_reachable") for name in personal_notices.CHANNELS}
    )
    try:
        async with session_scope(orgs="*") as session:
            counts = await personal_notices.deliver_due(session)
        async with session_scope(orgs="*") as session:
            again = await personal_notices.deliver_due(session)
    finally:
        personal_notices.set_channels(None)
    assert (counts["sent"], counts["moot"]) == (1, 1), counts
    assert again["sent"] == 0
    (sent,) = email.sent
    assert sent["to"] == READER and sent["kind"] == "artifact_shared"
    assert sent["url"].endswith(f"/artifacts/{head}")
    assert "Launch plan" not in json.dumps(sent) and "MARMOTFALCON" not in json.dumps(sent)
    by_person = {n.user_id: n.status for n in await _notices()}
    assert by_person == {await _user_id(READER): "sent", await _user_id(OTHER): "moot"}


# ───────────────────────── the audit ─────────────────────────


async def test_each_gesture_and_a_first_read_leave_one_audit_row_without_content(
    client: AsyncClient, admin: str, enter: Enter, store: FakeObjectStore
) -> None:
    owner = await enter(OWNER, org_role="contributor")
    reader = await enter(READER)
    other = await enter(OTHER)
    head = await _plan(store, provenance=MADE_FROM)
    owner_id, reader_id, other_id = [await _user_id(email) for email in (OWNER, READER, OTHER)]

    assert (await owner.put(f"{API}/artifacts/{head}/keep")).status_code == 200  # keep
    grant = await _shared_with(owner, head, READER)  # share
    await _share(owner, head, "org")  # share
    for _ in range(2):  # the owner's reads are not audited
        for path in _reads(head):
            assert (await owner.get(f"{API}{path}")).status_code == 200
    for _ in range(3):  # a reader's FIRST read of a version, once, whatever the route
        for path in _reads(head):
            assert (await reader.get(f"{API}{path}")).status_code == 200
    assert (await other.get(f"{API}/artifacts/{head}/versions/1/content")).status_code == 200
    assert (await other.get(f"{API}/me/artifacts/shared")).status_code == 200  # listing is not reading
    await _plan(store, content=V2)
    assert (await reader.get(f"{API}/artifacts/{head}/versions/2")).status_code == 404  # refused: no row
    assert (await owner.post(f"{API}/artifacts/{head}/publish", json={"version": 2})).status_code == 200
    for _ in range(2):  # another version: read once more
        assert (await reader.get(f"{API}/artifacts/{head}")).status_code == 200
    assert (await owner.delete(f"{API}/artifacts/{head}/grants/{grant}")).status_code == 204  # unshare
    assert (await reader.get(f"{API}/artifacts/{head}")).status_code == 200, "still a member of the org"
    assert (await owner.delete(f"{API}/artifacts/{head}")).status_code == 204  # erase

    rows = await _audited()
    told = [(row.action, row.actor_id, row.payload.get("version")) for row in rows]
    assert told == [
        ("artifact.keep", owner_id, None),
        ("artifact.share", owner_id, 1),
        ("artifact.share", owner_id, 1),
        ("artifact.read", reader_id, 1),
        ("artifact.read", other_id, 1),
        ("artifact.publish", owner_id, 2),
        ("artifact.read", reader_id, 2),
        ("artifact.unshare", owner_id, None),
        ("artifact.erase", owner_id, None),
    ]
    assert {row.target_id for row in rows} == {head} and {row.target_type for row in rows} == {"artifact"}
    for row in rows:
        said = json.dumps(row.payload)
        for content in ("MARMOTFALCON", "OCELOTHERON", "Launch plan", "CRM", "handbook"):
            assert content not in said, (row.action, content)
    read = next(row for row in rows if row.action == "artifact.read")
    assert read.payload == {"version": 1}, "who, which artifact and which version: nothing else"
    share = next(row for row in rows if row.action == "artifact.share")
    assert share.payload == {
        "name": "plan",
        "grant": grant,
        "subject_type": "user",
        "subject": reader_id,
        "version": 1,
        "published": True,
        "restricted": False,
        "restricted_confirmed": False,
    }


# ───────────────────────── every route asks ─────────────────────────


async def test_every_sharing_route_is_refused_when_the_one_function_says_no(
    client: AsyncClient, admin: str, enter: Enter, store: FakeObjectStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    """ADR 0295 §8, for a READER: with `artifact_access.readable` answering nobody, a person a grant names
    is answered 404 on every reading route and reads an empty listing, and each route did ask.
    `test_person_artifacts.py::test_every_route_asks_the_one_function` holds the owner's half."""
    from tranibor_api.services import artifact_access

    owner = await enter(OWNER, org_role="contributor")
    reader = await enter(READER)
    head = await _plan(store)
    await _shared_with(owner, head, READER)
    paths = [*_reads(head), "/me/artifacts/shared"]
    for path in paths:
        assert (await reader.get(f"{API}{path}")).status_code == 200, path
    asked: list[str] = []

    def nobody(principal: Any, asked_head: Any, shared: Any = None) -> None:
        asked.append(asked_head.id)

    monkeypatch.setattr(artifact_access, "readable", nobody)
    for path in paths:
        before = len(asked)
        refused = await reader.get(f"{API}{path}")
        assert len(asked) > before, f"{path} did not ask artifact_access.readable"
        if path == "/me/artifacts/shared":
            assert refused.status_code == 200 and refused.json()["items"] == []
        else:
            assert refused.status_code == 404, (path, refused.status_code)
