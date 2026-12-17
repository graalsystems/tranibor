"""Changing a workflow under an open work item keeps it moving (S96-06, ADR 0308 §6).

Not paused, a re-route closes the request as superseded and asks the task of the arrival state without a
gesture, on the shape of the production workflows of 2026-12-17 too (same state, same task id, another
workflow). A work item re-routed while it was paused had its request closed at once, and the migration waited
for the resume in the main loop: it stood without a request and on its old workflow, and nothing said why. A
migration sent during a pause now waits for the resume with the request still open; at the resume the request
is closed as superseded and the task of the arrival state is asked at once. A stopped work item ends in its
workflow's end state for a stop, not in the step it waited in."""

from __future__ import annotations

import asyncio
import json
from typing import Any

import pytest

from .conftest import Fixture, recording_history
from .kits.migration import HISTORIES
from .kits.migration import define as _define
from .kits.migration import start as _start
from .kits.migration import wait_for as _wait_for

pytestmark = pytest.mark.asyncio


def _task_workflow(name: str, *, abandon: bool = False) -> dict[str, Any]:
    """A work item a person does: a waiting state whose only way out is a human task (the `learning-tache`
    shape of ADR 0308's context)."""
    states: dict[str, Any] = {
        "inbox": {"display": "To do", "kind": "wait"},
        "done": {"display": "Done", "terminal": True},
    }
    document: dict[str, Any] = {
        "apiVersion": "tranibor/v1",
        "kind": "Workflow",
        "metadata": {"name": name, "version": 1},
        "initial": "inbox",
        "actors": {"holder": {"type": "human", "group": "team"}},
        "states": states,
        "transitions": [
            {
                "id": "t-do",
                "from": "inbox",
                "to": "done",
                "by": "holder",
                "task": {
                    "title": "Do it",
                    "form": {"type": "object", "properties": {"proof": {"type": "string"}}},
                },
            }
        ],
    }
    if abandon:
        states["dropped"] = {"display": "Dropped", "terminal": True, "outcome": "cancelled"}
        states["abandoned"] = {"display": "Abandoned", "terminal": True}
        document["defaults"] = {"needs_human": {"on_abandon": "abandoned"}}
    return document


def _production_task_workflow(name: str, version: int) -> dict[str, Any]:
    """The shape of the two workflows of 2026-12-17 (`learning-task` v1, re-routed to `learning-tache` v1):
    the same states and the same task id on both sides, a responsible person named by a template, a way to
    `blocked` and back."""
    proof = {"type": "string", "title": "Proof", "maxLength": 4000}
    return {
        "apiVersion": "tranibor/v1",
        "kind": "Workflow",
        "metadata": {
            "name": name,
            "version": version,
            "inputs": {"type": "object", "properties": {"proof": proof}},
        },
        "initial": "inbox",
        "actors": {
            "holder": {
                "type": "human",
                "user": "{{ work_item.responsible }}",
                "group": "{project}-maintainers",
                "sla_hours": 72,
            }
        },
        "states": {
            "inbox": {"display": "To do", "kind": "wait"},
            "done": {"display": "Done", "terminal": True},
            "blocked": {"display": "Blocked", "kind": "wait"},
            "abandoned": {"display": "Abandoned", "terminal": True, "outcome": "cancelled"},
        },
        "transitions": [
            {
                "id": "t-do",
                "from": "inbox",
                "to": "done",
                "by": "holder",
                "task": {
                    "title": f"Do the task ({name})",
                    "attest": "Done",
                    "form": {"type": "object", "properties": {"proof": proof}},
                },
                "on_reject": "blocked",
            },
            {"id": "t-resume", "from": "blocked", "to": "inbox", "by": "holder", "on_reject": "abandoned"},
        ],
    }


async def _born_in(setup: Fixture, document: dict[str, Any]) -> str:
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope

    definition, _ = await _define(setup, document)
    async with session_scope() as session:
        item = await session.get(WorkItem, setup.work_item_id)
        assert item is not None
        item.workflow_def_id, item.state = definition, "inbox"
    return definition


