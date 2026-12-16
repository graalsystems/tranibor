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


async def _read() -> list[str]:
    """What the readers of every copy read now."""
    from tranibor_api.db.models import ArtifactHead, ArtifactRecord
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        read = select(ArtifactRecord.content).join(
            ArtifactHead,
            (ArtifactHead.id == ArtifactRecord.head_id)
            & (ArtifactHead.published_version == ArtifactRecord.version),
        )
        return [str(content) for content in (await session.execute(read)).scalars()]


async def _written_meanwhile(setup: Fixture, text: str) -> None:
    """The next version of the report, which no step of the work item was accepted with."""
    from tranibor_api.db.models import Project, Run, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.artifacts import record_inline_outputs

    async with session_scope() as session:
        item = await session.get(WorkItem, setup.work_item_id)
        project = await session.get(Project, setup.project_id)
        run = (await session.execute(select(Run).order_by(Run.created_at).limit(1))).scalar_one()
        assert item is not None and project is not None
        await record_inline_outputs(
            session, org_id=project.org_id, item=item, run=run, outputs={"report": text}, types={}
        )


async def _approval(setup: Fixture, *, approved: bool = True) -> dict[str, Any]:
    """The decision the API sends: with the versions the ticket holds as the person approves."""
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.workflow_publications import versions_now

    decided = {"approved": approved, "decided_by": "ada@northwind.dev", "kind": "approval"}
    if not approved:
        return decided
    async with session_scope() as session:
        return {**decided, "outputs": await versions_now(session, setup.work_item_id, ["report"])}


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
    async with worker_factory():
        handle = await start(temporal_env, ready)
        await wait_state(handle, "to_approve")
        assert await _published() == [], "nobody has approved anything"
        await handle.signal(
            "human_decision", {**await _approval(ready, approved=False), "reason": "too short"}
        )
        for _ in range(600):
            if await runs(ready) == 2:
                break
            await asyncio.sleep(0.1)
        await wait_until(
            handle, "asked again", lambda s: s["state"] == "to_approve" and s.get("pending_request")
        )
        assert await _published() == [], "a refusal publishes nothing"
        await handle.signal("human_decision", await _approval(ready))
        await handle.result()
        assert (await handle.query("status"))["state"] == "done"
    assert await _published() == [("report", 1, [ready.project_slug])], "one copy, of what was approved"
    assert await _read() == ["# Report\n\nThe whole month.\n"]
    assert await _told(ready) == [("output_published", None)]


