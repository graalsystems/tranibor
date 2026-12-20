# SPDX-License-Identifier: Apache-2.0
"""A delivered work item closes its tracker issue, naming its release (S22-28).

Nothing anywhere closed an issue: `close_out` mirrored the terminal state and stopped there. On the
dev tenant, `globex/tranibor-sandbox-dev#4` and `#6` went to production with the train
(`R-2026.10.10-1`, `R-2026.10.10-2`) and their GitHub issues stayed open.

The release train is gone (ADR 0302, S58-30d): what it left is a work item whose documents name the release
that deployed it (`deployed_release`). Here that is stored as a train's `finish_release` stored it, and the
work item ends.
"""

from __future__ import annotations

from typing import Any

import pytest
from tranibor_testkit.orchestrator import Fixture

pytestmark = [pytest.mark.asyncio, pytest.mark.usefixtures("train_templates", "train_policy")]

MARKER = "<!-- tranibor:delivered -->"  # ADR 0226
TAG = "R-2026.10.10-1"


async def _deliver(setup: Fixture) -> dict[str, Any]:
    """A work item a train deployed to `prod` before the removal, closed out as it ends."""
    from tranibor_api.db.models import Deployment, Release, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_orchestrator.activities.tracker import close_out

    async with session_scope() as session:
        release = Release(project_id=setup.project_id, env="prod", batch_no=1, status="deployed")
        session.add(release)
        await session.flush()
        session.add(Deployment(release_id=release.id, env="prod", revision=TAG, status="succeeded"))
        row = await session.get(WorkItem, setup.work_item_id)
        assert row is not None
        row.state, row.documents, row.closed_at = "deployed_prod", {"deployed_release": release.id}, None
    result: dict[str, Any] = await close_out(
        {"project_id": setup.project_id, "work_item_id": setup.work_item_id}
    )
    return result


async def test_a_work_item_delivered_by_the_train_closes_its_issue_naming_the_release(setup: Fixture) -> None:
    result = await _deliver(setup)
    assert result["tracker_closed"] is True

    tracker = setup.adapters.tracker
    item = tracker.items[setup.tracker_key]
    assert item.closed_at is not None, "the delivered work item's issue stays open"
    comment = tracker.status_comment(setup.tracker_key, MARKER)
    assert comment is not None
    assert f"release `{TAG}`" in comment and "`prod`" in comment, comment

    # A replayed close_out (activity retry) posts no second comment and does not reopen anything.
    from tranibor_orchestrator.activities.tracker import close_out

    closed_at = item.closed_at
    again = await close_out({"project_id": setup.project_id, "work_item_id": setup.work_item_id})
    assert again["tracker_closed"] is True
    assert [c.marker for c in item.comments].count(MARKER) == 1
    assert item.closed_at == closed_at


async def test_a_tracker_failure_does_not_kill_the_delivered_work_item(setup: Fixture) -> None:
    setup.adapters.tracker.failure = "GitHub 502"
    result = await _deliver(setup)
    assert result["tracker_closed"] is False
    assert setup.adapters.tracker.items[setup.tracker_key].closed_at is None


async def test_an_abandoned_or_never_released_work_item_is_not_closed(setup: Fixture) -> None:
    """Abandoned after a departure, or terminal without a train: neither is a delivery."""
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_orchestrator.activities.tracker import close_out

    for state, documents in (("abandoned", {"deployed_release": "r-1"}), ("deployed_prod", {})):
        async with session_scope() as session:
            row = await session.get(WorkItem, setup.work_item_id)
            assert row is not None
            row.state, row.documents, row.closed_at = state, documents, None
        result = await close_out({"project_id": setup.project_id, "work_item_id": setup.work_item_id})
        assert result["tracker_closed"] is False, state
    assert ("close_item", setup.tracker_key) not in setup.adapters.tracker.calls
