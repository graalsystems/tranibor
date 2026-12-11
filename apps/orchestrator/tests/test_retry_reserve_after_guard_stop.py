"""A stage stopped by the runner's guard with its checks green is retried on a reserve, not on the remainder
of the work item's budget (#1922, ADR 0287)."""

from __future__ import annotations

import json
from typing import Any

import pytest
from sqlalchemy import select

from .conftest import Fixture
from .test_budget_reservation import _engine, _plan, leave_on_ticket, spend

pytestmark = pytest.mark.asyncio

GREEN: dict[str, Any] = {
    "facts": {
        "tests_run": 411,
        "tests_failed": 0,
        "tests_passed": True,
        "lint": "ok",
        "diff_files": 6,
        "diff_lines": 132,
    },
    "measured": [
        "facts.tests_run",
        "facts.tests_failed",
        "facts.tests_passed",
        "facts.lint",
        "facts.diff_files",
        "facts.diff_lines",
    ],
}


async def _stopped_attempt(
    setup: Fixture, *, reason: str = "loop", evidence: dict[str, Any] | None = None, cost: float = 0.0
) -> str:
    """The first attempt of `refine`: stopped by the guard, with a recorded result and what it cost."""
    from tranibor_api.db.models import CostLedger, Run
    from tranibor_api.db.session import session_scope
    from tranibor_core import utcnow

    run_id = f"{setup.work_item_id}-t-refine-1"
    result = {
        "status": "failed",
        "reason": reason,
        "summary": f"stopped by the runner: {reason}",
        "evidence": evidence if evidence is not None else GREEN,
    }
    async with session_scope() as session:
        session.add(
            Run(
                id=run_id,
                work_item_id=setup.work_item_id,
                project_id=setup.project_id,
                stage_role="refine",
                status="failed",
                result=result,
            )
        )
        await session.flush()
        if cost:
            session.add(
                CostLedger(
                    project_id=setup.project_id,
                    work_item_id=setup.work_item_id,
                    run_id=run_id,
                    kind="model",
                    cost_usd=cost,
                    ts=utcnow(),
                )
            )
    return run_id


async def _stage_usd(setup: Fixture) -> float:
    return float((await _engine(setup)).stage_usd("refine", "M"))


async def _events(setup: Fixture) -> list[dict[str, Any]]:
    from tranibor_api.db.models import Event
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        rows = (
            await session.execute(select(Event).where(Event.work_item_id == setup.work_item_id))
        ).scalars()
        return [dict(row.payload) for row in rows if row.payload.get("reason") == "retry_reserve"]


async def test_the_retry_gets_the_reserve_not_the_remainder(setup: Fixture) -> None:
    from tranibor_orchestrator.activities.stage import prepare_stage

    stage = await _stage_usd(setup)
    await leave_on_ticket(setup, 0.69)  # FON-319: `Max budget: 0.694`
    await _stopped_attempt(setup, cost=0.3)
    prepared = await prepare_stage(_plan(setup, attempt=2))
    assert "refused" not in prepared
    assert prepared["stage_input"]["budget"]["usd"] == pytest.approx(min(stage, 5.0))
    assert prepared["stage_input"]["budget"]["usd"] > 0.69
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        item = await session.get(WorkItem, setup.work_item_id)
        assert item is not None
        assert item.budget_top_up_usd == pytest.approx(min(stage, 5.0) - 0.39), "the budget lacked this much"


async def test_a_retry_without_a_guard_stop_keeps_the_remainder(setup: Fixture) -> None:
    from tranibor_orchestrator.activities.stage import prepare_stage

    await leave_on_ticket(setup, 0.69)
    await _stopped_attempt(setup, reason="tests_failed")
    prepared = await prepare_stage(_plan(setup, attempt=2))
    assert prepared["stage_input"]["budget"]["usd"] == pytest.approx(0.69)
    assert not await _events(setup)


@pytest.mark.parametrize(
    "broken",
    [
        {"facts": {**GREEN["facts"], "tests_failed": 2}, "measured": GREEN["measured"]},
        {"facts": {**GREEN["facts"], "lint": "failed"}, "measured": GREEN["measured"]},
        {"facts": {**GREEN["facts"], "diff_lines": 0}, "measured": GREEN["measured"]},
        {"facts": {**GREEN["facts"], "tests_run": 0}, "measured": GREEN["measured"]},
        {"facts": GREEN["facts"], "measured": []},  # the agent's word, not measured
    ],
)
async def test_evidence_that_is_not_green_gets_no_reserve(setup: Fixture, broken: dict[str, Any]) -> None:
    from tranibor_orchestrator.activities.stage import prepare_stage

    await leave_on_ticket(setup, 0.69)
    await _stopped_attempt(setup, evidence=broken)
    prepared = await prepare_stage(_plan(setup, attempt=2))
    assert prepared["stage_input"]["budget"]["usd"] == pytest.approx(0.69)


