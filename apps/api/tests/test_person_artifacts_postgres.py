# SPDX-License-Identifier: Apache-2.0
"""On PostgreSQL a person's artifact is hidden by the DATABASE, not only by the application (S95-02, ADR
0295 §3).

A restrictive policy gives a head, and the revisions it holds, to the platform scope and to the session of
its owner. An organisation scope that names someone else, or no one, reads none of them and writes none in
the owner's name; a work item's revisions are not concerned. Runs only against a real PostgreSQL
(`TRANIBOR_TEST_DATABASE_URL`, see `docs/development.md`).
"""

from __future__ import annotations

from typing import Any

import pytest
from sqlalchemy import delete, select, update
from sqlalchemy.exc import DBAPIError
from tranibor_adapters.fakes import FakeObjectStore

from .conftest import without_postgres

pytestmark = without_postgres

PLAN = "# Launch plan\n\nShip on the first Tuesday of March.\n"
DECK = b"PK\x03\x04" + b"slides" * 50


async def _people_and_their_artifacts(pg_app: Any) -> dict[str, str]:
    """Organisations `a` and `b`; in `a`, an owner with an inline artifact and a file, another member, and a
    work item with a revision of its own."""
    from tranibor_api.db.models import ArtifactRecord, Organization, Project, User, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import person_artifacts

    store = FakeObjectStore()
    async with session_scope(orgs="*") as session:
        org = Organization(slug="a", name="A")
        owner = User(oidc_sub="dev|owner@a.test", email="owner@a.test", display_name="owner")
        other = User(oidc_sub="dev|admin@a.test", email="admin@a.test", display_name="admin")
        session.add_all([org, Organization(slug="b", name="B"), owner, other])
        await session.flush()
        project = Project(org_id=org.id, slug="p", name="p", status="active", config={"org": "a"})
        session.add(project)
        await session.flush()
        item = WorkItem(project_id=project.id, tracker_key="a-1", title="T", state="ready")
        session.add(item)
        await session.flush()
        session.add(
            ArtifactRecord(
                org_id=org.id,
                work_item_id=item.id,
                name="spec",
                version=1,
                type="markdown",
                kind="markdown",
                media_type="text/markdown",
                digest="sha256:" + "0" * 64,
                size=1,
                content="x",
                run_id="run-1",
            )
        )
        plan, _ = await person_artifacts.write_revision(
            session,
            store,
            org_id=org.id,
            owner_user_id=owner.id,
            origin="conv-1",
            name="plan",
            type_="markdown",
            content=PLAN,
        )
        await person_artifacts.write_revision(
            session,
            store,
            org_id=org.id,
            owner_user_id=owner.id,
            origin="conv-1",
            name="deck",
            type_="pptx",
            data=DECK,
        )
        return {"org": org.id, "owner": owner.id, "other": other.id, "plan": plan.id}


async def _seen(user: str | None, orgs: Any = ("a",)) -> tuple[int, int, int]:
    """(heads, revisions held by a head, revisions held by a work item) this session reads."""
    from tranibor_api.db.models import ArtifactHead, ArtifactRecord
    from tranibor_api.db.session import name_the_user, session_scope

    async with session_scope(orgs=list(orgs) if orgs != "*" else "*") as session:
        if user is not None:
            await name_the_user(session, user)
        heads = (await session.execute(select(ArtifactHead.id))).scalars().all()
        revisions = (await session.execute(select(ArtifactRecord.head_id))).scalars().all()
        return len(heads), sum(1 for h in revisions if h), sum(1 for h in revisions if not h)


async def test_only_the_owner_and_the_platform_read_a_head_and_its_revisions(pg_app: Any) -> None:
    ids = await _people_and_their_artifacts(pg_app)

    assert await _seen(ids["owner"]) == (2, 2, 1), "its owner reads the heads and their revisions"
    assert await _seen(ids["other"]) == (0, 0, 1), "another member reads the work item's revision only"
    assert await _seen(None) == (0, 0, 1), "nor does a session that names no one"
    assert await _seen(ids["owner"], ("b",)) == (0, 0, 0), "the organisation's rule still holds for its owner"
    assert await _seen(ids["owner"], ()) == (0, 0, 0)
    assert await _seen(None, "*") == (2, 2, 1), "the platform scope (retention, migrations) reads them"


