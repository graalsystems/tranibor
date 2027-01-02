"""`fresh_context: true` means a fresh context; a step that is not fresh is told what changed (ADR
TRANIBOR-18).

`with_previous_run` reads the step's earlier runs from the database. A fresh step gets no former outputs and
no commit, only the verdicts of a guarantee that refused its last run; any other step gets
`changed_inputs`, the declared inputs whose digest differs from the one its previous run stored.
"""

from __future__ import annotations

import datetime as dt
from types import SimpleNamespace
from typing import Any

import pytest
from tranibor_core import utcnow

from .conftest import Fixture

pytestmark = pytest.mark.asyncio

HEAD = "c0ffee0000000000000000000000000000000001"
DONE = {
    "status": "done",
    "outputs": {"verdict": "request_changes", "review_markdown": "Name the null case."},
    "artifacts": {"reports": {"end_commit": HEAD}},
}


def _plan(*, fresh: bool, transition: str = "t-review", actor: str = "reviewer") -> Any:
    return SimpleNamespace(transition_id=transition, actor=actor, fresh_context=fresh)


async def _earlier(
    setup: Fixture,
    run_id: str,
    *,
    transition: str = "t-review",
    actor: str = "reviewer",
    result: dict[str, Any] | None = DONE,
    digests: dict[str, str] | None = None,
    refused: bool = False,
    created_at: dt.datetime | None = None,
    ended_at: dt.datetime | None = None,
) -> None:
    from tranibor_api.db.models import Run, RunEvent
    from tranibor_api.db.session import session_scope
    from tranibor_core.run_journal import GATE_OUTCOME

    now = utcnow()
    async with session_scope() as session:
        session.add(
            Run(
                id=run_id,
                work_item_id=setup.work_item_id,
                project_id=setup.project_id,
                stage_role="review",
                transition_id=transition,
                actor=actor,
                model="platform/standard",
                status="done",
                attempt=1,
                created_at=created_at or now,
                ended_at=ended_at or now,
                result=result,
                stage_input={} if digests is None else {"input_digests": digests},
                tokens={},
            )
        )
        await session.flush()
        if refused:
            session.add(
                RunEvent(
                    run_id=run_id,
                    seq=1,
                    type=GATE_OUTCOME,
                    payload={"name": "diff_size_max", "passed": False, "detail": "too big"},
                    ts=now,
                )
            )


async def _previous(
    setup: Fixture,
    plan: Any,
    digests: dict[str, str] | None = None,
    recurred_at: dt.datetime | None = None,
) -> tuple[Any, Any]:
    from tranibor_api.db.models import Run
    from tranibor_api.db.session import session_scope
    from tranibor_contracts.delivery import StageDelivery
    from tranibor_orchestrator.activities.previous_run import with_previous_run
    from tranibor_orchestrator.activities.stage_context import held_inputs  # noqa: F401 - the import is the guard

    item = SimpleNamespace(id=setup.work_item_id, recurred_at=recurred_at)
    async with session_scope() as session:
        return await with_previous_run(session, Run, item, "run-now", plan, StageDelivery(), digests)


async def test_a_fresh_step_gets_no_outputs_and_no_head_from_its_run_on_the_same_transition(
    setup: Fixture,
) -> None:
    await _earlier(setup, "r-1")
    earlier, delivery = await _previous(setup, _plan(fresh=True))
    assert earlier is None, "a fresh step with no refusal has no previous run at all (criterion 4)"
    assert delivery.previous_run_head is None


async def test_a_fresh_step_gets_nothing_from_the_same_actor_on_another_transition(setup: Fixture) -> None:
    await _earlier(setup, "r-1", transition="t-other")
    earlier, delivery = await _previous(setup, _plan(fresh=True))
    assert earlier is None and delivery.previous_run_head is None


async def test_a_fresh_step_refused_by_a_guarantee_keeps_the_verdicts_and_nothing_else(
    setup: Fixture,
) -> None:
    await _earlier(setup, "r-1", refused=True)
    earlier, delivery = await _previous(setup, _plan(fresh=True))
    assert earlier is not None
    assert earlier.outputs == {} and delivery.previous_run_head is None
    assert [(f.name, f.detail) for f in earlier.gate_failures] == [("diff_size_max", "too big")]


async def test_a_step_that_is_not_fresh_keeps_its_outputs_and_its_head(setup: Fixture) -> None:
    await _earlier(setup, "r-1")
    earlier, delivery = await _previous(setup, _plan(fresh=False))
    assert earlier is not None and earlier.outputs["verdict"] == "request_changes"
    assert delivery.previous_run_head == HEAD
    assert earlier.changed_inputs == []


async def test_a_run_older_than_the_recurrence_is_ignored_whatever_the_step(setup: Fixture) -> None:
    old = utcnow() - dt.timedelta(days=2)
    await _earlier(setup, "r-1", created_at=old, ended_at=old)
    for fresh in (True, False):
        earlier, delivery = await _previous(
            setup, _plan(fresh=fresh), recurred_at=utcnow() - dt.timedelta(days=1)
        )
        assert earlier is None and delivery.previous_run_head is None


async def test_a_done_run_with_no_outputs_gives_a_non_fresh_step_an_empty_previous_run(
    setup: Fixture,
) -> None:
    await _earlier(setup, "r-1", result={"status": "done"})
    earlier, delivery = await _previous(setup, _plan(fresh=False))
    assert earlier is not None and earlier.outputs == {} and delivery.previous_run_head is None


