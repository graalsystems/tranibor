# SPDX-License-Identifier: Apache-2.0
"""`close_out` ends the actions nobody approved in time (S100-17, #3956)."""

from __future__ import annotations

import pytest

from .conftest import Fixture

pytestmark = pytest.mark.asyncio


async def _propose(setup: Fixture, origin: str, status: str = "pending_approval") -> str:
    from tranibor_api.db.models import Action, Project
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        project = await session.get(Project, setup.project_id)
        assert project is not None
        action = Action(
            org_id=project.org_id,
            project_id=project.id,
            work_item_id=setup.work_item_id,
            origin=origin,
            kind="content.publish",
            title="Publish the post",
            params={},
            effects=[],
            approval={},
            decisions=[],
            proposed_by={"kind": "system", "id": "system"},
            status=status,
        )
        session.add(action)
        await session.flush()
        return action.id


async def _end_in(setup: Fixture, outcome: str | None) -> None:
    """Its interpreter ends in a terminal state of `outcome`, or where the work item stood (a stop)."""
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.definitions import work_item_workflow, workflow_model
    from tranibor_orchestrator.activities.tracker import close_out

    async with session_scope() as session:
        item = await session.get(WorkItem, setup.work_item_id)
        assert item is not None
        if outcome is not None:
            states = workflow_model(await work_item_workflow(session, item)).states
            item.state = next(n for n, s in states.items() if s.terminal and str(s.outcome) == outcome)
    await close_out({"project_id": setup.project_id, "work_item_id": setup.work_item_id})
    # Replayed (an activity retry): nothing changes twice.
    await close_out({"project_id": setup.project_id, "work_item_id": setup.work_item_id})


async def _read(action_id: str) -> tuple[str, list[str]]:
    from tranibor_api.db.models import Action
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        action = await session.get(Action, action_id)
        assert action is not None
        return action.status, [str(d["by"]) for d in action.decisions or []]


async def test_a_stopped_work_item_ends_every_action_that_waited(setup: Fixture) -> None:
    step, tool = await _propose(setup, "transition"), await _propose(setup, "tool")
    done = await _propose(setup, "transition", "succeeded")
    await _end_in(setup, None)
    assert await _read(step) == ("rejected", ["the platform"])
    assert await _read(tool) == ("rejected", ["the platform"])
    assert await _read(done) == ("succeeded", []), "what was played is left as it is"


async def test_a_delivered_work_item_keeps_the_write_its_agent_proposed(setup: Fixture) -> None:
    step, tool = await _propose(setup, "transition"), await _propose(setup, "tool")
    await _end_in(setup, "success")
    assert await _read(step) == ("rejected", ["the platform"])
    assert await _read(tool) == ("pending_approval", []), "a person may still approve it (ADR 0251)"
