# SPDX-License-Identifier: Apache-2.0
"""What PostgreSQL itself holds of a shared work item's output (S95-11, ADR 0295 §14; migration
`20261214_1000_shared_outputs`).

A copy is a head like any other for the policies: its owner's, and for its readers the published revision.
Here in plain SQL, through a session scoped as a request scopes it: a reader of the copy selects that row and
neither the work item in a personal space nor anything else copied; a member no grant names selects nothing;
nobody writes a copy under another person. Then the migration, down and up again over a copy. The work
item's mark is the application's to apply (`artifact_access.readable`), as the first test says by showing
the row still selected once the work item is marked.

Runs only against a real PostgreSQL (`TRANIBOR_TEST_DATABASE_URL`, see `docs/development.md`).
"""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from alembic import command
from sqlalchemy import select, update
from sqlalchemy.exc import DBAPIError
from tranibor_adapters.fakes import FakeObjectStore

from .conftest import PG_URL, _administer, _app_url, _prepare_postgres, without_postgres

pytestmark = [without_postgres, pytest.mark.filterwarnings("ignore:Did not recognize type 'vector'")]

REVISION = "8d4b2f6e1a35"
BEFORE = "5e2a8c4d9f17"


async def _scene() -> dict[str, str]:
    """Organisation `a`: an owner whose personal space holds a work item, two outputs of which they copied:
    `report`, at two versions, the first published and shared with `reader`, and `draft`, with nobody."""
    from tranibor_api.db.models import (
        ArtifactGrant,
        Membership,
        Organization,
        User,
        WorkItem,
    )
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import person_artifacts
    from tranibor_api.services.personal_spaces import personal_space
    from tranibor_core import utcnow

    async with session_scope(orgs="*") as session:
        org = Organization(slug="a", name="A")
        people = {
            name: User(oidc_sub=f"dev|{name}@a.test", email=f"{name}@a.test", display_name=name)
            for name in ("owner", "reader", "member")
        }
        session.add_all([org, *people.values()])
        await session.flush()
        session.add_all(Membership(user_id=p.id, org_id=org.id, role="viewer") for p in people.values())
        await session.flush()
        space = await personal_space(session, org, people["owner"])
        item = WorkItem(project_id=space.id, tracker_key="ME-1", title="Mine", state="brief")
        session.add(item)
        await session.flush()
        heads: dict[str, Any] = {}
        for name, version in (("report", 1), ("report", 2), ("draft", 1)):
            heads[name], _ = await person_artifacts.write_revision(
                session,
                FakeObjectStore(),
                org_id=org.id,
                owner_user_id=people["owner"].id,
                origin=f"work-item:{item.id}",
                name=name,
                type_="markdown",
                content=f"# {name} {version}",
                source=person_artifacts.Source(item.id, version),
            )
        heads["report"].published_version = 1
        heads["report"].published_at = utcnow()
        session.add(
            ArtifactGrant(
                org_id=org.id,
                head_id=heads["report"].id,
                owner_user_id=people["owner"].id,
                subject_type="user",
                subject=people["reader"].id,
                role="viewer",
            )
        )
        return {
            "org": org.id,
            "item": item.id,
            **{name: person.id for name, person in people.items()},
            **{name: head.id for name, head in heads.items()},
        }


async def _seen(ids: dict[str, str], user: str, *, states: bool) -> tuple[set[str], set[int], set[str]]:
    """(heads, versions of the work item's output, work items) `user`'s session selects."""
    from tranibor_api.db.models import ArtifactHead, ArtifactRecord, WorkItem
    from tranibor_api.db.session import name_the_subjects, name_the_user, session_scope

    async with session_scope(orgs=["a"]) as session:
        await name_the_user(session, ids[user])
        if states:
            await name_the_subjects(session, [f"{ids['org']}:user:{ids[user]}"])
        heads = set((await session.execute(select(ArtifactHead.id))).scalars())
        copied = set(
            (
                await session.execute(
                    select(ArtifactRecord.source_version).where(ArtifactRecord.source_version.is_not(None))
                )
            ).scalars()
        )
        items = set((await session.execute(select(WorkItem.id))).scalars())
        return heads, {int(v) for v in copied if v is not None}, items


