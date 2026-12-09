"""A failed step with nowhere to go holds its work item where it started, paused (tranibor#2808).

A workflow without a question state, whose step has no retry policy (an assistant's task: one agent step,
gate `outputs_present`), escalated a failure back to the state the step started from, where the loop
selected the same step again at once: in production one click ran a task's failing step 50 times in an
hour, nothing changed between attempts, and its person was never told. Behind the
`failed-step-holds-where-it-started` marker the work item holds there, paused, after ONE run, and a work
item that names a task leaves its person a `step_failed` note, which their inbox lists. A workflow with a
question state still escalates there, and never asks the marker.
"""

from __future__ import annotations

import base64
import json
from typing import Any

import pytest
from tranibor_contracts import StageInput, StageResult, StageStatus
from tranibor_testkit.workflows import use_workflow

from .conftest import Fixture
from .test_interpreter import _runs, _wait_state, _wait_until, start

pytestmark = pytest.mark.asyncio

#: The marker, by its id: a patch id is never renamed, and a history holds it by this name.
MARKER = "failed-step-holds-where-it-started"
FAILED = StageResult(status=StageStatus.FAILED, reason="invalid_result", summary="no result written")


def _nowhere_to_go(source: str) -> str:
    """No question state, and `t-refine` has no retry policy: its failures escalate nowhere."""
    question = "    on_question: needs_human\n"
    retry = "    on_fail: { to: inbox, max_attempts: 2, escalate_to: needs_human }\n"
    assert source.count(question) == 1 and source.count(retry) == 1
    return source.replace(question, "").replace(retry, "")


def _asked(events: list[dict[str, Any]]) -> set[str]:
    """The patch ids a history's markers hold."""
    return {
        json.loads(base64.b64decode(payload["data"]))["id"]
        for event in events
        if event["eventType"] == "EVENT_TYPE_MARKER_RECORDED"
        for payload in event["markerRecordedEventAttributes"]["details"]
        .get("patch-data", {})
        .get("payloads", [])
    }


def every_run_fails(setup: Fixture) -> list[str]:
    started: list[str] = []

    async def run(stage_input: StageInput) -> StageResult:
        started.append(stage_input.run_id)
        return FAILED

    setup.adapters.executor.handler = run
    return started


async def _name_a_task(setup: Fixture) -> None:
    """The work item as an assistant's task run leaves it (`assistant_tasks.start_run`)."""
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        item = await session.get(WorkItem, setup.work_item_id)
        assert item is not None
        item.documents = {**(item.documents or {}), "task": {"task": "weekly_report", "installation": "i-1"}}


async def _notes(setup: Fixture) -> list[Any]:
    from sqlalchemy import select
    from tranibor_api.db.models import ArtifactRecord
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        return list(
            (
                await session.execute(
                    select(ArtifactRecord).where(
                        ArtifactRecord.work_item_id == setup.work_item_id,
                        ArtifactRecord.name == "step_failed",
                    )
                )
            ).scalars()
        )


async def _held_once(
    setup: Fixture, temporal_env: Any, worker_factory: Any
) -> tuple[dict[str, Any], set[str]]:
    from tranibor_testkit.workflows import CORE_SIMPLE

    await use_workflow(setup, _nowhere_to_go(CORE_SIMPLE))
    started = every_run_fails(setup)
    async with worker_factory():
        handle = await start(temporal_env, setup)
        await _wait_until(handle, "the work item holds, paused", lambda s: s["paused"])
        status = await handle.query("status")
        assert await _runs(setup) == 1 and len(started) == 1, "a failure with nowhere to go is never replayed"
        await handle.signal("control", {"action": "stop"})
        await handle.result()
        history = await handle.fetch_history()
    return status, _asked(json.loads(history.to_json())["events"])


async def test_a_failed_step_with_nowhere_to_go_runs_once_and_holds_paused(
    setup: Fixture, temporal_env: Any, worker_factory: Any
) -> None:
    status, asked = await _held_once(setup, temporal_env, worker_factory)

    assert status["state"] == "inbox" and status["attempts"] == {"t-refine": 1}, status
    assert MARKER in asked, sorted(asked)
    assert await _notes(setup) == [], "a work item that names no task says it in its state's reason only"


async def test_a_held_task_leaves_its_person_a_note_in_the_inbox(
    setup: Fixture, temporal_env: Any, worker_factory: Any
) -> None:
    await _name_a_task(setup)

    await _held_once(setup, temporal_env, worker_factory)

    [note] = await _notes(setup)
    assert note.type == "markdown" and note.storage_key is None, note
    assert "`weekly_report`" in note.content and "`t-refine`" in note.content, note.content
    assert "no result written" in note.content and "not tried again" in note.content, note.content


async def test_a_workflow_with_a_question_state_escalates_there_and_never_asks_the_marker(
    setup: Fixture, temporal_env: Any, worker_factory: Any
) -> None:
    """The condition first, `patched` next: asked at every escalation, the marker would be remembered `False`
    by a workflow started before the deploy."""
    await use_workflow(setup)
    started = every_run_fails(setup)
    async with worker_factory():
        handle = await start(temporal_env, setup)
        await _wait_state(handle, "needs_human")
        assert len(started) == 2, "the retry policy plays as before"
        assert not (await handle.query("status"))["paused"]
        await handle.signal("control", {"action": "stop"})
        await handle.result()
        history = await handle.fetch_history()

    assert MARKER not in _asked(json.loads(history.to_json())["events"])