async def _requests(setup: Fixture) -> list[Any]:
    from sqlalchemy import select
    from tranibor_api.db.models import HumanRequest
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        rows = await session.execute(
            select(HumanRequest)
            .where(HumanRequest.work_item_id == setup.work_item_id)
            .order_by(HumanRequest.requested_at)
        )
        return list(rows.scalars())


def _migrate(definition_id: str, signal: dict[str, Any]) -> dict[str, Any]:
    """What the API sends for a `reroute` (ADR 0123): a `migrate` to the target's initial state."""
    return {
        "action": "migrate",
        "workflow_def_id": definition_id,
        "workflow": signal,
        "state_mapping": {"inbox": "inbox"},
        "by": "lead@northwind.dev",
    }


@pytest.mark.parametrize(
    ("departure", "arrival"),
    [
        (_task_workflow("first"), _task_workflow("second")),
        (_production_task_workflow("learning-task", 1), _production_task_workflow("learning-tache", 1)),
    ],
    ids=["a task workflow", "the production shape of 2026-12-17"],
)
async def test_after_a_migration_the_task_of_the_arrival_state_is_asked_at_once(
    setup: Fixture,
    temporal_env: Any,
    worker_factory: Any,
    departure: dict[str, Any],
    arrival: dict[str, Any],
) -> None:
    """Not paused: the request is closed as superseded, and the new workflow's task is asked without a
    gesture, also when the arrival state has the departure's name and its task the departure task's id."""
    await _born_in(setup, departure)
    second, signal = await _define(setup, arrival)
    async with worker_factory():
        handle = await _start(temporal_env, setup)
        asked = await _wait_for(handle, lambda s: s["pending_request"] is not None, "the task is asked")
        await handle.signal("control", _migrate(second, signal))
        again = await _wait_for(
            handle,
            lambda s: s["pending_request"] not in (None, asked["pending_request"]),
            "the task of the arrival state is asked",
        )
        await handle.signal("control", {"action": "stop"})
        await asyncio.wait_for(handle.result(), timeout=60)

    first_request, second_request = await _requests(setup)
    assert first_request.id == asked["pending_request"]
    assert first_request.decision["superseded"] == "the work item changed workflow"
    assert second_request.id == again["pending_request"]
    assert (second_request.kind, second_request.transition_id) == ("task", "t-do")
    assert second_request.payload["summary"] == arrival["transitions"][0]["task"]["title"], "the arrival's"


async def test_a_migration_during_a_pause_waits_for_the_resume_with_the_request_open(
    setup: Fixture, temporal_env: Any, worker_factory: Any
) -> None:
    """Paused, the request was closed at once and nothing asked the person anything until the resume. Now
    the request stays open while the pause lasts; the resume plays the migration, and the task of the arrival
    state is asked at once."""
    from temporalio.worker import Replayer
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_orchestrator.extension_parts import all_workflows

    await _born_in(setup, _task_workflow("first"))
    second, signal = await _define(setup, _task_workflow("second"))
    async with worker_factory():
        handle = await _start(temporal_env, setup)
        asked = await _wait_for(handle, lambda s: s["pending_request"] is not None, "the task is asked")
        await handle.signal("control", {"action": "pause", "by": "lead@northwind.dev"})
        await _wait_for(handle, lambda s: s["paused"], "the work item is paused")
        await handle.signal("control", _migrate(second, signal))
        # A signal is handled with the next workflow task: once a query answers after it, the interpreter has
        # seen the migration. A few more give the request's close every chance to show.
        for _ in range(20):
            status = await handle.query("status")
            await asyncio.sleep(0.05)
        (request,) = await _requests(setup)
        assert request.decided_at is None, "paused, the request stays open until the migration applies"
        assert status["pending_request"] == asked["pending_request"]

        await handle.signal("control", {"action": "resume", "by": "lead@northwind.dev"})
        again = await _wait_for(
            handle,
            lambda s: s["pending_request"] not in (None, asked["pending_request"]),
            "the resume plays the migration and asks the task of the arrival state",
        )
        await handle.signal("control", {"action": "stop"})
        await asyncio.wait_for(handle.result(), timeout=60)
        history = await handle.fetch_history()

    first_request, second_request = await _requests(setup)
    assert first_request.decision["superseded"] == "the work item changed workflow"
    assert second_request.id == again["pending_request"]
    assert (second_request.kind, second_request.transition_id) == ("task", "t-do")
    assert second_request.decision["superseded"] == "the work item ended in `inbox`", "the stop closed it"
    async with session_scope() as session:
        item = await session.get(WorkItem, setup.work_item_id)
        assert item is not None and item.workflow_def_id == second

    await Replayer(workflows=all_workflows()).replay_workflow(history)
    if recording_history():
        target = HISTORIES / "wi-migration-during-a-pause-S96-06.json"
        target.write_text(json.dumps(json.loads(history.to_json()), indent=1) + "\n", encoding="utf-8")


