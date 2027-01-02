# SPDX-License-Identifier: Apache-2.0
"""An effect that waits for its evidence may end in doubt (S112-65, ADR 0394 §6).

A text message or a mail was sent and nothing confirms that it left. That is not a failure: a failure
compensates what was done and invites a second send. Either the evidence says so (`doubt`), or the
effect said beforehand what silence means (`await_evidence.silence: doubt`); the action is then closed
`in_doubt`, nothing is compensated and the effect is never attempted again.
"""

from __future__ import annotations

import asyncio
import json
import pathlib
from collections.abc import Iterator
from datetime import timedelta
from typing import Any

import pytest
from temporalio.exceptions import ApplicationError

from .conftest import Fixture, recording_history

HISTORIES = pathlib.Path(__file__).resolve().parents[3] / "tests" / "replay" / "histories"
ANSWERED = {"message_id": "m-1"}


@pytest.fixture
def done() -> Iterator[list[str]]:
    from tranibor_api import effects

    seen: list[str] = []

    async def create(_ctx: Any, _params: dict[str, Any]) -> dict[str, Any]:
        seen.append("create")
        return {"id": "account-1"}

    async def undo(_ctx: Any, _params: dict[str, Any]) -> dict[str, Any]:
        seen.append("undo")
        return {}

    async def send(_ctx: Any, params: dict[str, Any]) -> dict[str, Any]:
        seen.append("send")
        awaited = {"until": params["until"]}
        if params.get("silence"):
            awaited["silence"] = params["silence"]
        return {**ANSWERED, "await_evidence": awaited}

    async def after(_ctx: Any, params: dict[str, Any]) -> dict[str, Any]:
        seen.append(f"after {params.get('of')}")
        return {}

    for name, function in (
        ("test.create", create),
        ("test.undo", undo),
        ("test.send", send),
        ("test.after", after),
    ):
        effects.declare_effect(name, function)
    yield seen
    effects.reset()


async def _action(setup: Fixture, until: str, silence: str | None = None) -> str:
    from tranibor_api.db.models import Action, Project
    from tranibor_api.db.session import session_scope

    undo = {"effect": "test.undo", "with": {}}
    async with session_scope() as session:
        project = await session.get(Project, setup.project_id)
        assert project is not None
        action = Action(
            org_id=project.org_id,
            project_id=project.id,
            origin="tool",
            kind="phone.message",
            title="A message to a customer",
            params={},
            effects=[
                {"effect": "test.create", "with": {}, "compensate": undo},
                {
                    "effect": "test.send",
                    "with": {"until": until, "silence": silence or ""},
                    "compensate": undo,
                },
                {"effect": "test.after", "with": {"of": "{{ effects[1].message_id }}"}},
            ],
            proposed_by={"kind": "system", "id": "system"},
            approval={},
            decisions=[],
            status="approved",
        )
        session.add(action)
        await session.flush()
        return str(action.id)


async def _rows(action_id: str) -> tuple[Any, list[Any]]:
    from sqlalchemy import select
    from tranibor_api.db.models import Action, ActionEffect
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        action = await session.get(Action, action_id)
        rows = await session.execute(
            select(ActionEffect).where(ActionEffect.action_id == action_id).order_by(ActionEffect.position)
        )
        return action, list(rows.scalars())


async def _closing_events(action_id: str) -> list[tuple[str, str]]:
    from sqlalchemy import select
    from tranibor_api.db.models import Event
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        rows = await session.execute(select(Event).where(Event.subject == action_id).order_by(Event.ts))
        return [
            (event.type, event.payload["status"])
            for event in rows.scalars()
            if event.type.endswith((".failed", ".succeeded"))
        ]


async def _start(temporal_env: Any, action_id: str) -> Any:
    return await temporal_env.client.start_workflow(
        "ActionWorkflow", {"action_id": action_id}, id=f"action-{action_id}", task_queue="test"
    )


async def _awaiting(action_id: str) -> None:
    for _ in range(400):
        action, _ = await _rows(action_id)
        if action.status == "awaiting_evidence":
            return
        await asyncio.sleep(0.05)
    raise AssertionError("the action never awaits its evidence")


async def _deadline(temporal_env: Any, minutes: int = 60) -> str:
    return str((await temporal_env.get_current_time() + timedelta(minutes=minutes)).isoformat())


async def _replay(history: Any, name: str) -> None:
    from temporalio.worker import Replayer
    from tranibor_orchestrator.extension_parts import all_workflows

    await Replayer(workflows=all_workflows()).replay_workflow(history)
    if recording_history():
        target = HISTORIES / f"{name}.json"
        target.write_text(json.dumps(json.loads(history.to_json()), indent=1) + "\n", encoding="utf-8")


async def test_a_doubt_compensates_nothing(
    setup: Fixture, temporal_env: Any, worker_factory: Any, done: list[str]
) -> None:
    action_id = await _action(setup, await _deadline(temporal_env))
    async with worker_factory():
        handle = await _start(temporal_env, action_id)
        await _awaiting(action_id)
        await handle.signal(
            "evidence", {"position": 1, "ok": False, "doubt": True, "detail": "the phone never reported"}
        )
        result = await handle.result()
        history = await handle.fetch_history()
    assert result == {"status": "in_doubt", "error": result["error"], "effects": [0]}, result
    assert "the phone never reported" in result["error"]
    assert done == ["create", "send"], "nothing is undone, and what came after never ran"
    action, effects = await _rows(action_id)
    assert action.status == "in_doubt" and action.finished_at is not None
    assert [(row.status, row.attempts) for row in effects] == [("done", 1), ("in_doubt", 1)]
    sent = [{"awaited": True, "detail": "the phone never reported"}]
    assert effects[1].result["in_doubt"] == sent
    assert effects[1].result["answered"]["message_id"] == "m-1"
    assert action.result["in_doubt"] == {"position": 1, "sent": sent}
    assert "waiting" not in action.result and action.result["compensations"] == []
    assert await _closing_events(action_id) == [("tranibor.action.failed", "in_doubt")]

    from tranibor_orchestrator.activities.actions import execute_effect

    with pytest.raises(ApplicationError) as again:
        await execute_effect({"action_id": action_id, "position": 1})
    assert (again.value.type, again.value.non_retryable) == ("EffectInDoubt", True)
    assert done == ["create", "send"], "never attempted again"
    await _replay(history, "action-evidence-doubt-S112-65")


