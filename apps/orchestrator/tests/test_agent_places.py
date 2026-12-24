# SPDX-License-Identifier: Apache-2.0
"""A run beyond its organisation's limit of agents at work waits; it is not refused (ADR 0379, S110-10).

A limit used to be an extension's refusal: the work item was marked dead for having come while the others
worked. The limit is now a number the extension declares, and the run waits for a place with nothing
prepared: no key, no reservation, no attempt.
"""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import Iterator
from datetime import timedelta
from typing import Any

import pytest
from sqlalchemy import func, select
from temporalio.exceptions import ApplicationError, ApplicationErrorCategory
from tranibor_contracts import EventType
from tranibor_core import utcnow
from tranibor_core.domain import aware
from tranibor_testkit.orchestrator import ON_POSTGRES

from .conftest import Fixture

pytestmark = pytest.mark.asyncio


class Organisations:
    """What an extension holds of each organisation: its limit, and whether it is suspended."""

    def __init__(self) -> None:
        self.limits: dict[str, int | None] = {}
        self.suspended: set[str] = set()


@pytest.fixture
def organisations() -> Iterator[Organisations]:
    from tranibor_core.admission import (
        AdmissionRefused,
        declare_admission,
        declare_concurrency_limit,
        reset,
    )

    held = Organisations()

    async def active(request: Any) -> None:
        if request.org in held.suspended:
            raise AdmissionRefused(f"organisation {request.org} is suspended")

    declare_admission("suspension", active)
    declare_concurrency_limit("caps", held.limits.get)
    yield held
    reset()


def _plan(setup: Fixture, item: str, attempt: int = 1) -> dict[str, Any]:
    return {
        "project_id": setup.project_id,
        "work_item_id": item,
        "transition_id": "t-implement",
        "role": "implement",
        "actor": "dev",
        "from_state": "ready",
        "to_state": "in_progress",
        "attempt": attempt,
    }


async def _prepare(setup: Fixture, item: str | None = None, attempt: int = 1) -> dict[str, Any]:
    from tranibor_orchestrator.activities import stage

    return await stage.prepare_stage(_plan(setup, item or setup.work_item_id, attempt))


async def _ask(run_id: str) -> dict[str, Any] | ApplicationError:
    """`ask_for_a_place`: its answer, or the error Temporal retries."""
    from tranibor_orchestrator.activities.agent_places import NO_PLACE_YET, ask_for_a_place

    try:
        return await ask_for_a_place({"run_id": run_id})
    except ApplicationError as error:
        assert error.type == NO_PLACE_YET and not error.non_retryable
        return error


async def _item(setup: Fixture, number: int, **values: Any) -> str:
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        item = WorkItem(
            project_id=setup.project_id,
            tracker_key=f"northwind/billing-api#{number}",
            title=f"Work item {number}",
            state="ready",
            size="M",
            risk="low",
            **values,
        )
        session.add(item)
        await session.flush()
        return str(item.id)


async def _another_project(setup: Fixture) -> Fixture:
    """A second project of the organisation, with a work item of its own."""
    from dataclasses import replace

    from tranibor_api.db.models import Project
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import ensure_defaults

    async with session_scope(orgs="*") as session:
        first = await session.get(Project, setup.project_id)
        assert first is not None
        config = {**first.config, "slug": "orders-api"}
        other = Project(org_id=first.org_id, slug="orders-api", name="Orders", status="active", config=config)
        session.add(other)
        await session.flush()
        await ensure_defaults(session, other)
        project_id = str(other.id)
    there = replace(setup, project_id=project_id, project_slug="orders-api")
    return replace(there, work_item_id=await _item(there, 200))


async def _run(run_id: str) -> Any:
    from tranibor_api.db.models import Run
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        return await session.get(Run, run_id)


async def _set_run(run_id: str, **values: Any) -> None:
    from tranibor_api.db.models import Run
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        run = await session.get(Run, run_id)
        assert run is not None
        for name, value in values.items():
            setattr(run, name, value)


async def _ends(run_id: str) -> None:
    await _set_run(run_id, status="succeeded", ended_at=utcnow())


async def _count(model: Any) -> int:
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        return int((await session.execute(select(func.count()).select_from(model))).scalar_one())


