# SPDX-License-Identifier: Apache-2.0
"""WHEN a workflow publishes the output its transition declares (S95-12, ADR 0295 §14): once the step's result
is accepted, or once its person approved, and never otherwise.

Who acts, whom, what is refused and why it happens once are the API's: `apps/api/tests/
test_workflow_publications.py`. Here a real interpreter runs a work item whose responsible person accepted
it, on the two ways to write `publish:`: on the step that writes the report (`BY_THE_STEP`), and on the step
of the person who approves it (`ONCE_APPROVED`).
"""

from __future__ import annotations

import asyncio
import json
import pathlib
from typing import Any

import pytest
from sqlalchemy import select
from tranibor_adapters.fakes import FakeObjectStore
from tranibor_adapters.storage import ObjectStoreError
from tranibor_contracts import StageResult, StageStatus
from tranibor_testkit.interpreter import scripted, start, wait_state
from tranibor_testkit.workflows import use_workflow

from .conftest import Fixture, recording_history, stage_result

HISTORIES = pathlib.Path(__file__).resolve().parents[3] / "tests" / "replay" / "histories"
PUBLISH = "    publish: { report: { to: [project] } }\n"
SOURCE = """\
apiVersion: tranibor/v1
kind: Workflow
metadata: { name: monthly-report, version: 1, description: A report a person approves. }
actors:
  writer: { type: agent, role: refine, model: "profile:standard" }
  owner: { type: human, group: product-owners, sla_hours: 24 }
states:
  inbox: { display: To write }
  to_approve: { display: To approve, kind: wait }
  needs_human: { display: Needs a human, kind: wait }
  done: { display: Done, terminal: true }
transitions:
  - id: t-write
    from: inbox
    to: to_approve
    by: writer
    outputs: [report]
    on_fail: { to: inbox, max_attempts: 2, escalate_to: needs_human }
%s  - id: t-approve
    from: to_approve
    to: done
    by: owner
    on_reject: inbox
    timeout_hours: 72
%sdefaults:
  from_any_agent_state: { on_question: needs_human, on_budget_exceeded: needs_human, on_timeout: needs_human }
"""
BY_THE_STEP = SOURCE % (PUBLISH, "")
ONCE_APPROVED = SOURCE % ("", PUBLISH)
WITHOUT = SOURCE % ("", "")


def _report(text: str = "# Report\n\nThe month.\n") -> StageResult:
    result: StageResult = stage_result("written", outputs={"report": text})
    return result


@pytest.fixture
async def ready(setup: Fixture) -> Any:
    """The work item, which its responsible person, a member of the organisation and the project, accepted."""
    from tranibor_api.db.models import Membership, Project, User, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.object_store import use_object_store
    from tranibor_core import utcnow

    async with session_scope() as session:
        project = await session.get(Project, setup.project_id)
        item = await session.get(WorkItem, setup.work_item_id)
        assert project is not None and item is not None
        user = User(email="ada@northwind.dev", display_name="Ada Lovelace")
        session.add(user)
        await session.flush()
        for where in (None, project.id):
            session.add(
                Membership(user_id=user.id, org_id=project.org_id, project_id=where, role="contributor")
            )
        item.responsible_user_id, item.responsible_state = user.id, "accepted"
        item.responsible_since, item.responsible_source = utcnow(), "claim"
    use_object_store(FakeObjectStore())
    yield setup
    use_object_store(None)


async def _published() -> list[tuple[str, int, list[str]]]:
    """(name, version its readers have, whom it is shared with) of every artifact a person owns."""
    from tranibor_api.db.models import ArtifactGrant, ArtifactHead
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        grants = list((await session.execute(select(ArtifactGrant))).scalars())
        heads = list((await session.execute(select(ArtifactHead))).scalars())
        return [
            (head.name, head.published_version or 0, [g.subject for g in grants if g.head_id == head.id])
            for head in heads
        ]


async def _told(setup: Fixture) -> list[tuple[str, str | None]]:
    """What the work item was told of its publications: the last word of the event's type, and the reason."""
    from tranibor_api.db.models import Event
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        events = (
            await session.execute(
                select(Event).where(Event.work_item_id == setup.work_item_id).order_by(Event.ts)
            )
        ).scalars()
        return [
            (event.type.rsplit(".", 1)[1], event.payload.get("reason"))
            for event in events
            if ".output_" in event.type
        ]


