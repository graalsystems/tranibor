"""A transition's `when` reads the work item's values, not only its last stage's answer (S101-06, ADR 0331).

The triage answers `risk` and `size`; the review runs after it and answers its verdict. At the pull request,
a low-risk small change is approved by the platform, and anything else waits for a maintainer. Before ADR
0331, `when` read the review's answer alone: `risk` was missing there, and every change waited. Real
interpreter, fakes, Temporal's test server; the histories replay and are archived.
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

HISTORIES = pathlib.Path(__file__).resolve().parents[3] / "tests" / "replay" / "histories"

#: The pattern of "Let a low-risk change skip the maintainer's approval" (`docs/site/use/workflows.md`),
#: cut down to its steps. Its approved state is not named `pr_approved`: a platform step into a `pr_` state
#: opens a pull request (the name's effect, #175), a step effect of the `software-delivery` plugin, which a
#: deployment without its extension refuses (ADR 0181, round D). `when` reads the same values either way.
LOW_RISK = """apiVersion: tranibor/v1
kind: Workflow
metadata: { name: low-risk-skips-approval, version: 1 }
initial: inbox
actors:
  triager: { type: agent, role: triage, model: "profile:cheap" }
  reviewer: { type: agent, role: review, model: "profile:standard" }
  platform: { type: system }
  maintainers: { type: human, group: maintainers, sla_hours: 8 }
states:
  inbox: { display: To triage }
  triaged: { display: Triaged }
  awaiting_pr_approval: { display: Pull request to approve, kind: wait }
  approved: { display: Pull request approved }
  integrated: { display: Merged, terminal: true }
transitions:
  - { id: t-triage, from: inbox, to: triaged, by: triager, outputs: [size, risk] }
  - id: t-review
    from: triaged
    to: awaiting_pr_approval
    by: reviewer
    outputs: [verdict, review_markdown]
  - id: t-approve-low-risk
    from: awaiting_pr_approval
    to: approved
    by: platform
    when: { risk: low, size: S }
  - { id: t-approve-pr, from: awaiting_pr_approval, to: approved, by: maintainers }
  - { id: t-merge, from: approved, to: integrated, by: platform }
"""


def _answers(triage: dict[str, Any]) -> tuple[Any, list[str]]:
    """The triage answers `triage`; the review approves, with no `risk` of its own."""
    played: list[str] = []

    def play(stage_input: Any) -> Any:
        step = stage_input.transition.id
        played.append(step)
        if step == "t-triage":
            return stage_result("triaged", outputs=triage)
        return stage_result(
            "reviewed", outputs={"verdict": "approve", "review_markdown": "# Review\n\nFine."}
        )

    return play, played


async def _start(setup: Fixture, temporal_env: Any) -> Any:
    from tranibor_api.db.models import Project, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.rbac import SYSTEM
    from tranibor_api.services.definitions import publish_workflow
    from tranibor_api.temporal import interpreter_id

    async with session_scope() as session:
        project = await session.get(Project, setup.project_id)
        assert project is not None
        definition = await publish_workflow(session, SYSTEM, project, LOW_RISK)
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


async def _replay_and_archive(handle: Any, name: str) -> None:
    from temporalio.worker import Replayer
    from tranibor_orchestrator.extension_parts import all_workflows

    history = await handle.fetch_history()
    await Replayer(workflows=all_workflows()).replay_workflow(history)
    if recording_history():
        target = HISTORIES / name
        target.write_text(json.dumps(json.loads(history.to_json()), indent=1) + "\n", encoding="utf-8")


async def _state_and_requests(setup: Fixture) -> tuple[str, list[str]]:
    from sqlalchemy import select
    from tranibor_api.db.models import HumanRequest, WorkItem
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        item = await session.get(WorkItem, setup.work_item_id)
        assert item is not None
        rows = await session.execute(
            select(HumanRequest.transition_id).where(HumanRequest.work_item_id == setup.work_item_id)
        )
        return item.state, [str(t) for t in rows.scalars()]


async def test_a_low_risk_small_change_is_approved_by_the_platform(
    setup: Fixture, temporal_env: Any, worker_factory: Any
) -> None:
    play, played = _answers({"risk": "low", "size": "S"})
    setup.adapters.executor.handler = play
    with temporal_env.auto_time_skipping_disabled():
        async with worker_factory():
            handle = await _start(setup, temporal_env)
            outcome = await asyncio.wait_for(handle.result(), timeout=60)
            await _replay_and_archive(handle, "wi-when-reads-the-work-item-low-risk-S101-06.json")
    assert outcome["state"] == "integrated"
    assert played == ["t-triage", "t-review"], (
        "the review ran after the triage: its answer is the last stage's"
    )
    _, requests = await _state_and_requests(setup)
    assert requests == [], "a low-risk small change asks no maintainer"


@pytest.mark.parametrize(
    "triage", [{"risk": "high", "size": "S"}, {"risk": "low", "size": "L"}, {"risk": "medium", "size": "S"}]
)
async def test_anything_else_waits_for_a_maintainer(
    setup: Fixture, temporal_env: Any, worker_factory: Any, triage: dict[str, Any]
) -> None:
    """A high risk, a large change, a medium risk: the maintainer approves."""
    play, _ = _answers(triage)
    setup.adapters.executor.handler = play
    with temporal_env.auto_time_skipping_disabled():
        async with worker_factory():
            handle = await _start(setup, temporal_env)
            for _ in range(600):
                state, requests = await _state_and_requests(setup)
                if requests:
                    break
                await asyncio.sleep(0.1)
            await handle.terminate("test over")
            if triage.get("risk") == "high":
                await _replay_and_archive(handle, "wi-when-reads-the-work-item-high-risk-S101-06.json")
    assert state == "awaiting_pr_approval"
    assert requests == ["t-approve-pr"], "the human step is the default: it waits for its maintainer"


async def test_a_step_that_declares_an_output_and_stays_silent_takes_the_default(setup: Fixture) -> None:
    """The precedence (ADR 0331 §2): a name the last stage's step declares is its answer alone. An earlier
    value of the same name never stands in for a silent agent's (ADR 0106 §3)."""
    from tranibor_core import WorkflowEngine
    from tranibor_core.dsl import parse_workflow

    engine = WorkflowEngine(parse_workflow(LOW_RISK)[0])
    assert engine.item_values_needed("awaiting_pr_approval", "t-review", {"verdict": "approve"}) == [
        "risk",
        "size",
    ]
    # Had the triage been the last stage, its own answer is what `when` reads: nothing asked of the work item.
    assert engine.item_values_needed("awaiting_pr_approval", "t-triage", None) == []