async def _at_work(setup: Fixture) -> int:
    from tranibor_api.db.models import Project
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.agent_places import agents_at_work

    async with session_scope(orgs="*") as session:
        project = await session.get(Project, setup.project_id)
        assert project is not None
        return await agents_at_work(session, project.org_id)


async def test_a_run_beyond_the_limit_waits_with_nothing_prepared(
    setup: Fixture, organisations: Organisations
) -> None:
    from tranibor_api.db.models import Event, GatewayKeyRow, WorkItem
    from tranibor_api.db.session import session_scope

    organisations.limits["northwind"] = 1
    first = await _prepare(setup)
    assert first["stage_input"], "the first agent takes the only place"
    reserved = await _count(GatewayKeyRow)
    second = await _item(setup, 2)

    answer = await _prepare(setup, second)

    assert "stage_input" not in answer and "refused" not in answer
    run = await _run(answer["run_id"])
    assert run.status == "queued" and run.attempt == 1 and run.stage_input is None
    assert run.queued_reason == "waiting for a place in its organisation (1 of 1 agents at work)"
    assert run.backend and run.model and run.stage_role == "implement", "the console says what waits"
    assert await _count(GatewayKeyRow) == reserved, "no budget is reserved while it waits"
    async with session_scope(orgs="*") as session:
        item = await session.get(WorkItem, second)
        assert item is not None and item.failure is None and item.budget_top_up_usd in (None, 0.0)
        queued = (
            await session.execute(
                select(func.count())
                .select_from(Event)
                .where(Event.type == EventType.RUN_QUEUED.value, Event.work_item_id == second)
            )
        ).scalar_one()
    assert queued == 1
    await _prepare(setup, second)  # replayed: the same row, told once
    assert (await _run(answer["run_id"])).started_at == run.started_at

    refused = await _ask(answer["run_id"])
    assert isinstance(refused, ApplicationError)
    assert refused.next_retry_delay == timedelta(seconds=15)
    assert refused.category is ApplicationErrorCategory.BENIGN, "a wait is no error of the worker"

    await _ends(first["run_id"])
    assert await _ask(answer["run_id"]) == {"place": True}
    prepared = await _prepare(setup, second)
    assert prepared["run_id"] == answer["run_id"] and prepared["stage_input"]["attempt"] == 1
    placed = await _run(answer["run_id"])
    assert placed.place_asked_at is None and placed.queued_reason is None
    assert placed.started_at == run.started_at, "its wait counts from the first time it was queued"
    assert await _count(GatewayKeyRow) == reserved + 1


async def test_without_a_limit_no_run_waits(setup: Fixture, organisations: Organisations) -> None:
    organisations.limits["another"] = 0
    assert (await _prepare(setup))["stage_input"]
    assert (await _prepare(setup, await _item(setup, 2)))["stage_input"]


@pytest.mark.parametrize(
    ("values", "counted"),
    [
        ({"status": "running"}, 1),
        ({"status": "queued"}, 1),  # prepared: its place is taken before its sandbox starts
        # Waiting itself: it holds none (long ago, or the next run would queue behind it).
        ({"status": "queued", "place_asked_at": "long ago"}, 0),
        ({"status": "running", "backend": "job"}, 0),
        ({"status": "running", "backend": "decision"}, 0),
        ({"status": "running", "executed_at": "outpost:laptop"}, 0),
        ({"status": "running", "executed_at": "platform"}, 1),
        ({"status": "succeeded"}, 0),
        # A run that asked a person something is closed by the result that asked: its sandbox sleeps.
        ({"status": "failed", "suspended_at": "now", "ended_at": "now"}, 0),
    ],
)
async def test_only_an_agent_at_work_holds_a_place(
    setup: Fixture, organisations: Organisations, values: dict[str, Any], counted: int
) -> None:
    run_id = (await _prepare(setup))["run_id"]
    at = {"now": utcnow(), "long ago": utcnow() - timedelta(hours=1)}
    await _set_run(run_id, **{name: at.get(value, value) for name, value in values.items()})
    assert await _at_work(setup) == counted
    organisations.limits["northwind"] = 1
    other = await _prepare(setup, await _item(setup, 2))
    assert ("waiting" in other) is bool(counted)


