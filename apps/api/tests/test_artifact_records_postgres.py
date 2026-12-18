# SPDX-License-Identifier: Apache-2.0
"""On PostgreSQL the DATABASE keeps an artifact's records to those who read its head, and a reader's private
records to that reader (S97-09b, ADR 0314 §2 and §3; migration `20261217_1000_artifact_records`).

Every statement here is plain SQL through a session scoped as a request scopes it (its organisations, its
user, and for a reader the subjects it holds): no application check stands between the session and the rows.
Another organisation, and a member no grant names, select no record; the owner and a reader select the shared
records and their own private ones, never another reader's; a viewer writes its own private records and no
shared one, and a session an `editor` grant names (S97-09c) writes the shared ones too.

Runs only against a real PostgreSQL (`TRANIBOR_TEST_DATABASE_URL`, see `docs/development.md`).
"""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from typing import Any

import pytest
from alembic import command
from sqlalchemy import delete, select, update
from sqlalchemy.exc import DBAPIError
from tranibor_adapters.fakes import FakeObjectStore

from .conftest import PG_URL, _administer, _app_url, _prepare_postgres, without_postgres

pytestmark = without_postgres

PAGE = b"<!doctype html><title>Board</title>"


async def _scene(pg_app: Any) -> dict[str, str]:
    """Organisations `a` and `b`. In `a`: an owner's page `board`, published and shared with `reader` and
    `second`, holding a shared record and a private record of each of the three; a member no grant names. In
    `b`: nothing of it."""
    from tranibor_api.db.models import ArtifactDataRecord, ArtifactGrant, Membership, Organization, User
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import person_artifacts
    from tranibor_core import utcnow

    store = FakeObjectStore()
    async with session_scope(orgs="*") as session:
        org, elsewhere = Organization(slug="a", name="A"), Organization(slug="b", name="B")
        people = {
            name: User(oidc_sub=f"dev|{name}@a.test", email=f"{name}@a.test", display_name=name)
            for name in ("owner", "reader", "second", "member")
        }
        session.add_all([org, elsewhere, *people.values()])
        await session.flush()
        session.add_all(Membership(user_id=p.id, org_id=org.id, role="viewer") for p in people.values())
        head, _ = await person_artifacts.write_revision(
            session,
            store,
            org_id=org.id,
            owner_user_id=people["owner"].id,
            origin="conv-1",
            name="board",
            type_="html",
            data=PAGE,
        )
        head.published_version = 1
        head.published_at = utcnow()
        session.add_all(
            ArtifactGrant(
                org_id=org.id,
                head_id=head.id,
                owner_user_id=people["owner"].id,
                subject_type="user",
                subject=people[name].id,
                role="viewer",
            )
            for name in ("reader", "second")
        )
        rows = [("steps", "shared", None, "s1")] + [
            ("notes", "private", people[name].id, f"n-{name}") for name in ("owner", "reader", "second")
        ]
        session.add_all(
            ArtifactDataRecord(
                org_id=org.id,
                head_id=head.id,
                collection=collection,
                scope=scope,
                owner_user_id=owner,
                record_id=record_id,
                data={"text": record_id},
                version=1,
                updated_by=people["owner"].id,
            )
            for collection, scope, owner, record_id in rows
        )
        await session.flush()
        return {
            "org": org.id,
            "elsewhere": elsewhere.id,
            "head": head.id,
            **{name: person.id for name, person in people.items()},
        }


def _held(ids: dict[str, str], name: str, org: str = "org") -> list[str]:
    """What a reader's door states for `name`: their own id and the organisation."""
    return [f"{ids[org]}:user:{ids[name]}", f"{ids[org]}:org:{ids[org]}"]


async def _seen(user: str | None, subjects: Sequence[str] = (), orgs: Sequence[str] = ("a",)) -> set[str]:
    from tranibor_api.db.models import ArtifactDataRecord
    from tranibor_api.db.session import name_the_subjects, name_the_user, session_scope

    async with session_scope(orgs=list(orgs)) as session:
        if user is not None:
            await name_the_user(session, user)
        if subjects:
            await name_the_subjects(session, subjects)
        return set((await session.execute(select(ArtifactDataRecord.record_id))).scalars())


