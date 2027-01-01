"""Two steps from one state run at the same time (S101-05, ADR 0330).

The code review and the security review of a change are independent: a workflow's `parallel:` group starts
them together from `documented`, and the work item moves to `secured` once both passed. Real interpreter,
fakes, Temporal's test server; the histories replay and are archived for the next changes.

Each test fails without the feature: run one after the other, the first review waits for a second start that
never comes (`both_started` stays unset), the work item moves on the first approval, and a security review
that asked for changes is never run because the first step already took the work item to `secured`.
"""

from __future__ import annotations

import asyncio
import json
import pathlib
from collections.abc import Callable
from typing import Any

import pytest

from .conftest import Fixture, recording_history, stage_result

pytestmark = pytest.mark.asyncio

HISTORIES = pathlib.Path(__file__).resolve().parents[3] / "tests" / "replay" / "histories"

REVIEW = "t-review"
SECURITY = "t-security-review"
ADDRESS = "t-address-review"

SIDE_BY_SIDE = f"""apiVersion: tranibor/v1
kind: Workflow
metadata: {{ name: reviews-side-by-side, version: 1 }}
initial: inbox
actors:
  platform: {{ type: system }}
  reviewer: {{ type: agent, role: review, model: "profile:standard" }}
  security_reviewer: {{ type: agent, role: review, model: "profile:standard" }}
  responder: {{ type: agent, role: implement, model: "profile:standard" }}
  lead: {{ type: human, group: maintainers, sla_hours: 8 }}
states:
  inbox: {{ display: To do }}
  documented: {{ display: Documented }}
  secured: {{ display: Reviewed and secured, terminal: true }}
  addressing_review: {{ display: Addressing the review }}
  needs_human: {{ display: Needs a human, kind: wait }}
  abandoned: {{ display: Abandoned, terminal: true }}
transitions:
  - {{ id: t-start, from: inbox, to: documented, by: platform }}
  - id: {REVIEW}
    from: documented
    to: secured
    by: reviewer
    outputs: [review_markdown, verdict]
    gates: [{{ name: outputs_in, params: {{ values: {{ verdict: [approve] }} }} }}]
    on_changes_requested: {{ to: addressing_review, max_attempts: 2, escalate_to: needs_human }}
  - id: {SECURITY}
    from: documented
    to: secured
    by: security_reviewer
    outputs: [security_review_markdown, security_verdict]
    gates: [{{ name: outputs_in, params: {{ values: {{ security_verdict: [approve] }} }} }}]
    on_changes_requested: {{ to: addressing_review, max_attempts: 2, escalate_to: needs_human }}
  - id: {ADDRESS}
    from: addressing_review
    to: documented
    by: responder
    inputs: [review_markdown, security_review_markdown]
    on_fail: {{ to: addressing_review, max_attempts: 2, escalate_to: needs_human }}
  - {{ id: t-abandon, from: needs_human, to: abandoned, by: lead }}
parallel:
  - {{ from: documented, steps: [{REVIEW}, {SECURITY}], join: secured }}
defaults:
  from_any_agent_state: {{ on_question: needs_human }}
  needs_human: {{ on_answer: resume, on_abandon: abandoned }}
"""


def review(verdict: str = "approve") -> Any:
    return stage_result(
        "code reviewed", outputs={"review_markdown": "## Review\n\nFine.", "verdict": verdict}
    )


def security_review(verdict: str = "approve") -> Any:
    return stage_result(
        "security reviewed",
        outputs={"security_review_markdown": "## Security\n\nNo finding.", "security_verdict": verdict},
    )


class Reviewers:
    """The fake executor's handler: each step's answer, and when each run starts and ends.

    `both_started` is set once a run of each review has started: a review waits for it (bounded), so two
    reviews that run one after the other show as `alone`. `hold` keeps the security review running until the
    test releases it."""

    def __init__(self, answers: dict[str, list[Callable[[], Any]]], *, hold_security: bool = False) -> None:
        self.answers = {key: list(values) for key, values in answers.items()}
        self.events: list[tuple[str, str]] = []
        self.both_started = asyncio.Event()
        self.alone: list[str] = []
        self.hold = asyncio.Event()
        if not hold_security:
            self.hold.set()

    async def __call__(self, stage_input: Any) -> Any:
        step = str(stage_input.transition.id)
        self.events.append(("start", step))
        started = {s for kind, s in self.events if kind == "start"}
        if {REVIEW, SECURITY} <= started:
            self.both_started.set()
        if step in (REVIEW, SECURITY):
            try:
                await asyncio.wait_for(self.both_started.wait(), timeout=15)
            except TimeoutError:
                self.alone.append(step)
        if step == SECURITY:
            await self.hold.wait()
        self.events.append(("end", step))
        answer = self.answers[step].pop(0)
        return answer()

    def runs_of(self, step: str) -> int:
        return sum(1 for kind, s in self.events if kind == "start" and s == step)


async def _start(setup: Fixture, temporal_env: Any) -> Any:
    from tranibor_api.db.models import Project, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.rbac import SYSTEM
    from tranibor_api.services.definitions import publish_workflow
    from tranibor_api.temporal import interpreter_id

    async with session_scope() as session:
        project = await session.get(Project, setup.project_id)
        assert project is not None
        definition = await publish_workflow(session, SYSTEM, project, SIDE_BY_SIDE)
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


async def _item_state(setup: Fixture) -> str:
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        item = await session.get(WorkItem, setup.work_item_id)
        assert item is not None
        return str(item.state)


async def _ended_runs(setup: Fixture, step: str) -> int:
    from sqlalchemy import func, select
    from tranibor_api.db.models import Run
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        count = await session.scalar(
            select(func.count())
            .select_from(Run)
            .where(
                Run.work_item_id == setup.work_item_id, Run.transition_id == step, Run.ended_at.is_not(None)
            )
        )
        return int(count or 0)


