"""A step that ends waiting for the actions it proposed resumes once they settle (S90-11, ADR 0251 §3).

An agent that proposed an action through a tool (a refund, a message sent for it) may end its step
`needs_human` and name, in `awaits_actions`, what it waits for. Behind the `awaits-proposed-actions` marker
its question then waits for those actions, not for a person: the settlement of each wakes the work item
(`action_settled`), and once every one has settled the platform answers the question with their outcomes, so
the step resumes and its run reads what became of them. A history recorded before the marker replays
unchanged: the question was a person's, and the settlement woke nothing.
"""

from __future__ import annotations

import base64
import json
import pathlib
from typing import Any

import pytest
from tranibor_contracts import StageInput, StageResult, StageStatus
from tranibor_testkit.workflows import use_workflow

from .conftest import Fixture, recording_history, refine_result
from .test_interpreter import _runs, _wait_state, _wait_until, start

pytestmark = pytest.mark.asyncio

HISTORIES = pathlib.Path(__file__).resolve().parents[3] / "tests" / "replay" / "histories"
#: The marker, by its id: a patch id is never renamed, and a history holds it by this name.
MARKER = "awaits-proposed-actions"
#: What the refused refund's approver said: a person's words, which the resumed step reads as data.
REASON = "the order was already refunded by hand"


async def _propose(setup: Fixture, run_id: str, title: str) -> str:
    """An action the run proposed through a tool, waiting for its approver, as the broker leaves it."""
    from tranibor_api.db.models import Action, Project
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        project = await session.get(Project, setup.project_id)
        assert project is not None
        action = Action(
            org_id=project.org_id,
            project_id=project.id,
            work_item_id=setup.work_item_id,
            run_id=run_id,
            origin="tool",
            kind="shop.refund",
            title=title,
            params={},
            effects=[],
            proposed_by={"kind": "agent", "id": "refiner", "run_id": run_id},
            approval={},
            decisions=[],
            status="pending_approval",
        )
        session.add(action)
        await session.flush()
        return str(action.id)


async def _settle(action_id: str, status: str, reason: str | None = None) -> None:
    """The action settled as its `ActionWorkflow` and its approver leave it."""
    from tranibor_api.db.models import Action
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        action = await session.get(Action, action_id)
        assert action is not None
        action.status = status
        if reason is not None:
            action.decisions = [{"by": "approver", "decision": "reject", "reason": reason}]


def waits_for_what_it_proposed(setup: Fixture, proposed: list[str]) -> list[StageInput]:
    """The first run proposes two refunds and ends waiting for them; the next one writes the spec. The
    stage inputs of the runs, in order."""
    started: list[StageInput] = []

    async def run(stage_input: StageInput) -> StageResult:
        started.append(stage_input)
        if len(started) > 1:
            return refine_result("spec")
        for title in ("Refund order 1042", "Refund order 1043"):
            proposed.append(await _propose(setup, stage_input.run_id, title))
        return StageResult(
            status=StageStatus.NEEDS_HUMAN,
            summary="the refunds are proposed; the spec depends on them",
            reason="question",
            awaits_actions=[*proposed, "act-another-run-s"],
        )

    setup.adapters.executor.handler = run
    return started


async def _requests(setup: Fixture) -> list[Any]:
    from sqlalchemy import select
    from tranibor_api.db.models import HumanRequest
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        rows = (
            await session.execute(select(HumanRequest).where(HumanRequest.work_item_id == setup.work_item_id))
        ).scalars()
        return list(rows)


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


def _record(name: str, history: Any) -> None:
    if recording_history():
        target = HISTORIES / name
        target.write_text(json.dumps(json.loads(history.to_json()), indent=1) + "\n", encoding="utf-8")