async def _stopped(handle: Any) -> Any:
    await handle.signal("control", {"action": "stop"})
    await handle.result()
    return await handle.fetch_history()


def _activities(history: Any) -> list[str]:
    return [
        event.activity_task_scheduled_event_attributes.activity_type.name
        for event in history.events
        if event.HasField("activity_task_scheduled_event_attributes")
    ]


def _asked(history: Any) -> bool:
    """Whether the history holds the marker of `PUBLISH_OUTPUTS`."""
    return any("publish-outputs" in str(event) for event in history.events)


async def test_an_accepted_step_publishes_its_output_and_its_history_replays(
    ready: Fixture, temporal_env: Any, worker_factory: Any
) -> None:
    from temporalio.worker import Replayer
    from tranibor_orchestrator.extension_parts import all_workflows

    await use_workflow(ready, BY_THE_STEP)
    scripted(ready.adapters, _report())
    async with worker_factory():
        handle = await start(temporal_env, ready)
        await wait_state(handle, "to_approve")
        history = await _stopped(handle)

    assert await _published() == [("report", 1, [ready.project_slug])]
    assert await _told(ready) == [("output_published", None)]
    assert _activities(history).count("publish_step_output") == 1
    assert _asked(history)
    await Replayer(workflows=all_workflows()).replay_workflow(history)
    if recording_history():
        target = HISTORIES / "wi-publishes-an-output-S95-12.json"
        target.write_text(json.dumps(json.loads(history.to_json()), indent=1) + "\n", encoding="utf-8")


@pytest.mark.parametrize(
    "ended",
    [
        StageResult(
            status=StageStatus.FAILED,
            summary="the agent crashed",
            reason="agent_error",
            outputs={"report": "half of it"},
        ),
        StageResult(
            status=StageStatus.NEEDS_HUMAN,
            summary="which month?",
            reason="question",
            questions=[{"text": "Which month?", "options": ["May", "June"]}],
            outputs={"report": "half of it"},
        ),
    ],
    ids=["failed", "asks"],
)
async def test_a_step_that_failed_or_asks_publishes_nothing(
    ready: Fixture, temporal_env: Any, worker_factory: Any, ended: StageResult
) -> None:
    await use_workflow(ready, BY_THE_STEP)
    scripted(ready.adapters, ended, ended)
    async with worker_factory():
        handle = await start(temporal_env, ready)
        await wait_state(handle, "needs_human")
        history = await _stopped(handle)
    assert (await _published(), await _told(ready)) == ([], [])
    assert "publish_step_output" not in _activities(history)


async def test_what_a_person_approves_is_published_once_they_approved_it(
    ready: Fixture, temporal_env: Any, worker_factory: Any
) -> None:
    """Refused, nothing leaves; the second report, approved, does."""
    from tranibor_testkit.interpreter import runs, wait_until

    await use_workflow(ready, ONCE_APPROVED)
    scripted(ready.adapters, _report("# Report\n\nToo short.\n"), _report("# Report\n\nThe whole month.\n"))
    decided = {"decided_by": "ada@northwind.dev", "kind": "approval"}
    async with worker_factory():
        handle = await start(temporal_env, ready)
        await wait_state(handle, "to_approve")
        assert await _published() == [], "nobody has approved anything"
        await handle.signal("human_decision", {**decided, "approved": False, "reason": "too short"})
        for _ in range(600):
            if await runs(ready) == 2:
                break
            await asyncio.sleep(0.1)
        await wait_until(
            handle, "asked again", lambda s: s["state"] == "to_approve" and s.get("pending_request")
        )
        assert await _published() == [], "a refusal publishes nothing"
        await handle.signal("human_decision", {**decided, "approved": True})
        await handle.result()
        assert (await handle.query("status"))["state"] == "done"
    assert await _published() == [("report", 1, [ready.project_slug])], "one copy, of what was approved"
    assert await _told(ready) == [("output_published", None)]