async def test_both_reviews_start_before_either_ends_and_the_work_item_moves_once_both_passed(
    setup: Fixture, temporal_env: Any, worker_factory: Any
) -> None:
    reviewers = Reviewers({REVIEW: [review], SECURITY: [security_review]})
    setup.adapters.executor.handler = reviewers
    with temporal_env.auto_time_skipping_disabled():
        async with worker_factory():
            handle = await _start(setup, temporal_env)
            outcome = await asyncio.wait_for(handle.result(), timeout=90)
            await _replay_and_archive(handle, "wi-parallel-steps-join-S101-05.json")
    assert outcome["state"] == "secured"
    assert reviewers.alone == [], "each review waited for the other to start: they ran one after the other"
    starts = [i for i, (kind, _) in enumerate(reviewers.events) if kind == "start"]
    ends = [i for i, (kind, _) in enumerate(reviewers.events) if kind == "end"]
    assert max(starts) < min(ends), f"a review ended before the other started: {reviewers.events}"
    assert reviewers.runs_of(REVIEW) == reviewers.runs_of(SECURITY) == 1


async def test_the_join_waits_for_the_slower_review(
    setup: Fixture, temporal_env: Any, worker_factory: Any
) -> None:
    reviewers = Reviewers({REVIEW: [review], SECURITY: [security_review]}, hold_security=True)
    setup.adapters.executor.handler = reviewers
    with temporal_env.auto_time_skipping_disabled():
        async with worker_factory():
            handle = await _start(setup, temporal_env)
            for _ in range(600):
                if await _ended_runs(setup, REVIEW) == 1:
                    break
                await asyncio.sleep(0.1)
            assert await _ended_runs(setup, REVIEW) == 1, "the code review never ended"
            await asyncio.sleep(
                1.0
            )  # time for a wrong interpreter to move the work item on the first approval
            assert await _item_state(setup) == "documented", "the work item moved before the security review"
            assert await _ended_runs(setup, SECURITY) == 0
            reviewers.hold.set()
            outcome = await asyncio.wait_for(handle.result(), timeout=90)
    assert outcome["state"] == "secured"
    assert await _ended_runs(setup, SECURITY) == 1


async def test_a_security_review_that_asks_for_changes_sends_the_work_item_to_be_fixed_then_both_run_again(
    setup: Fixture, temporal_env: Any, worker_factory: Any
) -> None:
    """The code review approves, the security review asks for changes: the code review is let finish, the work
    item follows the security review's `on_changes_requested`, and once fixed both reviews run again."""
    reviewers = Reviewers(
        {
            REVIEW: [review, review],
            SECURITY: [lambda: security_review("request_changes"), security_review],
            ADDRESS: [lambda: stage_result("fixed")],
        }
    )
    setup.adapters.executor.handler = reviewers
    with temporal_env.auto_time_skipping_disabled():
        async with worker_factory():
            handle = await _start(setup, temporal_env)
            outcome = await asyncio.wait_for(handle.result(), timeout=120)
            await _replay_and_archive(handle, "wi-parallel-steps-changes-requested-S101-05.json")
    assert outcome["state"] == "secured"
    assert setup.adapters.executor.cancelled == [], "the code review was let finish, not cancelled"
    assert [s for kind, s in reviewers.events if kind == "end"].count(ADDRESS) == 1
    assert reviewers.runs_of(REVIEW) == 2, "the fix is reviewed again: both reviews run in each round"
    assert reviewers.runs_of(SECURITY) == 2
    assert reviewers.alone == []
    fixed_at = reviewers.events.index(("start", ADDRESS))
    assert ("end", REVIEW) in reviewers.events[:fixed_at], "the code review finished before the fix started"


async def test_the_first_step_that_did_not_pass_decides_and_the_other_s_question_is_closed(
    setup: Fixture, temporal_env: Any, worker_factory: Any
) -> None:
    """The code review asks for changes while the security review asks a person a question: the code review,
    first in the group's order, sends the work item to be fixed, and the question nobody would read is closed
    as superseded instead of waiting in an inbox. Once fixed, both reviews run again and pass."""
    from sqlalchemy import select
    from tranibor_api.db.models import HumanRequest
    from tranibor_api.db.session import session_scope
    from tranibor_contracts import Question, StageStatus

    def asks() -> Any:
        return stage_result(
            "which threat model?",
            status=StageStatus.NEEDS_HUMAN,
            questions=[Question(text="Is the billing export public?")],
        )

    reviewers = Reviewers(
        {
            REVIEW: [lambda: review("request_changes"), review],
            SECURITY: [asks, security_review],
            ADDRESS: [lambda: stage_result("fixed")],
        }
    )
    setup.adapters.executor.handler = reviewers
    with temporal_env.auto_time_skipping_disabled():
        async with worker_factory():
            handle = await _start(setup, temporal_env)
            outcome = await asyncio.wait_for(handle.result(), timeout=120)
    assert outcome["state"] == "secured"
    assert reviewers.events.index(("start", ADDRESS)) > reviewers.events.index(("end", SECURITY))
    async with session_scope() as session:
        requests = (
            (
                await session.execute(
                    select(HumanRequest).where(HumanRequest.work_item_id == setup.work_item_id)
                )
            )
            .scalars()
            .all()
        )
    questions = [r for r in requests if r.transition_id == SECURITY]
    assert len(questions) == 1, [(r.transition_id, r.kind) for r in requests]
    assert questions[0].decided_at is not None, "the security review's question still waits for an answer"
    assert "t-review" in str((questions[0].decision or {}).get("superseded"))