async def test_nobody_writes_or_erases_in_the_owners_name(pg_app: Any) -> None:
    from tranibor_api.db.models import ArtifactHead, ArtifactRecord
    from tranibor_api.db.session import name_the_user, session_scope

    ids = await _people_and_their_artifacts(pg_app)

    def revision(head: str) -> ArtifactRecord:
        return ArtifactRecord(
            org_id=ids["org"],
            head_id=head,
            name="plan",
            version=9,
            type="markdown",
            kind="markdown",
            media_type="text/markdown",
            digest="sha256:" + "1" * 64,
            size=1,
            content="forged",
            run_id="assistant:conv-1",
        )

    with pytest.raises(DBAPIError, match="row-level security"):  # a head in the owner's name
        async with session_scope(orgs=["a"]) as session:
            await name_the_user(session, ids["other"])
            session.add(
                ArtifactHead(org_id=ids["org"], owner_user_id=ids["owner"], origin="conv-1", name="forged")
            )
    with pytest.raises(DBAPIError, match="row-level security"):  # a revision under the owner's head
        async with session_scope(orgs=["a"]) as session:
            await name_the_user(session, ids["other"])
            session.add(revision(ids["plan"]))
    async with session_scope(orgs=["a"]) as session:
        await name_the_user(session, ids["other"])
        changed = await session.execute(update(ArtifactHead).values(title="theirs now"))
        assert changed.rowcount == 0  # type: ignore[attr-defined]
        gone = await session.execute(delete(ArtifactRecord).where(ArtifactRecord.head_id.is_not(None)))
        assert gone.rowcount == 0  # type: ignore[attr-defined]
        assert (await session.execute(delete(ArtifactHead))).rowcount == 0  # type: ignore[attr-defined]
    assert await _seen(None, "*") == (2, 2, 1)


async def test_the_owners_own_session_writes_reads_and_erases(pg_app: Any) -> None:
    """The session a request gives a person (their organisations, their name) is enough: this is the session
    the assistant's tools will write from (S95-03)."""
    from tranibor_api.db.models import ArtifactHead
    from tranibor_api.db.session import name_the_user, session_scope
    from tranibor_api.services import person_artifacts
    from tranibor_api.services.artifacts import read_content

    ids = await _people_and_their_artifacts(pg_app)
    store = FakeObjectStore()
    async with session_scope(orgs=["a"]) as session:
        await name_the_user(session, ids["owner"])
        head, first = await person_artifacts.write_revision(
            session,
            store,
            org_id=ids["org"],
            owner_user_id=ids["owner"],
            origin="conv-2",
            name="deck",
            type_="pptx",
            data=DECK,
        )
        _, second = await person_artifacts.write_revision(
            session,
            store,
            org_id=ids["org"],
            owner_user_id=ids["owner"],
            origin="conv-2",
            name="deck",
            type_="pptx",
            data=DECK + b"more",
        )
        assert (first.version, second.version) == (1, 2)
        assert await read_content(store, second) == DECK + b"more"
        head_id = head.id
    async with session_scope(orgs=["a"]) as session:
        await name_the_user(session, ids["owner"])
        mine = await session.get(ArtifactHead, head_id)
        assert mine is not None
        await person_artifacts.erase_head(session, store, mine)
    assert store.objects == {}
    assert await _seen(None, "*") == (2, 2, 1), "the two of the scene stay, the third went with its revisions"


async def test_only_the_owners_session_keeps_and_stops_keeping(pg_app: Any) -> None:
    """S95-04: `kept_at` is a column of the head, so the policy that hides the head from another member also
    refuses their keeping it. The owner's own session keeps it, and stops keeping it only while the
    discussion that wrote it exists."""
    from tranibor_api.db.models import ArtifactHead
    from tranibor_api.db.session import name_the_user, session_scope
    from tranibor_api.errors import ApiError
    from tranibor_api.rbac import Principal
    from tranibor_api.services import person_artifacts
    from tranibor_core import utcnow

    ids = await _people_and_their_artifacts(pg_app)
    async with session_scope(orgs=["a"]) as session:
        await name_the_user(session, ids["other"])
        kept = await session.execute(update(ArtifactHead).values(kept_at=utcnow()))
        assert kept.rowcount == 0  # type: ignore[attr-defined]
        assert await session.get(ArtifactHead, ids["plan"]) is None

    owner = Principal(user_id=ids["owner"], email="owner@a.test")
    async with session_scope(orgs=["a"]) as session:
        await name_the_user(session, ids["owner"])
        head = await session.get(ArtifactHead, ids["plan"])
        assert head is not None and head.kept_at is None
        written = head.updated_at
        assert await person_artifacts.keep_head(session, head, owner) is True
        assert head.kept_at is not None and head.updated_at == written
        assert await person_artifacts.keep_head(session, head, owner) is False, "kept already"
        with pytest.raises(ApiError) as refused:  # `conv-1` names no discussion
            await person_artifacts.unkeep_head(session, head, owner)
        assert refused.value.status_code == 409
    async with session_scope(orgs="*") as session:
        still = await session.get(ArtifactHead, ids["plan"])
        assert still is not None and still.kept_at is not None