async def test_an_attempt_whose_answer_is_lost_publishes_once(
    ready: Fixture, temporal_env: Any, worker_factory: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The first attempt commits, then dies: the second finds it done."""
    from tranibor_orchestrator.activities import publications

    attempts: list[str] = []
    real = publications.publish_output

    async def dies_after(session: Any, store: Any, step: Any, *args: Any) -> Any:
        done = await real(session, store, step, *args)
        attempts.append(step.key)
        if len(attempts) == 1:
            await session.commit()
            raise RuntimeError("the worker stopped")
        return done

    monkeypatch.setattr(publications, "publish_output", dies_after)
    await use_workflow(ready, BY_THE_STEP)
    scripted(ready.adapters, _report())
    async with worker_factory():
        handle = await start(temporal_env, ready)
        await wait_state(handle, "to_approve")
        await _stopped(handle)
    assert len(attempts) == 2 and len(set(attempts)) == 1, "the same step, said by its key"
    assert await _published() == [("report", 1, [ready.project_slug])]
    assert await _told(ready) == [("output_published", None)]


async def _unanswered(*_: Any) -> Any:
    raise ObjectStoreError("the store does not answer")


async def test_a_publication_that_fails_is_told_and_the_work_item_goes_on(
    ready: Fixture, temporal_env: Any, worker_factory: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_orchestrator.activities import publications

    await use_workflow(ready, BY_THE_STEP)
    scripted(ready.adapters, _report())
    monkeypatch.setattr(publications, "publish_output", _unanswered)
    async with worker_factory():
        handle = await start(temporal_env, ready)
        await wait_state(handle, "to_approve")
        await handle.signal(
            "human_decision", {"approved": True, "decided_by": "ada@northwind.dev", "kind": "approval"}
        )
        await handle.result()
        assert (await handle.query("status"))["state"] == "done"
        history = await handle.fetch_history()
    assert await _published() == []
    assert await _told(ready) == [("output_not_published", "failed")]
    assert _activities(history).count("record_output_not_published") == 1


async def test_a_cancelled_work_item_is_not_a_publication_that_failed(
    ready: Fixture, temporal_env: Any, worker_factory: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from temporalio.client import WorkflowFailureError
    from tranibor_orchestrator.activities import publications

    begun = asyncio.Event()

    async def never(*_: Any) -> Any:
        begun.set()
        await asyncio.sleep(5)
        raise RuntimeError("cancelled meanwhile")

    monkeypatch.setattr(publications, "publish_output", never)
    await use_workflow(ready, BY_THE_STEP)
    scripted(ready.adapters, _report())
    async with worker_factory():
        handle = await start(temporal_env, ready)
        await asyncio.wait_for(begun.wait(), 60)
        await handle.cancel()
        with pytest.raises(WorkflowFailureError):  # gone on, it would wait for a person and never end
            await asyncio.wait_for(handle.result(), 60)
        history = await handle.fetch_history()
    assert "record_output_not_published" not in _activities(history)


async def test_a_workflow_that_declares_nothing_asks_nothing(
    ready: Fixture, temporal_env: Any, worker_factory: Any
) -> None:
    """Its history is the one it was: no marker, no activity more."""
    await use_workflow(ready, WITHOUT)
    scripted(ready.adapters, _report())
    async with worker_factory():
        handle = await start(temporal_env, ready)
        await wait_state(handle, "to_approve")
        history = await _stopped(handle)
    assert not _asked(history)
    assert "publish_step_output" not in _activities(history)
    assert await _published() == []


async def test_the_local_mode_publishes_too(ready: Fixture) -> None:
    """`make demo` and `dev simulate` run the same workflow, without Temporal."""
    from tranibor_orchestrator.local import run_local

    await use_workflow(ready, ONCE_APPROVED)
    scripted(ready.adapters, _report(), _report("# Report\n\nAgain.\n"))
    trace = await run_local(ready.project_id, ready.work_item_id, approve=lambda *_: False, max_steps=2)
    assert trace.final_state == "inbox" and await _published() == []
    trace = await run_local(ready.project_id, ready.work_item_id)
    assert trace.final_state == "done", trace.summary()
    assert await _published() == [("report", 1, [ready.project_slug])]


async def test_the_local_mode_tells_a_failure_and_goes_on(
    ready: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_orchestrator.activities import publications
    from tranibor_orchestrator.local import run_local

    await use_workflow(ready, BY_THE_STEP)
    scripted(ready.adapters, _report())
    monkeypatch.setattr(publications, "publish_output", _unanswered)
    trace = await run_local(ready.project_id, ready.work_item_id)
    assert trace.final_state == "done", trace.summary()
    assert await _told(ready) == [("output_not_published", "failed")]