async def test_the_work_item_values_are_its_steps_single_values(setup: Fixture) -> None:
    """`work_item_values` reads the latest revision of each name a step produced, inline and single; never a
    file, a handed value, a long text, a revision altered in the database, or one of an earlier pass."""
    from tranibor_api.db.models import ArtifactRecord, Project, Run, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_contracts import artifact_digest, inline_bytes
    from tranibor_core import utcnow
    from tranibor_orchestrator.activities.interpretation import work_item_values

    async with session_scope(orgs="*") as session:
        found = await session.get(Project, setup.project_id)
        assert found is not None
        org_id = found.org_id

    def revision(name: str, version: int, content: Any, run_id: str, **extra: Any) -> ArtifactRecord:
        data = inline_bytes(content)
        return ArtifactRecord(
            org_id=org_id,
            work_item_id=setup.work_item_id,
            name=name,
            version=version,
            type="json",
            kind="inline",
            media_type="application/json",
            digest=extra.pop("digest", artifact_digest(data)),
            size=len(data),
            content=content,
            run_id=run_id,
            **extra,
        )

    async with session_scope(orgs="*") as session:
        run = Run(
            work_item_id=setup.work_item_id,
            project_id=setup.project_id,
            transition_id="t-triage",
            stage_role="triage",
            attempt=1,
            status="succeeded",
            ended_at=utcnow(),
            result={"status": "done", "summary": "triaged", "outputs": {}},
        )
        session.add(run)
        await session.flush()
        session.add_all(
            [
                revision("risk", 1, "high", run.id),
                revision("risk", 2, "low", run.id),  # the latest wins
                revision("size", 1, "S", run.id),
                revision("verdict", 1, "approve", f"person:{setup.work_item_id}"),  # handed, no step's
                revision("summary", 1, "x" * 500, run.id),  # a document, not a value
                revision("confidence", 1, 0.9, run.id, digest="sha256:" + "0" * 64),  # altered
                revision("deck", 1, None, run.id, storage_key="orgs/x/deck.pptx"),  # a file
            ]
        )
    names = ["risk", "size", "verdict", "summary", "confidence", "deck", "absent"]
    read = await work_item_values({"work_item_id": setup.work_item_id, "names": names})
    assert read == {"risk": "low", "size": "S"}

    # A new pass of the work item (C1) reads none of the pass before.
    async with session_scope(orgs="*") as session:
        item = await session.get(WorkItem, setup.work_item_id)
        assert item is not None
        item.recurred_at = utcnow() + timedelta(seconds=1)
    assert await work_item_values({"work_item_id": setup.work_item_id, "names": names}) == {}


async def test_a_restarted_interpreter_knows_which_step_answered_last(setup: Fixture) -> None:
    from tranibor_api.db.models import Run
    from tranibor_api.db.session import session_scope
    from tranibor_core import utcnow
    from tranibor_orchestrator.activities.interpretation import load_context

    async with session_scope(orgs="*") as session:
        session.add(
            Run(
                work_item_id=setup.work_item_id,
                project_id=setup.project_id,
                transition_id="t-review",
                stage_role="review",
                attempt=1,
                status="succeeded",
                ended_at=utcnow(),
                result={"status": "done", "summary": "reviewed", "outputs": {"verdict": "approve"}},
            )
        )
    context = await load_context({"project_id": setup.project_id, "work_item_id": setup.work_item_id})
    assert (context["last_stage"], context["last_outputs"]) == ("t-review", {"verdict": "approve"})