async def test_max_turns_is_a_guard_stop_too(setup: Fixture) -> None:
    from tranibor_orchestrator.activities.stage import prepare_stage

    await leave_on_ticket(setup, 0.69)
    await _stopped_attempt(setup, reason="max_turns")
    prepared = await prepare_stage(_plan(setup, attempt=2))
    assert prepared["stage_input"]["budget"]["usd"] > 0.69


async def test_the_journal_and_the_stopped_attempt_name_spent_left_and_reserved(setup: Fixture) -> None:
    from tranibor_api.db.models import Run
    from tranibor_api.db.session import session_scope
    from tranibor_orchestrator.activities.stage import prepare_stage

    await leave_on_ticket(setup, 0.99)
    run_id = await _stopped_attempt(setup, cost=0.3)  # 0.69 $ are left once it is counted
    await prepare_stage(_plan(setup, attempt=2))
    [event] = await _events(setup)
    assert event["granted"] is True
    assert event["spent_usd"] == pytest.approx(0.3)
    assert event["left_usd"] == pytest.approx(0.69)
    assert event["reserved_usd"] == pytest.approx(min(await _stage_usd(setup), 5.0))
    assert event["previous_run"] == run_id
    async with session_scope() as session:
        run = await session.get(Run, run_id)
        assert run is not None and run.result is not None
        summary = run.result["summary"]
    assert "spent 0.30 $" in summary and "0.69 $ left" in summary and "reserved for the retry" in summary


async def test_the_reserve_is_bounded_by_its_cap(setup: Fixture, monkeypatch: pytest.MonkeyPatch) -> None:
    from tranibor_orchestrator.activities.stage import prepare_stage
    from tranibor_orchestrator.config import get_settings

    monkeypatch.setattr(get_settings(), "guard_retry_reserve_max_usd", 0.25)
    await leave_on_ticket(setup, 0.05)
    await _stopped_attempt(setup)
    prepared = await prepare_stage(_plan(setup, attempt=2))
    assert prepared["stage_input"]["budget"]["usd"] == pytest.approx(0.25)


async def test_only_one_reserve_per_stage(setup: Fixture) -> None:
    """A retry stopped again on green evidence does not buy a third attempt with new money."""
    from tranibor_api.db.models import Run
    from tranibor_api.db.session import session_scope
    from tranibor_orchestrator.activities.stage import prepare_stage

    await leave_on_ticket(setup, 0.05)
    await _stopped_attempt(setup)
    assert "refused" not in await prepare_stage(_plan(setup, attempt=2))
    async with session_scope() as session:
        second = await session.get(Run, f"{setup.work_item_id}-t-refine-2")
        assert second is not None
        second.status = "failed"
        second.result = {"status": "failed", "reason": "loop", "summary": "again", "evidence": GREEN}
    await spend(setup, 50.0)  # the second attempt spent what it was given, and more
    third = await prepare_stage(_plan(setup, attempt=3))
    assert third["refused"]["reason"] == "budget", "no second reserve: a person decides"
    assert len(await _events(setup)) == 1


async def test_a_hard_cap_that_denies_the_reserve_fails_the_item_in_plain_words(setup: Fixture) -> None:
    from tranibor_api.db.models import PolicyDef, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_orchestrator.activities.stage import prepare_stage

    async with session_scope() as session:
        row = (
            await session.execute(
                select(PolicyDef).where(PolicyDef.project_id == setup.project_id, PolicyDef.is_active)
            )
        ).scalar_one()
        doc = json.loads(json.dumps(row.json_doc))
        doc.setdefault("budgets", {})["daily_project_usd"] = 1.0
        row.json_doc = doc
    await spend(setup, 0.9, work_item=False)  # the project's day has 0.10 $ left
    await leave_on_ticket(setup, 0.35)
    await _stopped_attempt(setup, cost=0.3)
    prepared = await prepare_stage(_plan(setup, attempt=2))
    refused = prepared["refused"]
    assert refused["reason"] == "budget"
    assert "stopped by the runner (loop)" in refused["detail"]
    assert "cannot be given it" in refused["detail"] and "project_day" in refused["detail"]
    assert "Max budget" not in refused["detail"]
    [event] = await _events(setup)
    assert event["granted"] is False and event["top_up_usd"] == 0
    async with session_scope() as session:
        item = await session.get(WorkItem, setup.work_item_id)
        assert item is not None and not item.budget_top_up_usd, (
            "no money granted for a run that did not start"
        )
