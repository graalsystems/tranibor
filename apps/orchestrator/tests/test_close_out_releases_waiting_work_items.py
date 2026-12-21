"""The close of a work item starts what waited for it (S96-03, ADR 0308 §2).

`close_out` ends the blocker; once it committed, the work items that waited for it with a start asked are
started (a never-started one) or resumed (a paused one) through the activity's Temporal client, as the person
who asked. A retried `close_out` starts nothing twice, and a close without anything waiting never calls
Temporal.
"""

from __future__ import annotations

from typing import Any

import pytest
from tranibor_testkit.workflows import use_workflow

from .conftest import Fixture

pytestmark = pytest.mark.asyncio

ASKER = "lea@northwind.dev"


class Client:
    """The activity's Temporal client, recording what it is asked."""

    def __init__(self) -> None:
        self.started: list[tuple[str, dict[str, Any]]] = []
        self.signals: list[tuple[str, str, Any]] = []

    async def start_workflow(
        self, _name: str, payload: Any, *, id: str, task_queue: str, memo: dict[str, str]
    ) -> None:
        self.started.append((id, payload))

    def get_workflow_handle(self, workflow_id: str) -> Any:
        signals = self.signals

        class Handle:
            async def signal(self, name: str, payload: Any) -> None:
                signals.append((workflow_id, name, payload))

        return Handle()


async def _waiting(setup: Fixture, key: str, action: str, *, started: bool) -> str:
    """A work item of the project that waits for the fixture's, with `action` asked by `ASKER`."""
    from sqlalchemy import select
    from tranibor_api.db.models import Membership, Project, User, WorkItem, WorkItemDependency
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        project = await session.get(Project, setup.project_id)
        assert project is not None
        user = (await session.execute(select(User).where(User.email == ASKER))).scalar_one_or_none()
        if user is None:
            user = User(email=ASKER, display_name="Lea")
            session.add(user)
            await session.flush()
            session.add(Membership(user_id=user.id, org_id=project.org_id, project_id=None, role="org_admin"))
        item = WorkItem(
            project_id=setup.project_id,
            tracker_key=key,
            title=key,
            state="inbox",
            paused=started,
            temporal_wf_id=f"wi-{key}" if started else None,
            start_when_unblocked={"action": action, "user_id": user.id, "email": ASKER, "at": "2026-12-17"},
        )
        session.add(item)
        await session.flush()
        session.add(
            WorkItemDependency(
                project_id=setup.project_id, work_item_id=item.id, blocked_by_id=setup.work_item_id
            )
        )
        return str(item.id)


async def _done(setup: Fixture) -> None:
    """The fixture's work item at the end of a workflow of the core's: the `setup` project's default is the
    `software-delivery` plugin's `default-simple` (`merged`) only where the plugin is installed."""
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope

    await use_workflow(setup)
    async with session_scope(orgs="*") as session:
        row = await session.get(WorkItem, setup.work_item_id)
        assert row is not None
        row.state = "done"


async def test_closing_the_last_blocker_starts_and_resumes_what_waited(setup: Fixture) -> None:
    from temporalio.testing import ActivityEnvironment
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.temporal import interpreter_id
    from tranibor_orchestrator.activities.tracker import close_out

    fresh = await _waiting(setup, "BILLING-API-2", "mark_agent_ready", started=False)
    paused = await _waiting(setup, "BILLING-API-3", "resume", started=True)
    await _done(setup)
    client = Client()
    env = ActivityEnvironment(client=client)  # type: ignore[arg-type]
    payload = {"project_id": setup.project_id, "work_item_id": setup.work_item_id}
    result = await env.run(close_out, payload)
    assert len(result["started"]) == 1 and len(result["resumed"]) == 1
    (started_id, started_input) = client.started[0]
    assert started_input["work_item_id"] == fresh and len(client.started) == 1
    ((signalled, name, control),) = client.signals
    assert name == "control" and control["action"] == "resume" and control["by"] == ASKER
    async with session_scope(orgs="*") as session:
        rows = {row_id: await session.get(WorkItem, row_id) for row_id in (fresh, paused)}
    assert rows[fresh].temporal_wf_id == started_id and rows[fresh].start_when_unblocked is None
    assert signalled == interpreter_id(setup.project_slug, "BILLING-API-3") and rows[paused].paused is False
    # Retried: nothing is started or resumed twice.
    again = await env.run(close_out, payload)
    assert "started" not in again and len(client.started) == 1 and len(client.signals) == 1


async def test_a_close_with_nothing_waiting_calls_no_temporal(setup: Fixture) -> None:
    from tranibor_orchestrator.activities.tracker import close_out

    await _done(setup)
    # Outside an activity: `activity.client()` would raise, and the close would still end.
    result = await close_out({"project_id": setup.project_id, "work_item_id": setup.work_item_id})
    assert result["closed"] is True and "release_failed" not in result
