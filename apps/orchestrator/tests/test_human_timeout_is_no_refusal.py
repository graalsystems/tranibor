"""A human step nobody answered goes to the workflow's `on_timeout` state, not to `on_reject` (#2513).

Silence read as a send-back: the item went back to its refining state and the agent ran again, on its
person's own subscription on a personal installation, every `timeout_hours`, with no feedback to act on.
Real interpreter, fakes, Temporal's test server with its timers skipped; the history replays and is
archived (`HUMAN_TIMEOUT_IS_NO_REFUSAL`).
"""

from __future__ import annotations

import asyncio
import json
import pathlib
from datetime import timedelta
from typing import Any

import pytest

from .conftest import Fixture, recording_history, stage_result

pytestmark = pytest.mark.asyncio

HISTORY = (
    pathlib.Path(__file__).resolve().parents[3]
    / "tests"
    / "replay"
    / "histories"
    / "wi-human-timeout-is-no-refusal-2513.json"
)

BRIEF = """apiVersion: tranibor/v1
kind: Workflow
metadata: { name: brief-then-approve, version: 1 }
initial: inbox
actors:
  writer: { type: agent, role: refine, model: "profile:standard" }
  owner: { type: human, group: maintainers, sla_hours: 1 }
states:
  inbox: { display: To do }
  review: { display: Review, kind: wait }
  accepted: { display: Accepted, terminal: true }
  needs_human: { display: Needs a human, kind: wait }
  abandoned: { display: Abandoned, terminal: true }
transitions:
  - { id: t-brief, from: inbox, to: review, by: writer, outputs: [brief] }
  - { id: t-approve, from: review, to: accepted, by: owner, on_reject: inbox, timeout_hours: 2 }
  - { id: t-abandon, from: needs_human, to: abandoned, by: owner }
defaults:
  from_any_agent_state: { on_timeout: needs_human, on_question: needs_human }
  needs_human: { on_answer: resume, on_abandon: abandoned }
"""


async def _start(setup: Fixture, temporal_env: Any) -> Any:
    from tranibor_api.db.models import Project, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.rbac import SYSTEM
    from tranibor_api.services.definitions import publish_workflow
    from tranibor_api.temporal import interpreter_id

    async with session_scope() as session:
        project = await session.get(Project, setup.project_id)
        assert project is not None
        definition = await publish_workflow(session, SYSTEM, project, BRIEF)
        item = await session.get(WorkItem, setup.work_item_id)
        assert item is not None
        item.workflow_def_id = definition.id
    return await temporal_env.client.start_workflow(
        "WorkflowInterpreter",
        {
            "project_id": setup.project_id,
            "project_slug": setup.project_slug,
            "work_item_id": setup.work_item_id,
            "tracker_key": setup.tracker_key,
        },
        id=interpreter_id("northwind", setup.project_slug, setup.tracker_key),
        task_queue="test",
    )


async def test_an_unanswered_step_goes_to_on_timeout_and_starts_no_agent_again(
    setup: Fixture, temporal_env: Any, worker_factory: Any
) -> None:
    from temporalio.worker import Replayer
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_orchestrator.extension_parts import all_workflows

    asked: list[str] = []

    def play(stage_input: Any) -> Any:
        asked.append(stage_input.transition.id)
        return stage_result("the brief", outputs={"brief": "# Brief"})

    setup.adapters.executor.handler = play

    async def state_of() -> str:
        async with session_scope() as session:
            item = await session.get(WorkItem, setup.work_item_id)
            assert item is not None
            return item.state

    async with worker_factory():
        handle = await _start(setup, temporal_env)
        for _ in range(600):
            if await state_of() == "review":
                break
            await asyncio.sleep(0.1)
        await asyncio.sleep(1)  # the request is written after the state: let the wait begin
        await temporal_env.sleep(timedelta(hours=3))  # past `timeout_hours`, nobody answered
        for _ in range(600):
            state = await state_of()
            if state != "review" or len(asked) > 1:
                break
            await asyncio.sleep(0.1)
        await handle.terminate("test over")
        history = await handle.fetch_history()
    await Replayer(workflows=all_workflows()).replay_workflow(history)
    if recording_history():
        HISTORY.write_text(json.dumps(json.loads(history.to_json()), indent=1) + "\n", encoding="utf-8")

    assert state == "needs_human", "the silence escalates to the workflow's `on_timeout`"
    assert asked == ["t-brief"], "the agent is not run again for a step nobody answered"


async def test_the_archived_history_replays() -> None:
    from temporalio.client import WorkflowHistory
    from temporalio.worker import Replayer
    from tranibor_orchestrator.extension_parts import all_workflows

    archived = json.loads(HISTORY.read_text(encoding="utf-8"))
    await Replayer(workflows=all_workflows()).replay_workflow(WorkflowHistory.from_json("wi", archived))