async def test_the_database_shows_a_reader_the_published_copy_and_not_its_work_item(pg_app: Any) -> None:
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import name_the_user, session_scope
    from tranibor_api.services.work_item_access import marks

    ids = await _scene()
    assert await _seen(ids, "reader", states=True) == ({ids["report"]}, {1}, set())
    assert await _seen(ids, "reader", states=False) == (set(), set(), set())
    assert await _seen(ids, "member", states=True) == (set(), set(), set())
    heads, copied, items = await _seen(ids, "owner", states=True)
    assert (heads, copied, items) == ({ids["report"], ids["draft"]}, {1, 2}, {ids["item"]})

    # The mark of a work item the reader's session does not see is read all the same, and the session is
    # given back its own scope.
    async with session_scope(orgs="*") as session:
        await session.execute(
            update(WorkItem).where(WorkItem.id == ids["item"]).values(restricted_knowledge=["hr"])
        )
    async with session_scope(orgs=["a"]) as session:
        await name_the_user(session, ids["reader"])
        assert await marks(session, [ids["item"], "gone"]) == {ids["item"]: True}
        assert (await session.execute(select(WorkItem.id))).first() is None
    assert (await _seen(ids, "reader", states=True))[0] == {ids["report"]}, "the mark is the application's"


async def test_nobody_writes_a_copy_under_another_person(pg_app: Any) -> None:
    from tranibor_api.db.models import ArtifactHead
    from tranibor_api.db.session import name_the_user, session_scope

    ids = await _scene()

    async def write(user: str, owner: str) -> None:
        async with session_scope(orgs=["a"]) as session:
            await name_the_user(session, ids[user])
            session.add(
                ArtifactHead(
                    org_id=ids["org"],
                    owner_user_id=ids[owner],
                    origin=f"work-item:{ids['item']}",
                    name="forged",
                    source_work_item_id=ids["item"],
                )
            )

    with pytest.raises(DBAPIError, match="row-level security"):
        await write("member", "owner")
    await write("owner", "owner")


SEED = (
    "INSERT INTO organizations (id, slug, name, settings) VALUES ('o1', 'northwind', 'Northwind', '{}')",
    "INSERT INTO users (id, email, display_name, is_service) VALUES "
    "('u1', 'ada@example.org', 'Ada', false), ('u2', 'bob@example.org', 'Bob', false)",
    "INSERT INTO artifact_heads (id, org_id, owner_user_id, origin, name, published_version, published_at) "
    "VALUES ('written', 'o1', 'u1', 'conv-1', 'plan', 1, now())",
    # In plain SQL, not through the models: the schema here is an old revision's, and a column added since
    # is not in it.
    "INSERT INTO projects (id, org_id, slug, name, config, status, provision_state) "
    "VALUES ('p1', 'o1', 'billing', 'Billing', '{}', 'active', '{}')",
    "INSERT INTO work_items (id, project_id, tracker_key, title, state, paused, allowed_paths, totals, "
    "documents) VALUES ('w1', 'p1', 'BILLING-1', 'T', 'review', false, '[]', '{}', '{}')",
)


async def _fetch(statement: str) -> list[tuple[Any, ...]]:
    import asyncpg

    connection = await asyncpg.connect(PG_URL.replace("postgresql+asyncpg://", "postgresql://"))
    try:
        return [tuple(row.values()) for row in await connection.fetch(statement)]
    finally:
        await connection.close()