@pytest.mark.parametrize("silence", [None, "failed"])
async def test_silence_is_a_failure_unless_said(
    setup: Fixture, temporal_env: Any, worker_factory: Any, done: list[str], silence: str | None
) -> None:
    action_id = await _action(setup, await _deadline(temporal_env, 15), silence)
    async with worker_factory():
        handle = await _start(temporal_env, action_id)
        result = await handle.result()
    assert result["status"] == "failed" and "timed out" in result["error"], result
    assert done == ["create", "send", "undo", "undo"]


async def test_silence_declared_a_doubt(
    setup: Fixture, temporal_env: Any, worker_factory: Any, done: list[str]
) -> None:
    action_id = await _action(setup, await _deadline(temporal_env, 15), "doubt")
    async with worker_factory():
        handle = await _start(temporal_env, action_id)
        result = await handle.result()  # time skips to the deadline
        history = await handle.fetch_history()
    assert result["status"] == "in_doubt" and "no evidence before" in result["error"], result
    assert done == ["create", "send"]
    action, effects = await _rows(action_id)
    assert action.status == "in_doubt"
    assert [row.status for row in effects] == ["done", "in_doubt"]
    await _replay(history, "action-evidence-silence-doubt-S112-65")


async def test_a_contrary_proof_stays_a_failure_when_silence_is_a_doubt(
    setup: Fixture, temporal_env: Any, worker_factory: Any, done: list[str]
) -> None:
    """A message no phone ever claimed did not leave: a `no` is a `no`."""
    action_id = await _action(setup, await _deadline(temporal_env), "doubt")
    async with worker_factory():
        handle = await _start(temporal_env, action_id)
        await _awaiting(action_id)
        await handle.signal("evidence", {"position": 1, "ok": False, "detail": "never claimed"})
        result = await handle.result()
    assert result["status"] == "failed" and "never claimed" in result["error"], result
    assert done == ["create", "send", "undo", "undo"]


async def test_a_wait_that_cannot_be_recorded_is_a_doubt_when_silence_is(
    setup: Fixture,
    temporal_env: Any,
    worker_factory: Any,
    done: list[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The effect was sent; the platform cannot even record that it waits. Still not a failure."""
    from tranibor_orchestrator.activities import actions as activities

    def broken(payload: Any, key: str) -> Any:
        raise ApplicationError("the database is away", non_retryable=True)

    monkeypatch.setattr(activities, "read_key", broken)
    action_id = await _action(setup, await _deadline(temporal_env), "doubt")
    async with worker_factory():
        handle = await _start(temporal_env, action_id)
        result = await handle.result()
    assert result["status"] == "in_doubt", result
    assert done == ["create", "send"]


@pytest.mark.parametrize("ok", [True, False], ids=["it left", "it did not"])
async def test_a_proof_that_arrives_while_the_doubt_is_written_is_not_lost(
    setup: Fixture,
    temporal_env: Any,
    worker_factory: Any,
    done: list[str],
    monkeypatch: pytest.MonkeyPatch,
    ok: bool,
) -> None:
    """The deadline passed and the doubt is not recorded yet: a signal then reaches the workflow and
    nobody else. It settles the doubt it came too late to prevent."""
    from tranibor_orchestrator.activities import actions as activities

    handles: list[Any] = []
    note = activities._awaited_doubt

    async def late(*args: Any, **kwargs: Any) -> Any:
        await handles[0].signal("evidence", {"position": 1, "ok": ok, "detail": "the phone reported late"})
        return await note(*args, **kwargs)

    monkeypatch.setattr(activities, "_awaited_doubt", late)
    action_id = await _action(setup, await _deadline(temporal_env, 15), "doubt")
    async with worker_factory():
        handles.append(await _start(temporal_env, action_id))
        result = await handles[0].result()
        history = await handles[0].fetch_history()
    assert result["status"] == "in_doubt", result
    action, effects = await _rows(action_id)
    assert action.status == "approved", "settled: the action runs the rest"
    assert effects[1].settlement["outcome"] == ("made" if ok else "not_made")
    assert effects[1].settlement["by"] == "the evidence signal"
    if ok:
        await _replay(history, "action-evidence-late-proof-S112-65")


async def test_a_workflow_from_before_the_marker_fails_on_silence_and_still_replays(
    setup: Fixture,
    temporal_env: Any,
    worker_factory: Any,
    done: list[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A history recorded before this change whose effect waited for its evidence in vain: even when
    the effect declares a doubt, it took the failure branch, and replays only behind the marker. The
    archived history was recorded by the code before the change."""
    from tranibor_orchestrator.workflows import action as workflow

    action_id = await _action(setup, await _deadline(temporal_env, 15), "doubt")
    with monkeypatch.context() as before:
        before.setattr(workflow, "doubt_of_evidence", lambda *_: None, raising=False)
        async with worker_factory():
            handle = await _start(temporal_env, action_id)
            result = await handle.result()
            history = await handle.fetch_history()
    assert result["status"] == "failed", result
    await _replay(history, "action-evidence-silence-before-the-patch-S112-65")
