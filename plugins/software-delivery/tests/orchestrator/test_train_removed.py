# SPDX-License-Identifier: Apache-2.0
"""A work item whose stored workflow version names a release train, once the train is gone (ADR 0302,
S58-30c): it ends with a person, whether it reaches the step after the upgrade or was waiting there.

No worker registers the boarding's activity any more: a work item that boarded would fail five times, then
end its interpreter; one that waited would wait out its transition's 72 hours for an event nothing sends.
"""

from __future__ import annotations

import asyncio
import json
import pathlib
from collections.abc import Iterator
from datetime import timedelta
from typing import Any

import pytest
from tranibor_testkit.delivery.boarded_before_removal import Upgrade
from tranibor_testkit.delivery.train_and_work_item import (
    run_work_item_to_the_merge,
    run_work_item_to_train,
    wait_until_state,
)
from tranibor_testkit.interpreter import idle_on_a_timer_after
from tranibor_testkit.orchestrator import Fixture, recording_history

pytestmark = [pytest.mark.asyncio, pytest.mark.usefixtures("train_templates", "train_policy")]

HISTORIES = pathlib.Path(__file__).resolve().parents[4] / "tests" / "replay" / "histories"

#: A workflow of before, with no question state: nowhere to send the work item.
NOWHERE: dict[str, Any] = {
    "apiVersion": "tranibor/v1",
    "kind": "Workflow",
    "metadata": {"name": "ship", "version": 1},
    "initial": "merged",
    "actors": {"platform": {"type": "system"}},
    "states": {
        "merged": {"display": "Merged"},
        "live": {"display": "Live", "production": True, "terminal": True},
    },
    "transitions": [
        {"id": "t-live", "from": "merged", "to": "live", "via": "release_train", "train": {"env": "prod"}}
    ],
}
#: What replaces them: the same states, and no train.
WITHOUT_A_TRAIN: dict[str, Any] = {
    "apiVersion": "tranibor/v1",
    "kind": "Workflow",
    "metadata": {"name": "ship-by-hand", "version": 1},
    "initial": "merged",
    "actors": {"platform": {"type": "system"}},
    "states": {"merged": {"display": "Merged"}, "live": {"display": "Live", "terminal": True}},
    "transitions": [{"id": "t-live", "from": "merged", "to": "live", "by": "platform"}],
}