async def _as(user: str, subjects: Sequence[str] = ()) -> Any:
    from tranibor_api.db.session import name_the_subjects, name_the_user, session_scope

    scope = session_scope(orgs=["a"])
    session = await scope.__aenter__()
    await name_the_user(session, user)
    if subjects:
        await name_the_subjects(session, subjects)
    return scope, session


async def test_nobody_outside_the_artifact_selects_a_record(pg_app: Any) -> None:
    ids = await _scene(pg_app)
    assert await _seen(ids["member"]) == set()
    assert await _seen(ids["member"], _held(ids, "member")) == set(), "a member no grant names"
    assert await _seen(ids["reader"]) == set(), "a reader's own session, before the door says who it is"
    assert await _seen(None) == set()
    # The reader's true subjects, from a session scoped to another organisation, or to none.
    assert await _seen(ids["reader"], _held(ids, "reader"), orgs=("b",)) == set()
    assert await _seen(ids["reader"], _held(ids, "reader"), orgs=()) == set()


async def test_the_owner_and_each_reader_select_the_shared_records_and_only_their_own_private_ones(
    pg_app: Any,
) -> None:
    ids = await _scene(pg_app)
    assert await _seen(ids["owner"]) == {"s1", "n-owner"}, "the owner reads no reader's private record"
    assert await _seen(ids["reader"], _held(ids, "reader")) == {"s1", "n-reader"}
    assert await _seen(ids["second"], _held(ids, "second")) == {"s1", "n-second"}
    # Unpublished, the head is read by nobody but its owner, and so are its records.
    from tranibor_api.db.models import ArtifactHead
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        await session.execute(
            update(ArtifactHead).where(ArtifactHead.id == ids["head"]).values(published_version=None)
        )
    assert await _seen(ids["reader"], _held(ids, "reader")) == set()
    assert await _seen(ids["owner"]) == {"s1", "n-owner"}


async def _write(user: str, subjects: Sequence[str], statement: Any) -> int:
    """The number of rows `statement` changed in that session; raises what the policy raises."""
    scope, session = await _as(user, subjects)
    try:
        done = await session.execute(statement.execution_options(synchronize_session=False))
        await session.flush()
    except BaseException as error:
        await scope.__aexit__(type(error), error, error.__traceback__)
        raise
    await scope.__aexit__(None, None, None)
    return int(done.rowcount or 0)


def _record(ids: dict[str, str], record_id: str, scope: str, owner: str | None) -> Any:
    from tranibor_api.db.models import ArtifactDataRecord

    return ArtifactDataRecord(
        org_id=ids["org"],
        head_id=ids["head"],
        collection="steps" if scope == "shared" else "notes",
        scope=scope,
        owner_user_id=owner,
        record_id=record_id,
        data={},
        version=1,
        updated_by=owner or ids["owner"],
    )


async def _insert(user: str, subjects: Sequence[str], row: Any) -> None:
    scope, session = await _as(user, subjects)
    try:
        session.add(row)
        await session.flush()
    except BaseException as error:
        await scope.__aexit__(type(error), error, error.__traceback__)
        raise
    await scope.__aexit__(None, None, None)


async def test_a_viewer_writes_its_own_private_records_and_no_shared_one(pg_app: Any) -> None:
    from tranibor_api.db.models import ArtifactDataRecord

    ids = await _scene(pg_app)
    reader = (ids["reader"], _held(ids, "reader"))
    table = ArtifactDataRecord
    await _insert(*reader, _record(ids, "n-reader-2", "private", ids["reader"]))
    assert await _write(*reader, update(table).where(table.record_id == "n-reader").values(version=2)) == 1
    with pytest.raises(DBAPIError, match="row-level security"):
        await _insert(*reader, _record(ids, "s-reader", "shared", None))
    with pytest.raises(DBAPIError, match="row-level security"):
        await _insert(*reader, _record(ids, "n-forged", "private", ids["second"]))
    # A shared record, and another reader's private one, are not even there to change.
    assert await _write(*reader, update(table).where(table.record_id == "s1").values(version=9)) == 0
    assert await _write(*reader, delete(table).where(table.record_id == "s1")) == 0
    assert await _write(*reader, delete(table).where(table.record_id == "n-second")) == 0
    # The owner writes the shared ones.
    assert await _write(ids["owner"], (), update(table).where(table.record_id == "s1").values(version=2)) == 1
    assert await _seen(ids["owner"]) == {"s1", "n-owner"}
    assert await _seen(*reader) == {"s1", "n-reader", "n-reader-2"}