async def test_a_job_step_needs_no_place(setup: Fixture, organisations: Organisations) -> None:
    from tranibor_orchestrator.activities import stage

    organisations.limits["northwind"] = 0
    job = await stage.prepare_stage(
        {**_plan(setup, setup.work_item_id), "job": {"command": ["make", "notes"]}, "role": "job"}
    )
    assert job["stage_input"] and "waiting" not in job


async def test_the_work_item_further_along_goes_first_then_the_oldest_wait(
    setup: Fixture, organisations: Organisations
) -> None:
    """ADR 0332's order: the class of the work item, then the time the run was queued."""
    organisations.limits["northwind"] = 1
    working = (await _prepare(setup))["run_id"]
    finding = await _item(setup, 2, initiated_by="finding:f-1")
    older, newer, along = await _item(setup, 3), await _item(setup, 4), await _item(setup, 5)
    organisations.limits["northwind"] = None
    done = (await _prepare(setup, along))["run_id"]
    await _ends(done)  # a step of it already succeeded
    organisations.limits["northwind"] = 1

    waits = {}
    for minutes, (name, item, attempt) in enumerate(
        [("finding", finding, 1), ("older", older, 1), ("newer", newer, 1), ("along", along, 2)]
    ):
        waits[name] = (await _prepare(setup, item, attempt))["run_id"]
        await _set_run(waits[name], started_at=utcnow() - timedelta(minutes=30 - minutes))
    await _ends(working)

    order = []
    for _ in range(4):
        free = [name for name, run_id in waits.items() if await _ask(run_id) == {"place": True}]
        assert len(free) == 1, f"one place, one run may take it: {free}"
        order += free
        await _ends(waits.pop(free[0]))
    assert order == ["along", "older", "newer", "finding"]


async def test_a_run_that_just_came_does_not_overtake_the_line(
    setup: Fixture, organisations: Organisations
) -> None:
    organisations.limits["northwind"] = 1
    working = (await _prepare(setup))["run_id"]
    waiting = (await _prepare(setup, await _item(setup, 2)))["run_id"]
    await _ends(working)
    late = await _prepare(setup, await _item(setup, 3))
    assert late.get("waiting") == (
        "waiting for a place in its organisation (0 of 1 agents at work; 1 queued before it)"
    )
    # Its interpreter died: it has not asked for a while, and the place is not kept for it.
    await _set_run(waiting, place_asked_at=utcnow() - timedelta(minutes=11))
    assert await _ask(late["run_id"]) == {"place": True}


