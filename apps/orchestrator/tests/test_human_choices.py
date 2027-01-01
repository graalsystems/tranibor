"""A waiting state offers every human transition out of it (#2110, ADR 0320).

The interpreter opened one request, for the first human transition, with its form: a second transition out of
the same state could never be taken (`procurement`'s "close without an award"). The request now carries the
choices, each with its own form, and the decision names the transition it takes. Real interpreter, fakes,
Temporal's test server; the history replays and is archived (`HUMAN_CHOICES`). The previous code refuses it:
it took the first transition, and ran no second draft.
"""

from __future__ import annotations

import asyncio
import json
import pathlib
from typing import Any

import pytest

from .conftest import Fixture, recording_history, stage_result

pytestmark = pytest.mark.asyncio

HISTORY = (
    pathlib.Path(__file__).resolve().parents[3]
    / "tests"
    / "replay"
    / "histories"
    / "wi-human-transitions-offered-2110.json"
)

ACCEPT_FORM = {"type": "object", "required": ["note"], "properties": {"note": {"type": "string"}}}
REDO_FORM = {"type": "object", "required": ["why"], "properties": {"why": {"type": "string"}}}

TWO_WAYS_OUT = """apiVersion: tranibor/v1
kind: Workflow
metadata:
  name: draft-then-decide
  version: 1
  inputs:
    type: object
    properties:
      note: { type: string }
      why: { type: string }
initial: inbox
actors:
  writer: { type: agent, role: refine, model: "profile:standard" }
  owner: { type: human, group: maintainers, sla_hours: 24 }
states:
  inbox: { display: Drafting }
  review: { display: Review, kind: wait }
  accepted: { display: Accepted, terminal: true }
  needs_human: { display: Needs a human, kind: wait }
  abandoned: { display: Abandoned, terminal: true }
transitions:
  - { id: t-draft, from: inbox, to: review, by: writer, outputs: [brief] }
  - id: t-accept
    from: review
    to: accepted
    by: owner
    task:
      title: Accept the draft
      form: { type: object, required: [note], properties: { note: { type: string } } }
      attest: I read the draft.
  - id: t-redo
    from: review
    to: inbox
    by: owner
    task:
      title: Ask for another draft
      form: { type: object, required: [why], properties: { why: { type: string } } }
  - { id: t-abandon, from: needs_human, to: abandoned, by: owner }
defaults:
  from_any_agent_state: { on_question: needs_human }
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
        definition = await publish_workflow(session, SYSTEM, project, TWO_WAYS_OUT)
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


async def _pending(handle: Any, after: str | None = None) -> str:
    for _ in range(1200):
        pending = (await handle.query("status")).get("pending_request")
        if pending and pending != after:
            return str(pending)
        await asyncio.sleep(0.05)
    raise AssertionError(f"no new request (status: {await handle.query('status')})")


async def test_a_person_takes_the_second_human_transition_of_a_state(
    setup: Fixture, temporal_env: Any, worker_factory: Any
) -> None:
    from temporalio.worker import Replayer
    from tranibor_api.db.models import HumanRequest
    from tranibor_api.db.session import session_scope
    from tranibor_orchestrator.extension_parts import all_workflows

    drafts: list[str] = []

    def play(stage_input: Any) -> Any:
        drafts.append(stage_input.transition.id)
        return stage_result("a draft", outputs={"brief": f"# Draft {len(drafts)}"})

    setup.adapters.executor.handler = play
    async with worker_factory():
        handle = await _start(setup, temporal_env)
        first = await _pending(handle)
        async with session_scope() as session:
            request = await session.get(HumanRequest, first)
            assert request is not None
            payload = dict(request.payload)
        assert (request.kind, request.transition_id, payload["form"]) == ("task", "t-accept", ACCEPT_FORM)
        assert [
            (c["transition_id"], c["to"], c["kind"], c["title"], c["form"], c["attest"])
            for c in payload["choices"]
        ] == [
            ("t-accept", "accepted", "task", "Accept the draft", ACCEPT_FORM, "I read the draft."),
            ("t-redo", "inbox", "task", "Ask for another draft", REDO_FORM, None),
        ], "every human transition of the state is offered, each with its own form"

        # The second one: back to drafting, and the agent drafts again.
        await handle.signal(
            "human_decision",
            {
                "request_id": first,
                "transition_id": "t-redo",
                "kind": "task",
                "approved": True,
                "values": {"why": "Too long."},
                "decided_by": "owner@acme.test",
            },
        )
        second = await _pending(handle, after=first)
        # A decision that names no transition takes the first, as every sender did before.
        await handle.signal(
            "human_decision",
            {
                "request_id": second,
                "kind": "task",
                "approved": True,
                "values": {"note": "Fine."},
                "attestation": "I read the draft.",
                "decided_by": "owner@acme.test",
            },
        )
        result = await asyncio.wait_for(handle.result(), timeout=120)
        history = await handle.fetch_history()
    await Replayer(workflows=all_workflows()).replay_workflow(history)
    if recording_history():
        HISTORY.write_text(json.dumps(json.loads(history.to_json()), indent=1) + "\n", encoding="utf-8")

    assert drafts == ["t-draft", "t-draft"], "the second human transition led back to drafting"
    assert result["state"] == "accepted"


async def test_a_state_with_one_human_transition_offers_no_choice() -> None:
    from tranibor_contracts import Workflow
    from tranibor_core import WorkflowEngine, parse_workflow

    workflow, _ = parse_workflow(TWO_WAYS_OUT)
    engine = WorkflowEngine(workflow)
    accept = engine.select_transition("review")
    assert accept is not None and accept.id == "t-accept"
    assert [t.id for t in engine.human_choices("review", accept)] == ["t-accept", "t-redo"]
    single = workflow.model_dump(mode="json", by_alias=True, exclude_none=True)
    single["transitions"] = [t for t in single["transitions"] if t["id"] != "t-redo"]
    lone = WorkflowEngine(Workflow.model_validate(single))
    accept = lone.select_transition("review")
    assert accept is not None and [t.id for t in lone.human_choices("review", accept)] == ["t-accept"]


async def test_the_archived_history_replays() -> None:
    from temporalio.client import WorkflowHistory
    from temporalio.worker import Replayer
    from tranibor_orchestrator.extension_parts import all_workflows

    archived = json.loads(HISTORY.read_text(encoding="utf-8"))
    await Replayer(workflows=all_workflows()).replay_workflow(WorkflowHistory.from_json("wi", archived))
