# SPDX-License-Identifier: Apache-2.0
"""What PostgreSQL itself holds of what a workflow published through a person, and of what they took back
(S95-12, ADR 0295 §14; migration `20261214_1500_output_publications`).

The row is its owner's alone, in their organisation: another member neither reads it nor writes one under the
owner's name. Two steps accepted at once, in two transactions, share once. A version committed while the
publication waits for the ticket, or while a person decides, is not the one published. Then the migration,
down and up again over a row: what was published stays shared.

Runs only against a real PostgreSQL (`TRANIBOR_TEST_DATABASE_URL`, see `docs/development.md`).
"""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from alembic import command
from sqlalchemy import func, select, update
from sqlalchemy.exc import DBAPIError
from tranibor_adapters.fakes import FakeObjectStore
from tranibor_contracts import Publication

from .conftest import PG_URL, _administer, _app_url, _prepare_postgres, without_postgres
from .kits.workflow_publications import APPROVED

pytestmark = [without_postgres, pytest.mark.filterwarnings("ignore:Did not recognize type 'vector'")]

REVISION = "5e9a3c7d1b48"
BEFORE = "8d4b2f6e1a35"


async def _scene() -> dict[str, str]:
    """Organisation `a`, its project, a ticket `owner` started with one output, and another member."""
    from tranibor_api.db.models import Membership, Organization, Project, Run, User, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.artifacts import record_inline_outputs

    async with session_scope(orgs="*") as session:
        org = Organization(slug="a", name="A")
        people = {
            name: User(oidc_sub=f"dev|{name}@a.test", email=f"{name}@a.test", display_name=name)
            for name in ("owner", "member")
        }
        session.add_all([org, *people.values()])
        await session.flush()
        session.add_all(Membership(user_id=p.id, org_id=org.id, role="viewer") for p in people.values())
        project = Project(org_id=org.id, slug="billing", name="Billing", status="active", config={})
        session.add(project)
        await session.flush()
        item = WorkItem(
            project_id=project.id,
            tracker_key="BILLING-1",
            title="T",
            state="review",
            initiated_by="person:owner@a.test",
        )
        session.add(item)
        await session.flush()
        run = Run(
            id="run-1",
            work_item_id=item.id,
            project_id=project.id,
            stage_role="write",
            status="succeeded",
            stage_input={},
        )
        session.add(run)
        await session.flush()
        await record_inline_outputs(
            session, org_id=org.id, item=item, run=run, outputs={"report": "# One"}, types={}
        )
        return {"org": org.id, "item": item.id, **{name: p.id for name, p in people.items()}}


async def _step(ids: dict[str, str], key: str, version: int = 1) -> dict[str, Any]:
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.workflow_publications import Step, publish_output

    async with session_scope(orgs="*") as session:
        at = Step(ids["item"], "monthly-report", 1, "write", key, "run-1", version)
        to = Publication.model_validate({"to": ["project", "organisation"]})
        return await publish_output(session, FakeObjectStore(), at, "report", to)


async def test_the_row_is_its_owners_alone(pg_app: Any) -> None:
    from tranibor_api.db.models import OutputPublication
    from tranibor_api.db.session import name_the_user, session_scope

    ids = await _scene()
    assert len((await _step(ids, "one"))["published"]) == 2

    async def seen(user: str | None, org: str = "a") -> int:
        async with session_scope(orgs=[org]) as session:
            await name_the_user(session, ids[user] if user else None)
            counted = await session.execute(select(func.count()).select_from(OutputPublication))
            return int(counted.scalar_one())

    assert [await seen("owner"), await seen("member"), await seen(None)] == [1, 0, 0]
    assert await seen("owner", org="b") == 0

    async def write(user: str, name: str) -> None:
        async with session_scope(orgs=["a"]) as session:
            await name_the_user(session, ids[user])
            session.add(
                OutputPublication(
                    org_id=ids["org"], work_item_id=ids["item"], name=name, owner_user_id=ids["owner"]
                )
            )

    with pytest.raises(DBAPIError, match="row-level security"):
        await write("member", "forged")
    await write("owner", "theirs")
    async with session_scope(orgs=["a"]) as session:
        await name_the_user(session, ids["member"])
        done: Any = await session.execute(update(OutputPublication).values(withdrawn=["*"]))
        assert done.rowcount == 0


async def test_two_steps_at_once_share_once(pg_app: Any) -> None:
    """Two attempts of the activity that overlap (the first one's answer was lost, and it still runs)."""
    from tranibor_api.db.models import ArtifactGrant, ArtifactHead, ArtifactRecord, AuditLog, Event
    from tranibor_api.db.session import session_scope

    ids = await _scene()
    done = await asyncio.gather(_step(ids, "one"), _step(ids, "one"), _step(ids, "two"))
    assert sorted(len(each["published"]) for each in done) == [0, 0, 2]
    async with session_scope(orgs="*") as session:
        counted = {}
        for name, query in {
            "heads": select(ArtifactHead.id),
            "versions": select(ArtifactRecord.id).where(ArtifactRecord.head_id.is_not(None)),
            "grants": select(ArtifactGrant.id),
            "shares": select(AuditLog.id).where(AuditLog.action == "artifact.share"),
            "events": select(Event.id).where(Event.type.like("%.output_%")),
        }.items():
            counted[name] = len((await session.execute(query)).all())
    assert counted == {"heads": 1, "versions": 1, "grants": 2, "shares": 2, "events": 1}


