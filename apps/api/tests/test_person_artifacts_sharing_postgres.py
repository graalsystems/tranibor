# SPDX-License-Identifier: Apache-2.0
"""On PostgreSQL the DATABASE shows a reader the head shared with them and its one published revision, and
nothing else (S95-06, ADR 0295 §8 and §9; migration `20261213_1800_artifact_grants`).

Every statement here is plain SQL through a session scoped as a request scopes it (its organisations, its
user, and for a reader the subjects it holds): no application check stands between the session and the
rows. A member no grant names selects no head, no revision of a head and no grant; a reader selects the head
a grant names them for and the revision `published_version` names, not the later one, not another head, not
who else reads; and nobody writes what is not theirs. What the database cannot know is said at the end:
that the subjects a session states are the caller's (the API states them, as it states the user), and the
organisation's setting.

Runs only against a real PostgreSQL (`TRANIBOR_TEST_DATABASE_URL`, see `docs/development.md`).
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

import pytest
from sqlalchemy import delete, select, text, update
from sqlalchemy.exc import DBAPIError
from tranibor_adapters.fakes import FakeObjectStore

from .conftest import without_postgres

pytestmark = without_postgres

V1 = "# Launch plan\n\nShip on the first Tuesday of March.\n"
V2 = "# Launch plan\n\nShip on the second Tuesday of March.\n"


async def _scene(pg_app: Any) -> dict[str, str]:
    """Organisations `a` and `b`. In `a`: an owner with `plan` (versions 1 and 2, the first published, shared
    with `reader` in person), `notes` (shared with the group `writers`), `draft` (granted to `reader` and not
    published) and `deck` (shared with nobody); a reader, and a member no grant names."""
    from tranibor_api.db.models import ArtifactGrant, ArtifactHead, Membership, Organization, User
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import person_artifacts
    from tranibor_core import utcnow

    store = FakeObjectStore()
    async with session_scope(orgs="*") as session:
        org, elsewhere = Organization(slug="a", name="A"), Organization(slug="b", name="B")
        people = {
            name: User(oidc_sub=f"dev|{name}@a.test", email=f"{name}@a.test", display_name=name)
            for name in ("owner", "reader", "member")
        }
        session.add_all([org, elsewhere, *people.values()])
        await session.flush()
        session.add_all(Membership(user_id=p.id, org_id=org.id, role="viewer") for p in people.values())
        heads: dict[str, ArtifactHead] = {}
        for name, contents in (("plan", (V1, V2)), ("notes", (V1,)), ("draft", (V1,)), ("deck", (V1,))):
            for content in contents:
                heads[name], _ = await person_artifacts.write_revision(
                    session,
                    store,
                    org_id=org.id,
                    owner_user_id=people["owner"].id,
                    origin="conv-1",
                    name=name,
                    type_="markdown",
                    content=content,
                )
        for name in ("plan", "notes"):
            heads[name].published_version = 1
            heads[name].published_at = utcnow()
        grants = {
            "plan": ("user", people["reader"].id),
            "notes": ("group", "writers"),
            "draft": ("user", people["reader"].id),
        }
        made: dict[str, ArtifactGrant] = {}
        for name, (subject_type, subject) in grants.items():
            made[name] = ArtifactGrant(
                org_id=org.id,
                head_id=heads[name].id,
                owner_user_id=people["owner"].id,
                subject_type=subject_type,
                subject=subject,
                role="viewer",
            )
        session.add_all(made.values())
        await session.flush()
        return {
            "org": org.id,
            "elsewhere": elsewhere.id,
            **{name: person.id for name, person in people.items()},
            **{name: head.id for name, head in heads.items()},
            **{f"grant:{name}": grant.id for name, grant in made.items()},
        }


async def _seen(
    user: str | None, subjects: Sequence[str] = (), orgs: Any = ("a",)
) -> tuple[set[str], set[tuple[str, int]], set[str]]:
    """(heads, revisions of heads as (head, version), grants) this session selects."""
    from tranibor_api.db.models import ArtifactGrant, ArtifactHead, ArtifactRecord
    from tranibor_api.db.session import name_the_subjects, name_the_user, session_scope

    async with session_scope(orgs=list(orgs) if orgs != "*" else "*") as session:
        if user is not None:
            await name_the_user(session, user)
        if subjects:
            await name_the_subjects(session, subjects)
        heads = set((await session.execute(select(ArtifactHead.id))).scalars())
        revisions = {
            (head, version)
            for head, version in (
                await session.execute(
                    select(ArtifactRecord.head_id, ArtifactRecord.version).where(
                        ArtifactRecord.head_id.is_not(None)
                    )
                )
            ).tuples()
        }
        grants = set((await session.execute(select(ArtifactGrant.id))).scalars())
        return heads, revisions, grants


def _keys(ids: dict[str, str], *subjects: tuple[str, str], org: str = "org") -> list[str]:
    return [f"{ids[org]}:{kind}:{subject}" for kind, subject in subjects]


async def test_a_member_no_grant_names_selects_no_head_no_revision_and_no_grant(pg_app: Any) -> None:
    ids = await _scene(pg_app)
    nothing: tuple[set[Any], set[Any], set[Any]] = (set(), set(), set())

    # A session that states no subject: what every route but the reader's doors runs with.
    assert await _seen(ids["member"]) == nothing
    assert await _seen(ids["reader"]) == nothing, "a reader's own session, before the door says who it is"
    assert await _seen(None) == nothing
    # A member who states what they hold, and holds nothing a grant names.
    held = _keys(ids, ("user", ids["member"]), ("org", ids["org"]), ("group", "readers"))
    assert await _seen(ids["member"], held) == nothing
    # The right subjects, qualified for ANOTHER organisation; and the right ones, in a session scoped to it.
    other = _keys(ids, ("user", ids["reader"]), ("group", "writers"), org="elsewhere")
    assert await _seen(ids["reader"], other) == nothing
    true = _keys(ids, ("user", ids["reader"]), ("group", "writers"))
    assert await _seen(ids["reader"], true, orgs=("b",)) == nothing
    assert await _seen(ids["reader"], true, orgs=()) == nothing


async def test_a_reader_selects_the_head_shared_with_them_and_only_its_published_revision(
    pg_app: Any,
) -> None:
    ids = await _scene(pg_app)
    everything = {ids[name] for name in ("plan", "notes", "draft", "deck")}

    in_person = await _seen(ids["reader"], _keys(ids, ("user", ids["reader"]), ("org", ids["org"])))
    assert in_person == (
        {ids["plan"]},  # not `notes` (a group's), not `deck`, not `draft` (granted, never published)
        {(ids["plan"], 1)},  # not version 2, written after and not published
        {ids["grant:plan"], ids["grant:draft"]},  # the grants that name them; not who else reads
    )
    through_a_group = await _seen(ids["member"], _keys(ids, ("group", "writers")))
    assert through_a_group == ({ids["notes"]}, {(ids["notes"], 1)}, {ids["grant:notes"]})

    owner = await _seen(ids["owner"])
    assert owner[0] == everything and len(owner[1]) == 5 and len(owner[2]) == 3, "its owner reads it all"
    platform = await _seen(None, orgs="*")
    assert platform[0] == everything and len(platform[1]) == 5 and len(platform[2]) == 3


async def test_what_a_reader_selects_follows_the_publication_and_the_grant(pg_app: Any) -> None:
    from tranibor_api.db.models import ArtifactGrant, ArtifactHead
    from tranibor_api.db.session import session_scope

    ids = await _scene(pg_app)
    held = _keys(ids, ("user", ids["reader"]))
    async with session_scope(orgs="*") as session:
        await session.execute(
            update(ArtifactHead).where(ArtifactHead.id == ids["plan"]).values(published_version=2)
        )
    assert (await _seen(ids["reader"], held))[1] == {(ids["plan"], 2)}, "the version published now, alone"
    async with session_scope(orgs="*") as session:
        await session.execute(
            update(ArtifactHead).where(ArtifactHead.id == ids["plan"]).values(published_version=None)
        )
    heads, revisions, _ = await _seen(ids["reader"], held)
    assert (heads, revisions) == (set(), set()), "nothing published: nothing to read"
    async with session_scope(orgs="*") as session:
        await session.execute(
            update(ArtifactHead).where(ArtifactHead.id == ids["plan"]).values(published_version=1)
        )
        await session.execute(delete(ArtifactGrant).where(ArtifactGrant.id == ids["grant:plan"]))
    assert await _seen(ids["reader"], held) == (set(), set(), {ids["grant:draft"]}), "the grant is gone"


async def test_a_reader_writes_nothing_and_nobody_grants_themselves_a_head(pg_app: Any) -> None:
    from tranibor_api.db.models import ArtifactGrant, ArtifactHead, ArtifactRecord
    from tranibor_api.db.session import name_the_subjects, name_the_user, session_scope
    from tranibor_core import utcnow

    ids = await _scene(pg_app)
    held = _keys(ids, ("user", ids["reader"]))

    def grant(head: str, owner: str, subject: str) -> ArtifactGrant:
        return ArtifactGrant(
            org_id=ids["org"],
            head_id=ids[head],
            owner_user_id=ids[owner],
            subject_type="user",
            subject=ids[subject],
            role="viewer",
        )

    # A reader sees the head and its published revision, and changes neither: every write matches no row.
    async with session_scope(orgs=["a"]) as session:
        await name_the_user(session, ids["reader"])
        await name_the_subjects(session, held)
        assert await session.get(ArtifactHead, ids["plan"]) is not None
        for statement in (
            update(ArtifactHead).values(published_version=2),
            update(ArtifactHead).values(kept_at=utcnow()),
            update(ArtifactHead).values(owner_user_id=ids["reader"]),
            delete(ArtifactHead),
            update(ArtifactRecord).where(ArtifactRecord.head_id.is_not(None)).values(content="forged"),
            delete(ArtifactRecord).where(ArtifactRecord.head_id.is_not(None)),
            update(ArtifactGrant).values(subject_type="org", subject=ids["org"]),
            delete(ArtifactGrant),
        ):
            changed = await session.execute(statement)
            assert changed.rowcount == 0, statement  # type: ignore[attr-defined]

    forgeries = {
        "a revision under the shared head": lambda: ArtifactRecord(
            org_id=ids["org"],
            head_id=ids["plan"],
            name="plan",
            version=9,
            type="markdown",
            kind="markdown",
            media_type="text/markdown",
            digest="sha256:" + "1" * 64,
            size=1,
            content="forged",
            run_id="assistant:conv-1",
        ),
        "a grant on another person's head, in the owner's name": lambda: grant("deck", "owner", "reader"),
        "a grant on another person's head, in their own name": lambda: grant("deck", "reader", "reader"),
        "a grant for someone else on the head they read": lambda: grant("plan", "reader", "member"),
    }
    for what, forged in forgeries.items():
        with pytest.raises(DBAPIError, match="row-level security"):
            async with session_scope(orgs=["a"]) as session:
                await name_the_user(session, ids["reader"])
                await name_the_subjects(session, held)
                session.add(forged())
        assert what

    # Its owner grants, changes and removes; and still cannot write a grant under someone else's name.
    async with session_scope(orgs=["a"]) as session:
        await name_the_user(session, ids["owner"])
        session.add(grant("deck", "owner", "member"))
        await session.flush()
        moved = await session.execute(
            update(ArtifactHead).where(ArtifactHead.id == ids["deck"]).values(published_version=1)
        )
        assert moved.rowcount == 1  # type: ignore[attr-defined]
        gone = await session.execute(delete(ArtifactGrant).where(ArtifactGrant.id == ids["grant:notes"]))
        assert gone.rowcount == 1  # type: ignore[attr-defined]
    with pytest.raises(DBAPIError, match="row-level security"):
        async with session_scope(orgs=["a"]) as session:
            await name_the_user(session, ids["owner"])
            session.add(grant("plan", "reader", "member"))
    platform = await _seen(None, orgs="*")
    assert (len(platform[0]), len(platform[1]), len(platform[2])) == (4, 5, 3), "nothing forged, nothing lost"


async def test_a_first_read_is_marked_by_its_reader_and_seen_by_no_one_else(pg_app: Any) -> None:
    from tranibor_api.db.models import ArtifactRead
    from tranibor_api.db.session import name_the_subjects, name_the_user, session_scope

    ids = await _scene(pg_app)

    def mark(reader: str) -> ArtifactRead:
        return ArtifactRead(org_id=ids["org"], head_id=ids["plan"], version=1, reader_user_id=ids[reader])

    async with session_scope(orgs=["a"]) as session:
        await name_the_user(session, ids["reader"])
        await name_the_subjects(session, _keys(ids, ("user", ids["reader"])))
        session.add(mark("reader"))
    with pytest.raises(DBAPIError, match="row-level security"):  # a mark in someone else's name
        async with session_scope(orgs=["a"]) as session:
            await name_the_user(session, ids["member"])
            session.add(mark("reader"))
    # A mark is written only for a version the session reads: not for a head it is not shown (no grant
    # names it, or it never said who it is), not for a version that is not the published one, not for an
    # artifact that publishes nothing.
    unseen = {
        "a head no grant names them for": ("member", [("user", "member")], "plan", 1),
        "a head they did not say they read": ("reader", [], "plan", 1),
        "a version that is not published": ("reader", [("user", "reader")], "plan", 2),
        "an artifact that is not shared": ("reader", [("user", "reader")], "deck", 1),
        "an artifact that publishes nothing": ("reader", [("user", "reader")], "draft", 1),
    }
    for what, (who, subjects, head, version) in unseen.items():
        with pytest.raises(DBAPIError, match="row-level security"):
            async with session_scope(orgs=["a"]) as session:
                await name_the_user(session, ids[who])
                await name_the_subjects(session, _keys(ids, *[(kind, ids[name]) for kind, name in subjects]))
                session.add(
                    ArtifactRead(
                        org_id=ids["org"], head_id=ids[head], version=version, reader_user_id=ids[who]
                    )
                )
        assert what
    for who, seen in (("reader", 1), ("member", 0), ("owner", 0)):
        async with session_scope(orgs=["a"]) as session:
            await name_the_user(session, ids[who])
            marks = (await session.execute(select(ArtifactRead.id))).scalars().all()
            assert len(marks) == seen, who
    # Erasing the head takes the grants and the marks with it, whoever they belong to.
    async with session_scope(orgs=["a"]) as session:
        await name_the_user(session, ids["owner"])
        from tranibor_api.db.models import ArtifactHead
        from tranibor_api.services import person_artifacts

        head = await session.get(ArtifactHead, ids["plan"])
        assert head is not None
        await person_artifacts.erase_head(session, FakeObjectStore(), head)
    async with session_scope(orgs="*") as session:
        left = await session.execute(
            text(
                "SELECT (SELECT count(*) FROM artifact_reads), "
                "(SELECT count(*) FROM artifact_grants WHERE head_id = :head)"
            ),
            {"head": ids["plan"]},
        )
        assert left.one() == (0, 0)


async def test_the_doors_tell_the_database_who_reads_and_it_shows_them_what_is_shared(pg_app: Any) -> None:
    """The reader's door through the application's own code, on a session scoped as a request's: it states
    the caller's subjects, and reads the head, the grant and the published revision under the policies."""
    from tranibor_api.db.session import name_the_user, session_scope
    from tranibor_api.errors import ApiError
    from tranibor_api.rbac import Principal
    from tranibor_api.services import person_artifacts
    from tranibor_api.services.artifact_access import Access
    from tranibor_contracts import Role

    ids = await _scene(pg_app)
    reader = Principal(user_id=ids["reader"], email="reader@a.test", org_roles={"a": Role.VIEWER})
    member = Principal(user_id=ids["member"], email="member@a.test", org_roles={"a": Role.VIEWER})
    writer = Principal(
        user_id=ids["member"], email="member@a.test", org_roles={"a": Role.VIEWER}, groups=["writers"]
    )

    async def opened(principal: Principal, head: str) -> Any:
        async with session_scope(orgs=["a"]) as session:
            await name_the_user(session, principal.user_id)
            return await person_artifacts.readable_head(session, principal, ids[head])

    async def listed(principal: Principal) -> set[str]:
        from tranibor_api.deps import Page

        async with session_scope(orgs=["a"]) as session:
            await name_the_user(session, principal.user_id)
            found, _ = await person_artifacts.list_shared(session, principal, Page(limit=50, cursor=None))
            return {item.head.id for item in found}

    plan = await opened(reader, "plan")
    assert plan.access is Access.READER and plan.published.version == 1 and plan.owner_name == "owner"
    assert (await opened(writer, "notes")).access is Access.READER
    for principal, head in (
        (member, "plan"),
        (member, "notes"),
        (reader, "notes"),
        (reader, "draft"),
        (reader, "deck"),
    ):
        with pytest.raises(ApiError) as refused:
            await opened(principal, head)
        assert refused.value.status_code == 404, (principal.user_id, head)
    assert await listed(reader) == {ids["plan"]}
    assert await listed(writer) == {ids["notes"]}
    assert await listed(member) == set()