async def _stored(setup: Fixture, document: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    """A version stored before the removal: in the database, published by nobody."""
    from tranibor_api.db.models import WorkflowDef
    from tranibor_api.db.session import session_scope
    from tranibor_contracts import Workflow

    model = Workflow.model_validate(document)
    body = model.model_dump(mode="json", by_alias=True, exclude_none=True)
    async with session_scope() as session:
        row = WorkflowDef(
            project_id=setup.project_id,
            name=model.metadata.name,
            version=1,
            source="platform",
            yaml="",
            json_doc=body,
            checksum=f"sha256:{model.metadata.name}",
            is_active=True,
        )
        session.add(row)
        await session.flush()
        return row.id, body


async def _start_at_merged(setup: Fixture, temporal_env: Any, document: dict[str, Any]) -> Any:
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.temporal import interpreter_id

    definition, _ = await _stored(setup, document)
    async with session_scope() as session:
        item = await session.get(WorkItem, setup.work_item_id)
        assert item is not None
        item.workflow_def_id, item.state = definition, "merged"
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


async def _activities(handle: Any) -> list[str]:
    history = json.loads((await handle.fetch_history()).to_json())
    return [
        event["activityTaskScheduledEventAttributes"]["activityType"]["name"]
        for event in history["events"]
        if "activityTaskScheduledEventAttributes" in event
    ]


async def _settles(handle: Any) -> None:
    """Nothing more is scheduled for two seconds. The pause is read before the last activities of the
    step are in the history, so the count is taken until it holds; a loop never lets it hold."""
    seen = await _activities(handle)
    for _ in range(15):
        await asyncio.sleep(2)
        now = await _activities(handle)
        if now == seen:
            return
        seen = now
    raise AssertionError(f"it turns in circles: {len(seen)} activities, the last ones {seen[-4:]}")


async def _fired(handle: Any) -> int:
    """How many timers fired so far."""
    from temporalio.api.enums.v1 import EventType

    events = (await handle.fetch_history()).events
    return sum(e.event_type == EventType.EVENT_TYPE_TIMER_FIRED for e in events)


async def _jumps(temporal_env: Any, handle: Any, by: timedelta) -> None:
    """Jumps the clock once the work item rests on its wait, and returns once it rests again on a timer set
    after the jump: a signal sent while the jump's timers are being played made the test server reject the
    workflow task (S27-15)."""
    await idle_on_a_timer_after(handle, "signal_train")
    before = await _fired(handle)
    await temporal_env.sleep(by)
    for _ in range(600):
        if await _fired(handle) > before:
            break
        await asyncio.sleep(0.1)
    else:
        raise AssertionError("no timer fired during the jump")
    await idle_on_a_timer_after(handle, "signal_train")


async def _questions(setup: Fixture) -> list[str]:
    """What waits for a person on the work item, as a question."""
    from sqlalchemy import select
    from tranibor_api.db.models import HumanRequest
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        rows = await session.execute(
            select(HumanRequest).where(
                HumanRequest.work_item_id == setup.work_item_id, HumanRequest.decided_at.is_(None)
            )
        )
        payloads = [row.payload or {} for row in rows.scalars()]
        return [str(payload["question"]) for payload in payloads if "question" in payload]


async def _replays(handle: Any, name: str) -> None:
    """The history replays against the code as it is, with every marker's real answer; it is archived for
    `tests/replay` when `TRANIBOR_RECORD_HISTORY` is set."""
    from temporalio import workflow
    from temporalio.worker import Replayer
    from tranibor_orchestrator.extension_parts import all_workflows
    from tranibor_orchestrator.workflows.interpreter_parts import trains

    played, trains.workflow = trains.workflow, workflow  # type: ignore[misc]
    try:
        history = await handle.fetch_history()
        await Replayer(workflows=all_workflows()).replay_workflow(history)
    finally:
        trains.workflow = played  # type: ignore[misc]
    if recording_history():
        text = json.dumps(json.loads(history.to_json()), indent=1) + "\n"
        (HISTORIES / f"{name}.json").write_text(text, encoding="utf-8")


async def _stop(handle: Any) -> None:
    await handle.signal("control", {"action": "stop", "by": "marie"})
    await asyncio.wait_for(handle.result(), timeout=60)


# ───────────────────────── a work item that reaches the step ─────────────────────────


async def test_a_work_item_that_reaches_a_train_step_goes_to_a_person(
    setup: Fixture, temporal_env: Any, worker_factory: Any
) -> None:
    with temporal_env.auto_time_skipping_disabled():
        async with worker_factory():
            ticket = await run_work_item_to_the_merge(setup, temporal_env)
            await wait_until_state(ticket, "status", lambda s: s["state"] == "needs_human")
            (question,) = await _questions(setup)
            assert "The release train was removed" in question and "merged -> deployed_prod" in question
            assert "signal_train" not in await _activities(ticket), "nothing is boarded"
            await _stop(ticket)
            await _replays(ticket, "wi-train-removed-S58-30c")


async def test_without_a_question_state_the_work_item_holds_paused_then_migrates(
    setup: Fixture, temporal_env: Any, worker_factory: Any
) -> None:
    """Selecting the step again would only come back here: it holds, and does not loop."""
    with temporal_env.auto_time_skipping_disabled():
        async with worker_factory():
            ticket = await _start_at_merged(setup, temporal_env, NOWHERE)
            await wait_until_state(ticket, "status", lambda s: s["paused"] is True)
            await _settles(ticket)
            assert (await ticket.query("status"))["state"] == "merged"

            target, body = await _stored(setup, WITHOUT_A_TRAIN)
            await ticket.signal(
                "control", {"action": "migrate", "workflow_def_id": target, "workflow": body, "by": "marie"}
            )
            await ticket.signal("control", {"action": "resume", "by": "marie"})
            result = await asyncio.wait_for(ticket.result(), timeout=60)
    assert result["state"] == "live"


# ───────────────────────── a work item that was boarding, or waiting ─────────────────────────


@pytest.fixture
def boarding_at_the_upgrade(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """The boarding was scheduled by the worker of before, and the new ones have no such activity."""
    from tranibor_orchestrator.workflows.interpreter import RELEASE_TRAIN_REMOVED
    from tranibor_orchestrator.workflows.interpreter_parts import trains

    real = trains.workflow

    class _Scheduled:
        def __getattr__(self, name: str) -> Any:
            return getattr(real, name)

        def patched(self, marker: str) -> bool:
            return not marker.startswith(f"{RELEASE_TRAIN_REMOVED}-visit") and bool(real.patched(marker))

    monkeypatch.setattr(trains, "workflow", _Scheduled())
    yield


@pytest.mark.usefixtures("boarding_at_the_upgrade")
async def test_a_boarding_no_worker_can_play_goes_to_a_person(
    setup: Fixture, temporal_env: Any, worker_factory: Any
) -> None:
    with temporal_env.auto_time_skipping_disabled():
        async with worker_factory():
            ticket = await run_work_item_to_the_merge(setup, temporal_env)
            await wait_until_state(ticket, "status", lambda s: s["state"] == "needs_human", timeout=120)
            assert "signal_train" in await _activities(ticket)
            (question,) = await _questions(setup)
            assert "The release train was removed" in question
            await _stop(ticket)
            await _replays(ticket, "wi-train-boarding-unknown-S58-30c")


async def test_a_work_item_that_waited_for_its_train_goes_to_a_person(
    setup: Fixture, temporal_env: Any, worker_factory: Any, boarded_before_removal: Upgrade
) -> None:
    """It leaves its train the time of a last departure, not the transition's 72 hours."""
    with temporal_env.auto_time_skipping_disabled():
        async with worker_factory():
            ticket, _ = await run_work_item_to_train(setup, temporal_env)
            boarded_before_removal.now()
            await _jumps(temporal_env, ticket, timedelta(minutes=90))
            assert (await ticket.query("status"))["state"] == "merged", "a departure may still end"
            await _jumps(temporal_env, ticket, timedelta(minutes=50))
            await wait_until_state(ticket, "status", lambda s: s["state"] == "needs_human")
            (question,) = await _questions(setup)
            assert "did not announce the end of this work item's deployment" in question
            await _stop(ticket)
            await _replays(ticket, "wi-train-waited-S58-30c")


async def test_the_last_departure_still_delivers_its_work_items(
    setup: Fixture, temporal_env: Any, worker_factory: Any, boarded_before_removal: Upgrade
) -> None:
    with temporal_env.auto_time_skipping_disabled():
        async with worker_factory():
            ticket, _ = await run_work_item_to_train(setup, temporal_env)
            boarded_before_removal.now()
            await _jumps(temporal_env, ticket, timedelta(minutes=30))
            await ticket.signal(
                "inbound",
                {
                    "type": "cd.rollout.completed",
                    "source": "release-train",
                    "delivery_id": "last",
                    "payload": {"env": "prod", "release_id": "r-last"},
                },
            )
            result = await asyncio.wait_for(ticket.result(), timeout=60)
            await _replays(ticket, "wi-train-last-departure-S58-30c")
    assert result["state"] == "deployed_prod"


async def test_a_work_item_that_waits_for_its_train_can_be_migrated_away_from_it(
    setup: Fixture, temporal_env: Any, worker_factory: Any, boarded_before_removal: Upgrade
) -> None:
    """Before the removal, a migration requested during the wait was read when the wait ended."""
    with temporal_env.auto_time_skipping_disabled():
        async with worker_factory():
            ticket, _ = await run_work_item_to_train(setup, temporal_env)
            boarded_before_removal.now()
            await _jumps(temporal_env, ticket, timedelta(minutes=11))
            target, body = await _stored(setup, WITHOUT_A_TRAIN)
            await ticket.signal(
                "control", {"action": "migrate", "workflow_def_id": target, "workflow": body, "by": "marie"}
            )
            result = await asyncio.wait_for(ticket.result(), timeout=60)
            await _replays(ticket, "wi-train-left-by-migration-S58-30c")
    assert result["state"] == "live"
