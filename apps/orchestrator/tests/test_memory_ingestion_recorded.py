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
