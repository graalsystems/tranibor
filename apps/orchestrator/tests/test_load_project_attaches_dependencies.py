"""A project's internal tracker records a `blocks` link in the platform's database (S96-02, ADR 0308 §1).

`load_project` builds the project's adapters from its connectors; the internal tracker it builds has no
database of its own, so the bundle attaches the platform's store: an activity's `link(a, b, "blocks")` makes
`b` wait for `a`.
"""

from __future__ import annotations

import pytest

from .conftest import Fixture

pytestmark = pytest.mark.asyncio


async def test_the_internal_tracker_of_a_bundle_records_what_a_work_item_waits_for(
    setup: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    from sqlalchemy import select
    from tranibor_adapters.tracker.internal import InternalTracker
    from tranibor_api.db.models import WorkItem, WorkItemDependency
    from tranibor_api.db.session import session_scope
    from tranibor_orchestrator.activities.base import load_project

    monkeypatch.delenv("TRANIBOR_FAKES", raising=False)
    async with session_scope(orgs="*") as session:
        blocker = WorkItem(
            project_id=setup.project_id, tracker_key="BILLING-API-1", title="First", state="inbox"
        )
        session.add(blocker)
    async with session_scope(orgs="*") as session:
        bundle = await load_project(session, setup.project_id)
    assert isinstance(bundle.adapters.tracker, InternalTracker)
    await bundle.adapters.tracker.link("BILLING-API-1", setup.tracker_key, "blocks")
    async with session_scope(orgs="*") as session:
        rows = (await session.execute(select(WorkItemDependency))).scalars().all()
    assert [(row.work_item_id, row.blocked_by_id) for row in rows] == [(setup.work_item_id, blocker.id)]
