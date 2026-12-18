# SPDX-License-Identifier: Apache-2.0
"""On PostgreSQL the DATABASE keeps the owner's openings of a page (S97-09e, ADR 0314 §6; migration
`20261217_2000_artifact_page_openings`): only the head's owner records that they opened a revision, those who
read the head see that it was opened, nobody else sees anything, and nobody but the platform changes or
removes an opening, so that a reader cannot open new code to the records in the owner's place.

Plain SQL through sessions scoped as a request scopes them, as in `test_artifact_records_postgres.py`, whose
scene this reuses: no application check stands between the session and the rows.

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

from .conftest import PG_URL, _administer, _app_url, _prepare_postgres, without_postgres
from .test_artifact_records_postgres import _fetch, _held, _insert, _scene, _write

pytestmark = without_postgres


async def _revision(ids: dict[str, str]) -> str:
    from tranibor_api.db.models import ArtifactRecord
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        found = await session.execute(select(ArtifactRecord.id).where(ArtifactRecord.head_id == ids["head"]))
        return str(found.scalar_one())


def _opening(ids: dict[str, str], revision: str) -> Any:
    from tranibor_api.db.models import ArtifactPageOpening
    from tranibor_core import utcnow

    return ArtifactPageOpening(
        org_id=ids["org"], head_id=ids["head"], revision_id=revision, opened_at=utcnow()
    )


async def _openings(user: str | None, subjects: Sequence[str] = (), orgs: Sequence[str] = ("a",)) -> int:
    from tranibor_api.db.models import ArtifactPageOpening
    from tranibor_api.db.session import name_the_subjects, name_the_user, session_scope

    async with session_scope(orgs=list(orgs)) as session:
        if user is not None:
            await name_the_user(session, user)
        if subjects:
            await name_the_subjects(session, subjects)
        return len((await session.execute(select(ArtifactPageOpening.id))).all())


async def test_only_the_owner_records_an_opening_and_its_readers_alone_see_it(pg_app: Any) -> None:
    from tranibor_api.db.models import ArtifactPageOpening

    table = ArtifactPageOpening
    ids = await _scene(pg_app)
    revision = await _revision(ids)
    reader = (ids["reader"], _held(ids, "reader"))
    for who in (reader, (ids["member"], _held(ids, "member"))):
        with pytest.raises(DBAPIError, match="row-level security"):
            await _insert(*who, _opening(ids, revision))
    assert await _openings(ids["owner"]) == 0
    await _insert(ids["owner"], (), _opening(ids, revision))
    assert await _openings(ids["owner"]) == 1
    assert await _openings(*reader) == 1
    assert await _openings(ids["second"], _held(ids, "second")) == 1
    assert await _openings(ids["member"], _held(ids, "member")) == 0, "a member no grant names"
    assert await _openings(ids["reader"], _held(ids, "reader"), orgs=("b",)) == 0
    assert await _openings(None) == 0
    # Never changed nor removed but by the platform, not even by the owner.
    for who in (reader, (ids["owner"], ())):
        assert await _write(*who, delete(table).where(table.revision_id == revision)) == 0
        assert await _write(*who, update(table).values(opened_at=table.opened_at)) == 0
    assert await _openings(ids["owner"]) == 1


REVISION = "3c7b1e9a5d40"
BEFORE = "8e3a6c1d9f27"
TABLE = "artifact_page_openings"
COMMANDS = ("select", "insert", "update", "delete")
POLICIES = {f"{TABLE}_org_isolation", *(f"{TABLE}_head_{command}" for command in COMMANDS)}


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
        found = await _fetch(f"SELECT policyname FROM pg_policies WHERE tablename = '{TABLE}'")
        assert {name for (name,) in found} == POLICIES
        forced = await _fetch(
            f"SELECT relname FROM pg_class WHERE relname = '{TABLE}'"
            " AND relrowsecurity AND relforcerowsecurity"
        )
        assert forced == [(TABLE,)], "forced, for the table's owner too"
        await asyncio.to_thread(command.downgrade, config, BEFORE)
        assert await _fetch(f"SELECT to_regclass('public.{TABLE}') IS NULL") == [(True,)]
        assert await _fetch("SELECT to_regclass('public.artifact_records') IS NOT NULL") == [(True,)]
        await asyncio.to_thread(command.upgrade, config, "heads")
        assert await _fetch(f"SELECT to_regclass('public.{TABLE}') IS NOT NULL") == [(True,)]
    finally:
        await db_session.dispose_engine()
        await _administer(PG_URL, "DROP SCHEMA public CASCADE", "CREATE SCHEMA public")
        reset_settings_cache()
