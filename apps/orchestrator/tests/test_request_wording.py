"""An approval request is worded after the move it approves (#2401).

A work item stopped at `needs_human` showed "Approval needed to move to `abandoned`" with an Approve
button: a buyer read it as the platform asking to abandon the consultation, and the raw id of the
state showed in backquotes. The summary now names the target state by its `display`, in the
interpreter (Temporal) and in the local mode alike, and keeps the id only for an undeclared state.
"""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from tranibor_contracts import StageResult, StageStatus, Workflow
from tranibor_orchestrator.request_wording import (
    approval_payload,
    approval_summary,
    gives_up,
    question_payload,
    state_name,
    task_summary,
)
from tranibor_testkit.interpreter import scripted, start
from tranibor_testkit.interpreter import wait_state as _wait_state
from tranibor_testkit.workflows import CORE_SIMPLE, use_workflow

from .conftest import Fixture

pytestmark = pytest.mark.asyncio

FAILED = StageResult(status=StageStatus.FAILED, summary="the agent crashed", reason="agent_error")


def _core_simple() -> Workflow:
    import yaml

    return Workflow.model_validate(yaml.safe_load(CORE_SIMPLE))


async def _abandon_requests(setup: Fixture) -> list[Any]:
    from sqlalchemy import select
    from tranibor_api.db.models import HumanRequest
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        rows = await session.execute(
            select(HumanRequest).where(
                HumanRequest.work_item_id == setup.work_item_id,
                HumanRequest.transition_id == "t-abandon",
            )
        )
        return list(rows.scalars().all())


async def test_the_interpreter_asks_to_approve_the_move_by_its_display_name(
    setup: Fixture, temporal_env: Any, worker_factory: Any
) -> None:
    """Escalated to `needs_human`, the work item asks for `t-abandon` by the target's display name."""
    await use_workflow(setup)
    scripted(setup.adapters, FAILED, FAILED, FAILED)
    async with worker_factory():
        handle = await start(temporal_env, setup)
        await _wait_state(handle, "needs_human")
        # The state is set BEFORE the request is written: wait for the request, do not read it now.
        for _ in range(300):
            if await _abandon_requests(setup):
                break
            await asyncio.sleep(0.1)
        await handle.signal("control", {"action": "stop"})
        await handle.result()

    requests = await _abandon_requests(setup)
    assert len(requests) == 1, requests
    summary = requests[0].payload["summary"]
    assert summary == "Approve the move to Abandoned?"
    assert "`" not in summary and "abandoned" not in summary
    # Approve abandons the work item: the request says so, and a screen puts that gesture last.
    assert requests[0].payload["gives_up"] is True


async def test_the_local_mode_words_the_request_the_same_way(setup: Fixture) -> None:
    from tranibor_orchestrator.local import run_local

    await use_workflow(setup)
    scripted(setup.adapters, FAILED, FAILED, FAILED)
    trace = await run_local(setup.project_id, setup.work_item_id)
    assert trace.final_state == "abandoned", trace

    requests = await _abandon_requests(setup)
    assert [r.payload for r in requests] == [{"summary": "Approve the move to Abandoned?", "gives_up": True}]


async def test_a_state_is_named_by_its_display_and_by_its_id_only_when_undeclared() -> None:
    wf = _core_simple()
    abandon = next(t for t in wf.transitions if t.id == "t-abandon")
    assert approval_summary(wf, abandon) == "Approve the move to Abandoned?"
    assert task_summary(wf, abandon) == "Task before Abandoned"
    assert state_name(wf, "awaiting_spec_approval") == "Spec to approve"
    # A name the workflow does not declare (a wildcard, an older version): its id, marked as one.
    assert state_name(wf, "archived") == "`archived`"


async def test_an_approval_says_when_it_gives_up_the_work_item() -> None:
    """`gives_up`: the state `needs_human` abandons to, or a terminal state that is not a success (#2401)."""
    wf = _core_simple()
    abandon = next(t for t in wf.transitions if t.id == "t-abandon")
    assert approval_payload(wf, abandon) == {"summary": "Approve the move to Abandoned?", "gives_up": True}
    assert gives_up(wf, "abandoned")
    assert not gives_up(wf, "done"), "a terminal success is the work item's result"
    assert not gives_up(wf, "awaiting_spec_approval"), "a state the work item leaves again"
    assert not gives_up(wf, "archived"), "an undeclared state claims nothing"
    to_spec = next(t for t in wf.transitions if t.to == "awaiting_spec_approval")
    assert "gives_up" not in approval_payload(wf, to_spec)

    import yaml

    declined = yaml.safe_load(CORE_SIMPLE)
    declined["states"]["done"]["outcome"] = "declined"
    turned_down = Workflow.model_validate(declined)
    assert gives_up(turned_down, "done"), "a request turned down ends without its result"


async def test_every_question_of_a_step_is_asked_with_its_options() -> None:
    """FON-346: the triage agent asked three questions, the person was shown the first."""
    asked = [
        {"text": "Which endpoint?", "options": ["the table", "another repository"]},
        {"text": "Which consumers?"},
    ]
    result = StageResult(status=StageStatus.NEEDS_HUMAN, summary="blocked", questions=asked)

    payload = question_payload(result)

    assert payload["question"] == (
        "1. Which endpoint?\n   - the table\n   - another repository\n\n2. Which consumers?"
    )
    assert payload["options"] == []


async def test_one_question_keeps_its_options_beside_it_and_none_falls_back_to_the_summary() -> None:
    one = StageResult(
        status=StageStatus.NEEDS_HUMAN, summary="blocked", questions=[{"text": "Which?", "options": ["a"]}]
    )
    assert question_payload(one) == {"question": "Which?", "options": ["a"]}
    none = StageResult(status=StageStatus.NEEDS_HUMAN, summary="blocked")
    assert question_payload(none) == {"question": "blocked", "options": []}


async def test_a_recommended_option_reaches_the_request_with_its_reason() -> None:
    """LEARNING-49: the agent marked "(default)" inside an option's label and never said why."""
    one = StageResult(
        status=StageStatus.NEEDS_HUMAN,
        summary="blocked",
        questions=[{"text": "Which?", "options": ["a", "b"], "recommended": "b", "reason": "b is merged"}],
    )
    assert question_payload(one) == {
        "question": "Which?",
        "options": ["a", "b"],
        "recommended": "b",
        "reason": "b is merged",
    }


async def test_several_questions_mark_the_recommended_option_and_say_why() -> None:
    asked = [
        {"text": "Which file?", "options": ["x", "y"], "recommended": "y", "reason": "x does not exist"},
        {"text": "Which consumers?"},
    ]
    payload = question_payload(
        StageResult(status=StageStatus.NEEDS_HUMAN, summary="blocked", questions=asked)
    )
    assert payload["question"] == (
        "1. Which file?\n   - x\n   - y **(recommended)**\n   Why: x does not exist\n\n2. Which consumers?"
    )