async def test_a_session_an_editor_grant_names_writes_the_shared_records(pg_app: Any) -> None:
    from tranibor_api.db.models import ArtifactDataRecord, ArtifactGrant
    from tranibor_api.db.session import session_scope

    ids = await _scene(pg_app)
    async with session_scope(orgs="*") as session:
        await session.execute(
            update(ArtifactGrant)
            .where(ArtifactGrant.subject == ids["second"])
            .values(role="editor")
            .execution_options(synchronize_session=False)
        )
    table = ArtifactDataRecord
    editor = (ids["second"], _held(ids, "second"))
    await _insert(*editor, _record(ids, "s-editor", "shared", None))
    assert await _write(*editor, update(table).where(table.record_id == "s1").values(version=2)) == 1
    # ... and still no other reader's private record; and the viewer beside it still writes no shared one.
    assert await _write(*editor, delete(table).where(table.record_id == "n-reader")) == 0
    assert (
        await _write(ids["reader"], _held(ids, "reader"), delete(table).where(table.record_id == "s1")) == 0
    )
    assert await _write(*editor, delete(table).where(table.record_id == "s-editor")) == 1


# ───────────────────────── the migration, down and up again ─────────────────────────

REVISION = "8e3a6c1d9f27"
BEFORE = "f1aec240a62d"
POLICIES = {
    "artifact_records_org_isolation",
    *(f"artifact_records_head_{command}" for command in ("select", "insert", "update", "delete")),
}


async def _fetch(statement: str) -> list[tuple[Any, ...]]:
    import asyncpg

    connection = await asyncpg.connect(PG_URL.replace("postgresql+asyncpg://", "postgresql://"))
    try:
        return [tuple(row.values()) for row in await connection.fetch(statement)]
    finally:
        await connection.close()


async def test_the_migration_goes_down_and_up_again(monkeypatch: pytest.MonkeyPatch) -> None:
    from tranibor_api.config import reset_settings_cache
    from tranibor_api.db import session as db_session
    from tranibor_api.migrate import configuration

    await _prepare_postgres()
    monkeypatch.setenv("TRANIBOR_DATABASE_URL", _app_url(PG_URL))
    reset_settings_cache()
    await db_session.dispose_engine()
    config = configuration()
    try:
        await asyncio.to_thread(command.upgrade, config, REVISION)
        policies = {
            name
            for (name,) in await _fetch(
                "SELECT policyname FROM pg_policies WHERE tablename = 'artifact_records'"
            )
        }
        assert policies == POLICIES
        forced = await _fetch(
            "SELECT relname FROM pg_class"
            " WHERE relname = 'artifact_records' AND relrowsecurity AND relforcerowsecurity"
        )
        assert forced == [("artifact_records",)], "forced, for the table's owner too"
        await asyncio.to_thread(command.downgrade, config, BEFORE)
        assert await _fetch("SELECT to_regclass('public.artifact_records') IS NULL") == [(True,)]
        assert await _fetch("SELECT count(*) FROM pg_policies WHERE tablename = 'artifact_records'") == [(0,)]
        await asyncio.to_thread(command.upgrade, config, "heads")
        assert await _fetch("SELECT to_regclass('public.artifact_records') IS NOT NULL") == [(True,)]
    finally:
        await db_session.dispose_engine()
        await _administer(PG_URL, "DROP SCHEMA public CASCADE", "CREATE SCHEMA public")
        reset_settings_cache()