async def test_a_version_written_after_the_result_is_accepted_is_not_published(
    ready: Fixture, temporal_env: Any, worker_factory: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Written before the first attempt of the activity, and again before its second: both publish the version
    the run produced, and the history that replays names it."""
    from temporalio.worker import Replayer
    from tranibor_orchestrator.activities import publications
    from tranibor_orchestrator.extension_parts import all_workflows

    attempts: list[int | None] = []
    real = publications.publish_output

    async def written_meanwhile(session: Any, store: Any, step: Any, *args: Any) -> Any:
        attempts.append(step.version)
        await _written_meanwhile(ready, f"# Report\n\nNobody read this one ({len(attempts)}).\n")
        done = await real(session, store, step, *args)
        if len(attempts) == 1:
            raise RuntimeError("the worker stopped before it committed")
        return done

    monkeypatch.setattr(publications, "publish_output", written_meanwhile)
    await use_workflow(ready, BY_THE_STEP)
    scripted(ready.adapters, _report())
    async with worker_factory():
        handle = await start(temporal_env, ready)
        await wait_state(handle, "to_approve")
        history = await _stopped(handle)
    assert attempts == [1, 1]
    assert await _read() == ["# Report\n\nThe month.\n"]
    await Replayer(workflows=all_workflows()).replay_workflow(history)


async def test_a_version_written_after_the_approval_is_not_published(
    ready: Fixture, temporal_env: Any, worker_factory: Any
) -> None:
    """The person approved what the ticket held then: the decision carries it."""
    await use_workflow(ready, ONCE_APPROVED)
    scripted(ready.adapters, _report())
    async with worker_factory():
        handle = await start(temporal_env, ready)
        await wait_state(handle, "to_approve")
        decision = await _approval(ready)
        await _written_meanwhile(ready, "# Report\n\nNobody approved this one.\n")
        await handle.signal("human_decision", decision)
        await handle.result()
    assert decision["outputs"] == {"report": 1}
    assert await _read() == ["# Report\n\nThe month.\n"]


async def test_an_approval_that_names_no_version_publishes_none(
    ready: Fixture, temporal_env: Any, worker_factory: Any
) -> None:
    """Nothing says what the person approved (an API older than the interpreter): the version the run produced
    before is not taken for it."""
    await use_workflow(ready, ONCE_APPROVED)
    scripted(ready.adapters, _report())
    async with worker_factory():
        handle = await start(temporal_env, ready)
        await wait_state(handle, "to_approve")
        await handle.signal(
            "human_decision", {"approved": True, "decided_by": "ada@northwind.dev", "kind": "approval"}
        )
        await handle.result()
    assert await _published() == []
    assert await _told(ready) == [("output_not_published", "no_output")]


async def test_the_outcome_of_a_run_names_the_versions_it_produced(ready: Fixture) -> None:
    """The content an earlier run had written makes no new version, and a later one is somebody else's: for an
    inline output as for a file, the run's own is named, again when the activity is tried again. A run that
    did not succeed names none."""
    from tranibor_adapters.fakes import FakeObjectStore
    from tranibor_api.db.models import Project, Run, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.artifacts import record_inline_outputs, store_file
    from tranibor_api.services.receipts import PRODUCED, READ, record_digests
    from tranibor_orchestrator.activities.outcome import record_run_outcome

    store = FakeObjectStore()
    transition = {"outputs": ["report", "deck", "notes"], "output_types": {"deck": "pptx", "notes": "docx"}}

    async def wrote(run_id: str, deck: bytes, *, report: str | None = None) -> None:
        async with session_scope() as session:
            item = await session.get(WorkItem, ready.work_item_id)
            project = await session.get(Project, ready.project_id)
            assert item is not None and project is not None
            run = await session.get(Run, run_id) or Run(
                id=run_id,
                work_item_id=item.id,
                project_id=project.id,
                stage_role="refine",
                status="running",
                stage_input={"transition": transition},
            )
            session.add(run)
            await session.flush()
            of = {"org_id": project.org_id, "item": item, "run": run}
            row = await store_file(session, store, **of, name="deck", type_="pptx", data=deck)
            receipt = {"run_id": run_id, "stage": "refine", "digests": {"deck": row.digest}}
            await record_digests(
                session, org_id=project.org_id, work_item_id=item.id, genre=PRODUCED, **receipt
            )
            if report is not None:
                await record_inline_outputs(session, **of, outputs={"report": report}, types={})

    async def outcome(run_id: str, result: StageResult) -> dict[str, int]:
        done = await record_run_outcome(
            {
                "project_id": ready.project_id,
                "run_id": run_id,
                "result": result.model_dump(mode="json", by_alias=True),
            }
        )
        return dict(done["outputs"])

    async def read_notes(run_id: str) -> None:
        """The run reads a file of the work item, named like an output it did not write."""
        async with session_scope() as session:
            item = await session.get(WorkItem, ready.work_item_id)
            project = await session.get(Project, ready.project_id)
            run = await session.get(Run, "run-1")
            assert item is not None and project is not None and run is not None
            of = {"org_id": project.org_id, "item": item, "run": run}
            row = await store_file(session, store, **of, name="notes", type_="docx", data=b"the notes")
            await record_digests(
                session,
                org_id=project.org_id,
                work_item_id=item.id,
                run_id=run_id,
                stage="refine",
                digests={"notes": row.digest},
                genre=READ,
            )

    month = "# Report\n\nThe month.\n"
    await wrote("run-1", b"the deck", report=month)
    await wrote("run-2", b"a draft")
    await wrote("run-3", b"the deck")
    await wrote("run-4", b"the deck")  # the bytes run-3 wrote: no new version
    await read_notes("run-4")
    assert await outcome("run-4", _report(month)) == {"report": 1, "deck": 3}
    await wrote("run-5", b"another deck")  # later than run-4's
    assert await outcome("run-4", _report(month)) == {"report": 1, "deck": 3}
    assert await outcome("run-2", _report(month)) == {"report": 1, "deck": 2}
    failed = StageResult(status=StageStatus.FAILED, summary="crashed", reason="agent_error")
    assert await outcome("run-5", failed) == {}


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


@pytest.mark.parametrize("source", [BY_THE_STEP, ONCE_APPROVED], ids=["the step", "the person"])
async def test_the_local_mode_publishes_the_accepted_version(
    ready: Fixture, monkeypatch: pytest.MonkeyPatch, source: str
) -> None:
    from tranibor_orchestrator.activities import tracker
    from tranibor_orchestrator.local import run_local

    real = tracker.update_status_comment

    async def written_meanwhile(payload: dict[str, Any]) -> Any:
        await _written_meanwhile(ready, "# Report\n\nNobody accepted this one.\n")
        return await real(payload)

    monkeypatch.setattr(tracker, "update_status_comment", written_meanwhile)
    await use_workflow(ready, source)
    scripted(ready.adapters, _report())
    if source == ONCE_APPROVED:  # the approval comes after the first of these versions: it accepts that one
        monkeypatch.setattr(tracker, "update_status_comment", real)
        await run_local(ready.project_id, ready.work_item_id, max_steps=1)
        monkeypatch.setattr(tracker, "update_status_comment", written_meanwhile)
    trace = await run_local(ready.project_id, ready.work_item_id)
    assert trace.final_state == "done", trace.summary()
    assert await _read() == ["# Report\n\nThe month.\n"]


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