async def test_the_step_resumes_once_its_actions_settled_and_reads_what_became_of_them(
    setup: Fixture, temporal_env: Any, worker_factory: Any
) -> None:
    """The question names the two refunds its run proposed, and not the id another run's: it waits for them.
    One settles: the work item still waits. The second settles: the platform answers, the step resumes, and
    its run reads each outcome and the approver's reason."""
    from temporalio.worker import Replayer
    from tranibor_orchestrator.extension_parts import all_workflows

    await use_workflow(setup)
    proposed: list[str] = []
    started = waits_for_what_it_proposed(setup, proposed)
    async with worker_factory():
        handle = await start(temporal_env, setup)
        await _wait_state(handle, "needs_human")
        await _wait_until(handle, "abandon is offered", lambda s: s["pending_request"])
        [question] = [r for r in await _requests(setup) if (r.payload or {}).get("awaits_actions")]
        assert question.kind == "question" and question.payload["awaits_actions"] == proposed

        await _settle(proposed[0], "succeeded")
        await handle.signal("action_settled", {"action_id": proposed[0], "status": "succeeded"})
        await _settle(proposed[1], "rejected", REASON)
        status = await handle.query("status")
        assert status["state"] == "needs_human" and await _runs(setup) == 1, "one of two settled: it waits"

        await handle.signal("action_settled", {"action_id": proposed[1], "status": "rejected"})
        await _wait_state(handle, "awaiting_spec_approval")
        await handle.signal("control", {"action": "stop"})
        await handle.result()
        history = await handle.fetch_history()

    assert await _runs(setup) == 2
    prompt = str(started[-1].playbook.prompt)
    assert "The actions this step waited for settled." in prompt, prompt
    assert f"`{proposed[0]}` · Refund order 1042: **succeeded**" in prompt, prompt
    assert f"`{proposed[1]}` · Refund order 1043: **rejected** — reason given: {REASON}" in prompt, prompt
    assert "act-another-run-s" not in prompt
    closed = {r.id: r for r in await _requests(setup)}[question.id]
    assert closed.decided_at is not None and closed.decided_by == "the platform"

    await Replayer(workflows=all_workflows()).replay_workflow(history)
    _record("wi-awaits-proposed-actions-S90-11.json", history)


async def test_a_step_that_names_nothing_its_run_proposed_asks_a_person(
    setup: Fixture, temporal_env: Any, worker_factory: Any
) -> None:
    """An id its run did not propose is not waited for: with none left, the step asks a person, as before."""
    await use_workflow(setup)
    setup.adapters.executor.queue_result(
        StageResult(
            status=StageStatus.NEEDS_HUMAN,
            summary="waiting for someone else's action",
            reason="question",
            awaits_actions=["act-another-run-s"],
        )
    )
    async with worker_factory():
        handle = await start(temporal_env, setup)
        await _wait_state(handle, "needs_human")
        await _wait_until(handle, "abandon is offered", lambda s: s["pending_request"])
        await handle.signal("control", {"action": "stop"})
        await handle.result()

    asked = [r for r in await _requests(setup) if (r.payload or {}).get("run_id")]
    assert asked and all("awaits_actions" not in r.payload for r in asked)
    assert {r.kind for r in asked} == {"approval"}


