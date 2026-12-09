"""How a project's memory loop last went is kept (#2776).

On dev, the embedding provider ran out of credit: every `ingest_sources` failed for a week, Temporal
retried, and nothing in the product said so. Now each cycle leaves its outcome on the project, the
failure kept although the cycle's own session rolled back.
"""

from __future__ import annotations

from typing import Any

import pytest

from .conftest import Fixture


async def _record(setup: Fixture) -> Any:
    from sqlalchemy import select
    from tranibor_api.db.models import MemoryIngestionRecord
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        return (
            await session.execute(
                select(MemoryIngestionRecord).where(MemoryIngestionRecord.project_id == setup.project_id)
            )
        ).scalar_one_or_none()


async def _finding(setup: Fixture) -> None:
    from tranibor_api.db.models import Finding
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        session.add(
            Finding(
                project_id=setup.project_id,
                title="a lesson",
                type="bug",
                severity="medium",
                evidence="the evidence",
                status="created",
            )
        )


async def test_a_failing_cycle_is_recorded_then_cleared_by_a_success(
    setup: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_orchestrator.activities.memory import ingest_sources

    await _finding(setup)
    memory = setup.adapters.memory

    async def refused(namespace: str, events: list[dict[str, Any]]) -> None:
        raise RuntimeError("POST /api/v1/events → 504 : embedding provider: no credits")

    monkeypatch.setattr(memory, "ingest_events", refused)
    with pytest.raises(RuntimeError):
        await ingest_sources({"project_slug": setup.project_slug, "sources": ["findings"]})

    failed = await _record(setup)
    assert failed is not None and failed.failing
    assert "no credits" in failed.last_error

    monkeypatch.undo()
    result = await ingest_sources({"project_slug": setup.project_slug, "sources": ["findings"]})

    done = await _record(setup)
    assert not done.failing
    assert done.last_facts == result["facts"] >= 1
    assert "no credits" in done.last_error, "the last error stays readable"


async def _switch_memory_off(setup: Fixture) -> None:
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import active_policy, policy_model

    async with session_scope() as session:
        row = await active_policy(session, setup.project_id)
        assert row is not None
        model = policy_model(row)
        model.memory.enabled = False
        row.json_doc = model.model_dump(mode="json", exclude_none=True)


async def test_a_failure_kept_before_the_memory_was_switched_off_is_cleared(
    setup: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_orchestrator.activities.memory import ingest_sources

    await _finding(setup)

    async def refused(namespace: str, events: list[dict[str, Any]]) -> None:
        raise RuntimeError("no credits")

    monkeypatch.setattr(setup.adapters.memory, "ingest_events", refused)
    with pytest.raises(RuntimeError):
        await ingest_sources({"project_slug": setup.project_slug, "sources": ["findings"]})
    assert (await _record(setup)).failing

    await _switch_memory_off(setup)
    result = await ingest_sources({"project_slug": setup.project_slug, "sources": ["findings"]})

    assert result["skipped"] == "memory disabled"
    assert await _record(setup) is None, "a memory that is off no longer learns: nothing left to alert on"


async def test_two_organisations_with_a_same_slug_project_each_keep_their_own_failure(
    setup: Fixture,
) -> None:
    from sqlalchemy import select
    from tranibor_api.db.models import MemoryIngestionRecord, Organization, Project
    from tranibor_api.db.session import session_scope
    from tranibor_orchestrator.activities.memory import ingest_sources

    async with session_scope(orgs="*") as session:
        mine = await session.get(Project, setup.project_id)
        assert mine is not None
        org_id = mine.org_id
    async with session_scope() as session:
        other = Organization(slug="acme", name="Acme")
        session.add(other)
        await session.flush()
        twin = Project(org_id=other.id, slug=setup.project_slug, name="Twin", status="active", config={})
        session.add(twin)
        await session.flush()
        twin_id = twin.id

    # The slug alone names two projects: the cycle refuses it...
    with pytest.raises(ValueError, match="ambiguous"):
        await ingest_sources({"project_slug": setup.project_slug, "sources": []})

    # ...and the organisation's id (what the loop carries) or slug picks its own project.
    for scope in ({"project_org_id": org_id}, {"org": "northwind"}):
        result = await ingest_sources({"project_slug": setup.project_slug, "sources": [], **scope})
        assert result["facts"] == 0

    assert (await _record(setup)) is not None
    async with session_scope(orgs="*") as session:
        rows = (
            (
                await session.execute(
                    select(MemoryIngestionRecord).where(MemoryIngestionRecord.project_id == twin_id)
                )
            )
            .scalars()
            .all()
        )
    assert rows == []