async def test_the_migration_clears_what_the_work_item_says_of_it(setup: Fixture) -> None:
    """`pending_migration` is written by the API on a paused work item; recording the migration, applied or
    refused, clears it, and a replay of the activity changes nothing more (ADR 0008)."""
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_orchestrator.activities.interpretation import record_migration

    second, _ = await _define(setup, _task_workflow("second"))
    for key, extra in (
        ("wi-x/run-1/1", {"to_state": "inbox", "workflow_def_id": second}),
        ("wi-x/run-1/2", {}),
    ):
        async with session_scope() as session:
            item = await session.get(WorkItem, setup.work_item_id)
            assert item is not None
            item.pending_migration = {
                "workflow": "second",
                "action": "reroute",
                "at": "2026-12-17T10:00:00+00:00",
            }
        refusal = {} if extra else {"refusal": "state `parked` is not in `second`"}
        recorded = {
            "project_id": setup.project_id,
            "work_item_id": setup.work_item_id,
            "key": key,
            "from_state": "inbox",
            **extra,
            **refusal,
        }
        assert (await record_migration(recorded))["recorded"] is True
        async with session_scope() as session:
            item = await session.get(WorkItem, setup.work_item_id)
            assert item is not None and item.pending_migration is None


async def _stopped_events(setup: Fixture) -> list[Any]:
    from sqlalchemy import select
    from tranibor_api.db.models import Event
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        rows = await session.execute(
            select(Event).where(Event.work_item_id == setup.work_item_id, Event.type.like("%state_changed"))
        )
        return [e for e in rows.scalars() if e.payload.get("reason") == "stopped"]


@pytest.mark.parametrize(
    ("abandon", "ended"),
    [(True, "abandoned"), (False, "inbox")],
    ids=["the workflow's abandon state", "a workflow without an end for a stop keeps the state"],
)
async def test_a_stopped_work_item_ends_in_the_state_of_a_stop(
    setup: Fixture, abandon: bool, ended: str
) -> None:
    """`close_out` after a stop: the work item takes its workflow's end state for a stop, on its timeline, and
    is not read as delivered. Replayed (ADR 0008), it stays there, with one state change."""
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_orchestrator.activities.tracker import close_out

    await _born_in(setup, _task_workflow("first", abandon=abandon))
    payload = {"project_id": setup.project_id, "work_item_id": setup.work_item_id}
    async with session_scope() as session:
        item = await session.get(WorkItem, setup.work_item_id)
        assert item is not None
        item.pending_migration = {
            "workflow": "second",
            "action": "migrate",
            "at": "2026-12-17T10:00:00+00:00",
        }
    first = await close_out(payload)
    again = await close_out(payload)

    assert (first["state"], first["tracker_closed"]) == (ended, False)
    assert again["state"] == ended
    async with session_scope() as session:
        item = await session.get(WorkItem, setup.work_item_id)
        assert item is not None
        assert (item.state, item.closed_at is not None, item.pending_migration) == (ended, True, None)
    assert len(await _stopped_events(setup)) == (1 if abandon else 0)


async def test_without_an_abandon_state_a_stop_takes_the_first_cancelled_end() -> None:
    from tranibor_contracts import Workflow
    from tranibor_core import WorkflowEngine

    document = _task_workflow("first", abandon=True)
    assert WorkflowEngine(Workflow.model_validate(document)).stopped_state() == "abandoned"
    del document["defaults"]
    assert WorkflowEngine(Workflow.model_validate(document)).stopped_state() == "dropped"
    assert WorkflowEngine(Workflow.model_validate(_task_workflow("plain"))).stopped_state() is None