async def test_a_rewritten_input_is_listed_as_changed_and_an_identical_one_is_not(setup: Fixture) -> None:
    await _earlier(setup, "r-1", digests={"spec_markdown": "old", "plan_markdown": "same"})
    earlier, _ = await _previous(setup, _plan(fresh=False), {"spec_markdown": "new", "plan_markdown": "same"})
    assert earlier is not None and earlier.changed_inputs == ["spec_markdown"]


async def test_nothing_is_claimed_when_the_previous_run_recorded_no_digests(setup: Fixture) -> None:
    await _earlier(setup, "r-1", digests=None)
    earlier, _ = await _previous(setup, _plan(fresh=False), {"spec_markdown": "new"})
    assert earlier is not None and earlier.changed_inputs == []


async def test_an_input_the_previous_run_on_another_transition_did_not_hold_is_changed(
    setup: Fixture,
) -> None:
    await _earlier(setup, "r-1", transition="t-other", digests={"plan_markdown": "same"})
    earlier, _ = await _previous(
        setup, _plan(fresh=False), {"plan_markdown": "same", "spec_markdown": "same"}
    )
    assert earlier is not None and earlier.changed_inputs == ["spec_markdown"]


async def test_a_fresh_step_is_never_told_of_changed_inputs(setup: Fixture) -> None:
    await _earlier(setup, "r-1", refused=True, digests={"spec_markdown": "old"})
    earlier, _ = await _previous(setup, _plan(fresh=True), {"spec_markdown": "new"})
    assert earlier is not None and earlier.changed_inputs == []


async def test_the_digests_of_the_declared_inputs_are_of_their_documents() -> None:
    from tranibor_orchestrator.activities.previous_run import ABSENT_DIGEST, input_digests

    docs = {"spec_markdown": {"text": "a"}, "plan_markdown": {"text": "b"}}
    first = input_digests(["spec_markdown", "plan_markdown", "merge_conflict"], docs)
    assert first["merge_conflict"] == ABSENT_DIGEST
    assert first["spec_markdown"] != first["plan_markdown"]
    assert input_digests(["spec_markdown"], {"spec_markdown": {"text": "a"}}) == {
        "spec_markdown": first["spec_markdown"]
    }
    assert input_digests(["spec_markdown"], {"spec_markdown": {"text": "a "}}) != {
        "spec_markdown": first["spec_markdown"]
    }


async def _prepare(setup: Fixture, *, spec: str, fresh: bool, attempt: int = 1) -> dict[str, Any]:
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_orchestrator.activities.stage import prepare_stage

    async with session_scope(orgs="*") as session:
        item = await session.get(WorkItem, setup.work_item_id)
        assert item is not None
        item.documents = {"spec_markdown": spec}
    return await prepare_stage(
        {
            "project_id": setup.project_id,
            "work_item_id": setup.work_item_id,
            "transition_id": "t-review",
            "role": "review",
            "from_state": "documented",
            "to_state": "reviewed",
            "actor": "reviewer",
            "attempt": attempt,
            "inputs": ["spec_markdown"],
            "fresh_context": fresh,
        }
    )


async def test_prepare_stage_stores_the_digests_and_tells_a_second_pass_what_changed(setup: Fixture) -> None:
    """The stored input keeps the digests and still validates as a stage input; what is returned and sent to a
    runner carries none; a spec rewritten between two passes is named by the second."""
    from tranibor_api.db.models import Run
    from tranibor_api.db.session import session_scope
    from tranibor_contracts import StageInput

    first = await _prepare(setup, spec="v1", fresh=False)
    assert "input_digests" not in first["stage_input"]
    async with session_scope(orgs="*") as session:
        row = await session.get(Run, first["run_id"])
        assert row is not None
        assert set(row.stage_input["input_digests"]) == {"spec_markdown"}
        assert StageInput.model_validate(row.stage_input).input_digests is not None
        assert "input_digests" not in StageInput.model_validate(row.stage_input).model_dump(mode="json")
        row.status, row.result, row.ended_at = "done", {**DONE, "summary": "reviewed"}, utcnow()
    same = await _prepare(setup, spec="v1", fresh=False, attempt=2)
    assert "previous_run" in same["stage_input"]
    assert "changed_inputs" not in same["stage_input"]["previous_run"], "an identical input is not listed"
    rewritten = await _prepare(setup, spec="v2", fresh=False, attempt=3)
    assert rewritten["stage_input"]["previous_run"]["changed_inputs"] == ["spec_markdown"]


async def test_a_fresh_step_keeps_the_feedback_a_person_gave_and_gets_no_former_conclusion(
    setup: Fixture,
) -> None:
    """A fresh step declaring `human_feedback` still reads it (a document), with no previous run."""
    from tranibor_api.db.models import Run, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_orchestrator.activities.stage import prepare_stage

    feedback = {"text": "Refused: the null case is missing."}
    payload = {
        "project_id": setup.project_id,
        "work_item_id": setup.work_item_id,
        "transition_id": "t-review",
        "role": "review",
        "from_state": "documented",
        "to_state": "reviewed",
        "actor": "reviewer",
        "inputs": ["human_feedback"],
        "fresh_context": True,
    }
    async with session_scope(orgs="*") as session:
        item = await session.get(WorkItem, setup.work_item_id)
        assert item is not None
        item.documents = {"human_feedback": feedback}
    first = await prepare_stage({**payload, "attempt": 1})
    async with session_scope(orgs="*") as session:
        row = await session.get(Run, first["run_id"])
        assert row is not None
        row.status, row.result, row.ended_at = "done", {**DONE, "summary": "reviewed"}, utcnow()
    second = await prepare_stage({**payload, "attempt": 2})
    stage_input = second["stage_input"]
    assert "human_feedback" in stage_input["transition"]["inputs"]
    assert "previous_run" not in stage_input
    assert "previous_run_head" not in (stage_input.get("delivery") or {})