def _the_two_heads() -> tuple[str, ...]:
    """The copy of the work item's output, its revisions, their grants and a reading mark."""
    revision = (
        "INSERT INTO artifacts (id, org_id, head_id, name, version, type, kind, media_type, digest, size, "
        "content, run_id, restricted{column}) VALUES ('{id}', 'o1', '{head}', 'plan', 1, 'markdown', "
        "'markdown', 'text/markdown', 'sha256:" + "1" * 64 + "', 1, '\"v1\"', 'x', false{value})"
    )
    return (
        "INSERT INTO artifact_heads (id, org_id, owner_user_id, origin, name, published_version, "
        "published_at, source_work_item_id) VALUES ('copied', 'o1', 'u1', 'work-item:w1', 'plan', 1, now(), "
        "'w1')",
        revision.format(column="", id="r1", head="written", value=""),
        revision.format(column=", source_version", id="r2", head="copied", value=", 3"),
        *(
            "INSERT INTO artifact_grants (id, org_id, head_id, owner_user_id, subject_type, subject, role) "
            f"VALUES ('g-{head}', 'o1', '{head}', 'u1', 'user', 'u2', 'viewer')"
            for head in ("written", "copied")
        ),
        "INSERT INTO artifact_reads (id, org_id, head_id, version, reader_user_id) "
        "VALUES ('m1', 'o1', 'copied', 1, 'u2')",
    )


async def test_the_migration_goes_down_and_up_again_over_a_copy(monkeypatch: pytest.MonkeyPatch) -> None:
    """The downgrade deletes the copies (the release before would serve one whose work item is marked) and
    leaves what an assistant wrote, shared as it was; the upgrade brings no copy back, and the constraint
    and the cascade are there again."""
    import asyncpg
    from tranibor_api.config import reset_settings_cache
    from tranibor_api.db import session as db_session
    from tranibor_api.migrate import configuration

    await _prepare_postgres()
    monkeypatch.setenv("TRANIBOR_DATABASE_URL", _app_url(PG_URL))
    reset_settings_cache()
    await db_session.dispose_engine()
    config = configuration()
    heads = "SELECT id FROM artifact_heads ORDER BY id"
    try:
        # `migrations/env.py` calls `asyncio.run()`, refused inside a running loop: a thread each.
        await asyncio.to_thread(command.upgrade, config, REVISION)
        await _administer(PG_URL, *SEED)
        copy = _the_two_heads()
        await _administer(PG_URL, *copy)
        assert await _fetch(heads) == [("copied",), ("written",)]
        with pytest.raises(asyncpg.UniqueViolationError):
            await _administer(
                PG_URL,
                "INSERT INTO artifact_heads (id, org_id, owner_user_id, origin, name, source_work_item_id) "
                "VALUES ('twice', 'o1', 'u1', 'elsewhere', 'plan', 'w1')",
            )

        await asyncio.to_thread(command.downgrade, config, BEFORE)
        assert await _fetch(heads) == [("written",)]
        assert await _fetch("SELECT id FROM artifacts") == [("r1",)]
        assert await _fetch("SELECT head_id FROM artifact_grants") == [("written",)]
        assert await _fetch("SELECT id FROM artifact_reads") == []
        columns = (
            "SELECT table_name, column_name FROM information_schema.columns "
            "WHERE (table_name, column_name) IN (('artifact_heads', 'source_work_item_id'), "
            "('artifact_heads', 'owner_left_at'), "
            "('artifacts', 'source_version')) ORDER BY 1"
        )
        assert await _fetch(columns) == []

        await asyncio.to_thread(command.upgrade, config, "heads")
        assert len(await _fetch(columns)) == 3 and await _fetch(heads) == [("written",)]
        await _administer(PG_URL, copy[0])
        await _administer(PG_URL, "DELETE FROM work_items WHERE id = 'w1'")
        assert await _fetch(heads) == [("written",)], "the copy goes with its work item"
    finally:
        await db_session.dispose_engine()
        await _administer(PG_URL, "DROP SCHEMA public CASCADE", "CREATE SCHEMA public")
        reset_settings_cache()