async def test_a_history_from_before_the_marker_replays_unchanged(
    setup: Fixture, temporal_env: Any, worker_factory: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Played as the code before the marker played it, the step's question was a person's: the settlement of
    the actions it named woke nothing, and the work item waited. Replayed against the code of today, that
    history takes the same decisions: the marker is not in it."""
    from temporalio.worker import Replayer
    from tranibor_orchestrator.extension_parts import all_workflows
    from tranibor_orchestrator.workflows import interpreter

    real = interpreter.workflow.patched
    monkeypatch.setattr(
        interpreter.workflow, "patched", lambda marker: False if marker == MARKER else real(marker)
    )
    await use_workflow(setup)
    proposed: list[str] = []
    waits_for_what_it_proposed(setup, proposed)
    async with worker_factory():
        handle = await start(temporal_env, setup)
        await _wait_state(handle, "needs_human")
        await _wait_until(handle, "abandon is offered", lambda s: s["pending_request"])
        for action_id in proposed:
            await _settle(action_id, "succeeded")
            await handle.signal("action_settled", {"action_id": action_id, "status": "succeeded"})
        status = await handle.query("status")
        assert status["state"] == "needs_human" and await _runs(setup) == 1, "before the marker, it waited"
        await handle.signal("control", {"action": "stop"})
        await handle.result()
        history = await handle.fetch_history()

    assert all("awaits_actions" not in (r.payload or {}) for r in await _requests(setup))
    monkeypatch.undo()
    assert interpreter.workflow.patched is real
    await Replayer(workflows=all_workflows()).replay_workflow(history)
    _record("wi-awaits-proposed-actions-before-the-marker-S90-11.json", history)
    assert interpreter.AWAITS_PROPOSED_ACTIONS == MARKER


@pytest.mark.parametrize(
    ("name", "markers", "runs"),
    [
        ("wi-awaits-proposed-actions-S90-11.json", {MARKER}, 2),
        ("wi-awaits-proposed-actions-before-the-marker-S90-11.json", set(), 1),
    ],
)
async def test_the_archived_histories_are_what_they_say(name: str, markers: set[str], runs: int) -> None:
    """`tests/replay/test_replay.py` replays both archived histories against the code of today. Each is what
    its name says: the one recorded with the marker asked it and resumed the step; the one recorded before it
    never asked it and ran the step once."""
    events = json.loads((HISTORIES / name).read_text(encoding="utf-8"))["events"]
    started = [
        event
        for event in events
        if event["eventType"] == "EVENT_TYPE_ACTIVITY_TASK_SCHEDULED"
        and event["activityTaskScheduledEventAttributes"]["activityType"]["name"] == "start_run"
    ]
    assert _asked(events) & {MARKER} == markers and len(started) == runs, (name, len(started))


async def test_a_tool_action_wakes_its_work_item_only_while_a_question_waits_for_it(setup: Fixture) -> None:
    """A transition's action always wakes the interpreter that proposed it. A tool's action wakes its work
    item only while a pending question names it in `awaits_actions`: before, a settlement had no one to wake,
    and once the question is answered it has none either."""
    from datetime import UTC, datetime

    from tranibor_api.db.models import Action, HumanRequest, Project
    from tranibor_api.db.session import session_scope
    from tranibor_api.temporal import interpreter_id
    from tranibor_orchestrator.activities.actions import _waiting_interpreter

    action_id = await _propose(setup, "run-1", "Refund order 1042")
    expected = interpreter_id("northwind", setup.project_slug, setup.tracker_key)

    async def waiting() -> str | None:
        async with session_scope() as session:
            action = await session.get(Action, action_id)
            project = await session.get(Project, setup.project_id)
            assert action is not None and project is not None
            return await _waiting_interpreter(session, action, project)

    assert await waiting() is None, "no question waits for it"
    async with session_scope() as session:
        request = HumanRequest(
            work_item_id=setup.work_item_id,
            project_id=setup.project_id,
            transition_id="t-refine",
            kind="question",
            payload={"question": "the refunds", "awaits_actions": [action_id], "run_id": "run-1"},
            requested_at=datetime.now(UTC),
        )
        session.add(request)
        await session.flush()
        request_id = request.id
    assert await waiting() == expected

    async with session_scope() as session:
        answered = await session.get(HumanRequest, request_id)
        assert answered is not None
        answered.decided_at = datetime.now(UTC)
    assert await waiting() is None, "the question was answered: nothing waits for it any more"


async def test_an_executor_that_suspends_resumes_the_same_run(
    setup: Fixture, temporal_env: Any, worker_factory: Any
) -> None:
    """With `suspend` and `resume`, the run's sandbox waits suspended while its actions settle, as for a
    person's answer (ADR 0053 §4): the settlement resumes THAT run, with the outcomes, and no second run
    starts."""
    from sqlalchemy import select
    from tranibor_api.db.models import Run
    from tranibor_api.db.session import session_scope

    await use_workflow(setup)
    executor = setup.adapters.executor
    executor.capabilities = frozenset({"suspend", "resume"})
    proposed: list[str] = []
    waits_for_what_it_proposed(setup, proposed)
    async with worker_factory():
        handle = await start(temporal_env, setup)
        await _wait_state(handle, "needs_human")
        await _wait_until(handle, "abandon is offered", lambda s: s["pending_request"])
        (first,) = [spec.run_id for spec in executor.started]
        assert [run for run, _ in executor.suspended] == [first], "the sandbox waits, suspended"
        executor.queue_result(refine_result("spec"))  # what the resumed run ends with
        for action_id in proposed:
            await _settle(action_id, "succeeded")
            await handle.signal("action_settled", {"action_id": action_id, "status": "succeeded"})
        await _wait_state(handle, "awaiting_spec_approval")
        await handle.signal("control", {"action": "stop"})
        await handle.result()

    assert await _runs(setup) == 1 and executor.resumed == [first], "the settlement resumed the run"
    async with session_scope() as session:
        (run,) = (await session.execute(select(Run).where(Run.work_item_id == setup.work_item_id))).scalars()
        prompt = str(run.stage_input["playbook"]["prompt"])
    assert f"`{proposed[1]}` · Refund order 1043: **succeeded**" in prompt, prompt