async def _write(session: Any, ids: dict[str, str], content: str) -> None:
    """The next version of the report, in this transaction."""
    from tranibor_api.db.models import Run, WorkItem
    from tranibor_api.services.artifacts import record_inline_outputs

    item, run = await session.get(WorkItem, ids["item"]), await session.get(Run, "run-1")
    await record_inline_outputs(
        session, org_id=ids["org"], item=item, run=run, outputs={"report": content}, types={}
    )


async def _published() -> list[str]:
    """What the readers of every copy read now."""
    from tranibor_api.db.models import ArtifactHead, ArtifactRecord
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        read = select(ArtifactRecord.content).join(
            ArtifactHead,
            (ArtifactHead.id == ArtifactRecord.head_id)
            & (ArtifactHead.published_version == ArtifactRecord.version),
        )
        return [str(content) for content in (await session.execute(read)).scalars()]


async def test_a_version_committed_while_the_publication_waits_is_not_published(pg_app: Any) -> None:
    """The activity waits for the ticket's row, whose holder commits the next version: the first thing it can
    read is a version nobody accepted."""
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope

    ids = await _scene()
    async with session_scope(orgs="*") as session:
        await session.execute(select(WorkItem.id).where(WorkItem.id == ids["item"]).with_for_update())
        waiting = asyncio.create_task(_step(ids, "one"))
        done, _ = await asyncio.wait({waiting}, timeout=1)
        assert not done, "the publication takes the ticket's row"
        await _write(session, ids, "# Two")
    assert len((await waiting)["published"]) == 2
    assert await _published() == ["# One"]


async def test_a_version_committed_while_the_person_decides_is_not_published(pg_app: Any) -> None:
    """Written, and not committed, when their decision reads what they approve; committed before the decision
    is, and before anything is published."""
    from tranibor_api.db.models import Project, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.rbac import SYSTEM
    from tranibor_api.services.definitions import publish_workflow
    from tranibor_api.services.workflow_publications import approved_versions

    ids = await _scene()
    async with session_scope(orgs="*") as session:
        item = await session.get(WorkItem, ids["item"])
        assert item is not None
        project = await session.get(Project, item.project_id)
        assert project is not None
        item.workflow_def_id = (await publish_workflow(session, SYSTEM, project, APPROVED)).id
    async with session_scope(orgs=["a"]) as deciding, session_scope(orgs="*") as writing:
        await _write(writing, ids, "# Two")
        item = await deciding.get(WorkItem, ids["item"])
        assert item is not None
        approved = await approved_versions(deciding, item, "approve")
    assert approved == {"report": 1}
    await _step(ids, "one", approved["report"])
    assert await _published() == ["# One"]


async def _fetch(statement: str) -> list[tuple[Any, ...]]:
    import asyncpg

    connection = await asyncpg.connect(PG_URL.replace("postgresql+asyncpg://", "postgresql://"))
    try:
        return [tuple(row.values()) for row in await connection.fetch(statement)]
    finally:
        await connection.close()


async def test_the_migration_goes_down_and_up_again_over_a_publication(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from tranibor_api.config import reset_settings_cache
    from tranibor_api.db import session as db_session
    from tranibor_api.migrate import configuration

    await _prepare_postgres()
    monkeypatch.setenv("TRANIBOR_DATABASE_URL", _app_url(PG_URL))
    reset_settings_cache()
    await db_session.dispose_engine()
    config = configuration()
    table = "SELECT to_regclass('public.output_publications') IS NOT NULL"
    policies = "SELECT policyname FROM pg_policies WHERE tablename = 'output_publications' ORDER BY 1"
    grants = "SELECT subject_type FROM artifact_grants ORDER BY 1"
    try:
        # `migrations/env.py` calls `asyncio.run()`, refused inside a running loop: a thread each.
        await asyncio.to_thread(command.upgrade, config, "heads")
        ids = await _scene()
        await _step(ids, "one")
        assert await _fetch("SELECT workflow, version FROM output_publications") == [("monthly-report", 1)]
        named = [("output_publications_org_isolation",), ("output_publications_owner_only",)]
        walled = [named[0], named[1], ("output_publications_project_wall",)]  # S112-11, at the head
        assert await _fetch(policies) == walled

        await asyncio.to_thread(command.downgrade, config, BEFORE)
        assert await _fetch(table) == [(False,)]
        assert await _fetch(grants) == [("org",), ("project",)], "what was published stays shared"

        await asyncio.to_thread(command.upgrade, config, REVISION)
        assert await _fetch(table) == [(True,)] and await _fetch(policies) == named
        assert await _fetch("SELECT id FROM output_publications") == []
    finally:
        await db_session.dispose_engine()
        await _administer(PG_URL, "DROP SCHEMA public CASCADE", "CREATE SCHEMA public")
        reset_settings_cache()