async def test_two_runs_admitted_at_once_do_not_both_take_the_last_place(
    setup: Fixture, organisations: Organisations, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Both look, both see the last place, both go on to prepare. One takes it; the other waits, and what it
    had reserved meanwhile is gone.

    Two projects of the organisation, whose budgets lock nothing in common: the limit is the organisation's,
    all its projects together. They meet once both saw the place. On PostgreSQL they meet again at the last
    moment, each with its reservation written and uncommitted: only the organisation's lock keeps them apart
    there (SQLite, one writer at a time, cannot hold two such transactions)."""
    from tranibor_api.db.models import GatewayKeyRow
    from tranibor_orchestrator.activities import stage
    from tranibor_orchestrator.activities.agent_places import PlaceAsked

    organisations.limits["northwind"] = 1
    both_saw_it, both_take_it = asyncio.Barrier(2), asyncio.Barrier(2)
    look, take = stage.place_or_wait, PlaceAsked.take

    async def look_then_meet(*args: Any) -> Any:
        place = await look(*args)
        await both_saw_it.wait()
        return place

    async def meet_then_take(place: PlaceAsked) -> None:
        if ON_POSTGRES:
            await both_take_it.wait()
        await take(place)

    monkeypatch.setattr(stage, "place_or_wait", look_then_meet)
    monkeypatch.setattr(PlaceAsked, "take", meet_then_take)
    projects = [setup, await _another_project(setup)]
    answers = await asyncio.wait_for(asyncio.gather(*(_prepare(project) for project in projects)), 60)

    assert sorted("waiting" in answer for answer in answers) == [False, True]
    assert await _at_work(setup) == 1
    assert await _count(GatewayKeyRow) == 1, "the loser's reservation is rolled back"
    loser = next(answer for answer in answers if "waiting" in answer)
    assert (await _run(loser["run_id"])).place_asked_at is not None


async def test_a_limit_of_zero_lowered_raised_and_removed(
    setup: Fixture, organisations: Organisations
) -> None:
    organisations.limits["northwind"] = 0
    waiting = await _prepare(setup)
    assert waiting["waiting"] == (
        "waiting for a place in its organisation (its limit of agents at work is 0: none starts until it is"
        " raised)"
    )
    assert isinstance(await _ask(waiting["run_id"]), ApplicationError)
    organisations.limits["northwind"] = 2  # raised
    assert await _ask(waiting["run_id"]) == {"place": True}
    assert (await _prepare(setup))["stage_input"]
    assert (await _prepare(setup, await _item(setup, 2)))["stage_input"]

    organisations.limits["northwind"] = 1  # lowered below the two at work: neither is stopped
    assert await _at_work(setup) == 2
    third = await _prepare(setup, await _item(setup, 3))
    assert "(2 of 1 agents at work)" in third["waiting"]
    assert (await _prepare(setup))["reused"], "a prepared run keeps its place"
    organisations.limits["northwind"] = None  # removed
    assert await _ask(third["run_id"]) == {"place": True}


async def test_a_suspended_organisation_is_refused_at_its_limit_too(
    setup: Fixture, organisations: Organisations
) -> None:
    """Refused at once, not after the wait; and a run that waited when its organisation was suspended leaves
    no row behind, as any refused stage."""
    from tranibor_api.db.models import Run

    organisations.limits["northwind"] = 0
    organisations.suspended.add("northwind")
    with pytest.raises(ApplicationError) as refusal:
        await _prepare(setup)
    assert refusal.value.type == "admission_refused" and refusal.value.non_retryable
    assert await _count(Run) == 0

    organisations.suspended.clear()
    waiting = await _prepare(setup)
    organisations.suspended.add("northwind")
    organisations.limits["northwind"] = 1
    with pytest.raises(ApplicationError, match="is suspended"):
        await _prepare(setup)
    assert await _run(waiting["run_id"]) is None


async def test_an_extension_that_still_refuses_is_still_a_refusal(setup: Fixture) -> None:
    """An extension built before the limit existed checks the number itself and refuses, as it always did."""
    from tranibor_core.admission import AdmissionRefused, declare_admission, reset

    async def full(request: Any) -> None:
        raise AdmissionRefused("already 3 run(s) in progress")

    declare_admission("caps", full)
    try:
        with pytest.raises(ApplicationError) as refusal:
            await _prepare(setup)
        assert refusal.value.type == "admission_refused" and refusal.value.non_retryable
    finally:
        reset()


async def test_a_waiting_run_whose_interpreter_died_is_closed(
    setup: Fixture, organisations: Organisations
) -> None:
    from tranibor_orchestrator.activities.interpretation import record_workflow_failure

    organisations.limits["northwind"] = 0
    waiting = await _prepare(setup)
    await record_workflow_failure(
        {"project_id": setup.project_id, "work_item_id": setup.work_item_id, "message": "killed"}
    )
    run = await _run(waiting["run_id"])
    assert run.status == "failed" and run.ended_at is not None and run.queued_reason is None
    assert await _ask(waiting["run_id"]) == {"ended": True}
    assert await _prepare(setup) == {"run_id": waiting["run_id"], "ended": True}


async def test_the_class_of_many_work_items_is_the_class_of_each(setup: Fixture) -> None:
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.admission_facts import admission_classes
    from tranibor_core.admission_order import AdmissionClass

    finding = await _item(setup, 2, initiated_by="finding:f-1")
    along = await _item(setup, 3)
    await _ends((await _prepare(setup, along))["run_id"])
    async with session_scope(orgs="*") as session:
        assert await admission_classes(session, [setup.work_item_id, finding, along]) == {
            setup.work_item_id: AdmissionClass.OTHER,
            finding: AdmissionClass.FINDING,
            along: AdmissionClass.FURTHER_ALONG,
        }
        assert await admission_classes(session, []) == {}


async def test_the_wait_counts_in_the_oldest_wait(setup: Fixture, organisations: Organisations) -> None:
    organisations.limits["northwind"] = 0
    run_id = (await _prepare(setup))["run_id"]
    since = utcnow() - timedelta(hours=1)
    await _set_run(run_id, started_at=since)
    organisations.limits["northwind"] = 1
    with contextlib.suppress(ApplicationError):
        await _prepare(setup)
    assert aware((await _run(run_id)).started_at) == since
