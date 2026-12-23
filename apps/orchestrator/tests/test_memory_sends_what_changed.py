"""A memory pass sends what changed since the previous one, not every closed ticket and open finding again.

Prod, 2026-12-23: every 15-minute pass of learning sent the same 209 facts (the year's closed work items,
the open findings), each embedded and rewritten by Ecphoria. Its store reached 5.7 GB, and every third pass
a batch stalled behind the store's write to disk and failed on its 10 s timeout.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from .conftest import Fixture

SOURCES = ["closed_issues", "findings", "deployments"]


async def _one_of_each_two_hours_ago(setup: Fixture) -> None:
    """A closed work item, an open finding and an ended deployment, last touched two hours ago."""
    from tranibor_api.db.models import Finding, Release, Run, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_core import utcnow

    before = utcnow() - timedelta(hours=2)
    async with session_scope() as session:
        item = await session.get(WorkItem, setup.work_item_id)
        assert item is not None
        item.closed_at = before
        session.add(
            Run(
                id="run-found",
                work_item_id=setup.work_item_id,
                project_id=setup.project_id,
                stage_role="implement",
                status="succeeded",
            )
        )
        await session.flush()
        session.add(
            Finding(
                id="finding-1",
                project_id=setup.project_id,
                origin_run_id="run-found",
                title="a flaky export",
                type="docs",
                severity="low",
                evidence="seen twice",
                status="created",
            )
        )
        session.add(
            Release(
                project_id=setup.project_id,
                env="prod",
                batch_no=0,
                status="done",
                items=[{"work_item_key": setup.tracker_key, "work_item_id": setup.work_item_id}],
            )
        )
    async with session_scope() as session:
        for model in (WorkItem, Finding, Release):
            for row in (await session.execute(_of_project(model, setup))).scalars():
                row.updated_at = before


def _of_project(model: Any, setup: Fixture) -> Any:
    from sqlalchemy import select

    return select(model).where(model.project_id == setup.project_id)


async def test_a_pass_with_the_cursor_sends_only_what_changed_since_the_previous_one(setup: Fixture) -> None:
    from tranibor_api.db.models import Finding
    from tranibor_api.db.session import session_scope
    from tranibor_orchestrator.activities.memory import ingest_sources

    await _one_of_each_two_hours_ago(setup)
    request: dict[str, Any] = {"project_slug": setup.project_slug, "sources": SOURCES}
    first = await ingest_sources(request)
    assert first["facts"] == 3, "the first pass (no cursor) reads everything"
    assert first["facts_watermark"]

    again = await ingest_sources({**request, "facts_since": first["facts_watermark"]})
    assert again["facts"] == 0, "nothing changed since the previous pass: nothing is sent again"

    async with session_scope() as session:
        finding = await session.get(Finding, "finding-1")
        assert finding is not None
        finding.evidence = "seen three times"
    newer = await ingest_sources({**request, "facts_since": again["facts_watermark"]})
    assert newer["facts"] == 1, "a finding changed after the cursor is sent"


async def test_a_pass_without_the_cursor_still_reads_everything(setup: Fixture) -> None:
    """A restarted loop or a requested re-import carries no cursor: every fact is sent, as before."""
    from tranibor_orchestrator.activities.memory import ingest_sources

    await _one_of_each_two_hours_ago(setup)
    request = {"project_slug": setup.project_slug, "sources": SOURCES}
    await ingest_sources(request)
    assert (await ingest_sources(request))["facts"] == 3
