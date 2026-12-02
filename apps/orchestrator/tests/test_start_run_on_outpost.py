"""S89-17 (ADR 0240 §4, §6): a run on its work owner's runner is offered, waits under that person's name, and
is minted nothing when it starts.

The outpost executor declares `claim`: the run token is the door's, minted when one of the owner's machines
claims the offer (S89-16), so `start_run` mints none and none crosses a Temporal payload. The offer waits in
the platform's queue: at the queue bound (`QUEUE_MAX_MINUTES`, or the run's `queue_timeout_minutes`) the
orchestrator withdraws it and closes the run `queue_timeout`, as any queued run, and an offer that expired by
its own bound first closes the run the same way.

These run the real port (`DatabaseRunOffers`, over `services.outpost_runs`) on the suite's database."""

from __future__ import annotations

import asyncio
import json
import re
from dataclasses import replace
from datetime import timedelta
from typing import Any

import pytest
from sqlalchemy import select

from .conftest import Fixture
from .kits.personal_runner import OWNER
from .kits.personal_runner import ada_s_space_and_runner as _ada_s_space_and_runner

pytestmark = pytest.mark.asyncio

#: A token of the platform, whatever its claims: a JWS whose header is base64url JSON.
JWT_SHAPE = re.compile(r"eyJ[A-Za-z0-9_-]*\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+")


async def _prepared(setup: Fixture) -> dict[str, Any]:
    from tranibor_orchestrator.activities import stage as activities

    return await activities.prepare_stage(
        {
            "project_id": setup.project_id,
            "work_item_id": setup.work_item_id,
            "transition_id": "t-implement",
            "role": "implement",
            "actor": "dev",
            "from_state": "ready",
            "to_state": "in_progress",
            "attempt": 1,
        }
    )


async def _started_on_the_runner(
    setup: Fixture, monkeypatch: pytest.MonkeyPatch, executor: Any = None, **payload: Any
) -> tuple[str, dict[str, Any], list[str]]:
    """Start a run of Ada's space on the outpost executor over the real port (or on `executor`, which holds
    it). Returns the run's id, what `start_run` returned to the workflow, and the run ids a run token was
    minted for."""
    from tranibor_adapters.executor.outpost_runs import OutpostRunExecutor
    from tranibor_api.services.outpost_run_offers import DatabaseRunOffers
    from tranibor_orchestrator.activities import execution
    from tranibor_orchestrator.activities import stage as activities

    minted: list[str] = []

    def mint_run_token(run_id: str, **_: Any) -> str:
        minted.append(run_id)
        return "eyJhbGciOiJFUzI1NiJ9.eyJzdWIiOiJydW4ifQ.c2lnbmF0dXJl"

    monkeypatch.setattr(execution, "mint_run_token", mint_run_token)
    setup.adapters.executor = executor or OutpostRunExecutor(DatabaseRunOffers())
    plan = await _prepared(setup)
    run_id = str(plan["run_id"])
    started = await activities.start_run(
        {
            "project_id": setup.project_id,
            "work_item_id": setup.work_item_id,
            "run_id": run_id,
            "stage_input": plan["stage_input"],
            **payload,
        }
    )
    return run_id, started, minted


async def _offer(run_id: str) -> Any:
    """The run's offer, read as the platform under its outpost's name, which the executor's reference keeps:
    on PostgreSQL a session that names no outpost sees no offer. Never changed here: what an offer names is
    written once (`outpost_runs_frozen`)."""
    from tranibor_api.db.models import OutpostRun
    from tranibor_api.db.session import in_outpost_scope, session_scope

    outpost_id = str((await _run(run_id)).executor_ref).partition("/")[0]
    async with session_scope() as session, in_outpost_scope(session, outpost_id):
        rows = (await session.execute(select(OutpostRun).where(OutpostRun.id == run_id))).scalars().all()
        assert len(rows) == 1, f"{len(rows)} offers for {run_id}"
        return rows[0]


async def _offers_at(runner_id: str) -> list[Any]:
    """Every offer written to the runner, read under its name."""
    from tranibor_api.db.models import OutpostRun
    from tranibor_api.db.session import in_outpost_scope, session_scope

    async with session_scope() as session, in_outpost_scope(session, runner_id):
        return list((await session.execute(select(OutpostRun))).scalars().all())


async def _run(run_id: str) -> Any:
    from tranibor_api.db.models import Run
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        run = await session.get(Run, run_id)
        assert run is not None
        return run


async def test_no_run_token_is_minted_at_start(setup: Fixture, monkeypatch: pytest.MonkeyPatch) -> None:
    """The token is the claim's (ADR 0240 §4): `start_run` mints none for an executor that declares `claim`,
    none reaches the workflow's history, and the offer the door will hand over holds none."""
    _, runner_id = await _ada_s_space_and_runner(setup)
    run_id, started, minted = await _started_on_the_runner(setup, monkeypatch)

    assert minted == [], (
        "a run token minted at start would wait, valid, for a laptop that may sleep for hours"
    )
    assert JWT_SHAPE.search(json.dumps(started)) is None, started
    assert started["kind"] == "outpost" and "claim" in started["capabilities"], started
    offer = await _offer(run_id)
    assert offer.outpost_id == runner_id and offer.state == "offered"
    assert offer.credential == "subscription" and offer.provider == "anthropic"
    held = {column.key: getattr(offer, column.key) for column in offer.__table__.columns}
    assert JWT_SHAPE.search(json.dumps(held, default=str)) is None, held
    run = await _run(run_id)
    assert (run.executor_kind, run.executor_ref) == ("outpost", f"{runner_id}/{run_id}")


async def test_an_executor_without_claim_still_gets_its_token(
    setup: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The decision is the executor's capability, not the deployment's: a platform executor is minted its
    token at start, as before."""
    from tranibor_orchestrator.activities import execution
    from tranibor_orchestrator.activities import stage as activities

    minted: list[str] = []

    def mint_run_token(run_id: str, **_: Any) -> str:
        minted.append(run_id)
        return "eyJhbGciOiJFUzI1NiJ9.eyJzdWIiOiJydW4ifQ.c2lnbmF0dXJl"

    monkeypatch.setattr(execution, "mint_run_token", mint_run_token)
    plan = await _prepared(setup)
    await activities.start_run(
        {
            "project_id": setup.project_id,
            "work_item_id": setup.work_item_id,
            "run_id": plan["run_id"],
            "stage_input": plan["stage_input"],
        }
    )
    assert minted == [plan["run_id"]]
    assert setup.adapters.executor.started[0].run_token.startswith("eyJ")


async def test_queued_with_the_owner_named(setup: Fixture, monkeypatch: pytest.MonkeyPatch) -> None:
    """An offer nobody claimed yet is a run in the queue, waiting for its owner's runner: the run is
    `queued`, not `running`, and its timeline says for whom it waits (ADR 0240 §6)."""
    from tranibor_api.db.models import Event
    from tranibor_api.db.session import session_scope

    await _ada_s_space_and_runner(setup)
    run_id, started, _ = await _started_on_the_runner(setup, monkeypatch)

    assert started["queued"] is True
    assert (await _run(run_id)).status == "queued"
    async with session_scope() as session:
        queued = (
            (
                await session.execute(
                    select(Event).where(Event.subject == run_id, Event.type.like("%run.queued"))
                )
            )
            .scalars()
            .all()
        )
    # The run was queued at its preparation, then again at its start, by the executor that took it.
    by_the_executor = [event.payload for event in queued if event.payload.get("executor")]
    assert by_the_executor == [
        {**by_the_executor[0], "executor": "outpost", "reason": f"waiting for {OWNER}'s runner"}
    ], by_the_executor


async def test_queue_timeout_withdraws_the_offer(setup: Fixture, monkeypatch: pytest.MonkeyPatch) -> None:
    """At the queue bound the orchestrator stops waiting: the run closes `queue_timeout`, as a queued run
    does today, and its offer is withdrawn, so no machine of its owner claims it afterwards."""
    from tranibor_orchestrator.activities import stage as activities

    await _ada_s_space_and_runner(setup)
    run_id, _, _ = await _started_on_the_runner(setup, monkeypatch)
    assert (await _offer(run_id)).state == "offered"

    awaited = await activities.await_run(
        {
            "project_id": setup.project_id,
            "run_id": run_id,
            "timeout_minutes": 30,
            "queue_timeout_minutes": 0,
            "poll_seconds": 0.01,
        }
    )

    assert awaited["status"] == "queue_timed_out"
    assert awaited["result"]["reason"] == "queue_timeout"
    assert (await _offer(run_id)).state == "cancelled", "withdrawn: the door hands it to no machine"
    run = await _run(run_id)
    assert run.status == "failed" and run.result["reason"] == "queue_timeout"


async def test_an_offer_past_its_own_bound_closes_the_run_never_admitted(
    setup: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The offer carries the run's queue bound: when it expired first (the orchestrator's count of its polls
    lags the clock), the run closes `queue_timeout` all the same, never as a bare failure. The clock moves,
    not the row: on PostgreSQL what an offer names is written once (`outpost_runs_frozen`)."""
    from tranibor_api.services import outpost_runs as door
    from tranibor_orchestrator.activities import execution
    from tranibor_orchestrator.activities import stage as activities

    await _ada_s_space_and_runner(setup)
    run_id, _, _ = await _started_on_the_runner(setup, monkeypatch)
    offer = await _offer(run_id)
    bound = offer.expires_at.replace(tzinfo=None) - offer.created_at.replace(tzinfo=None)
    assert abs(bound - timedelta(minutes=execution.QUEUE_MAX_MINUTES)) < timedelta(minutes=1), bound
    later = offer.expires_at + timedelta(seconds=1)
    monkeypatch.setattr(door, "utcnow", lambda: later)

    awaited = await activities.await_run(
        {"project_id": setup.project_id, "run_id": run_id, "timeout_minutes": 30, "poll_seconds": 0.01}
    )

    assert awaited["status"] == "queue_timed_out", awaited
    assert awaited["result"]["reason"] == "queue_timeout"
    assert (await _offer(run_id)).state == "expired"
    assert (await _run(run_id)).result["reason"] == "queue_timeout"


async def test_the_offer_waits_the_run_s_own_queue_bound(
    setup: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The bound `start_run` is given is the offer's: seven minutes, not the port's six hours."""
    await _ada_s_space_and_runner(setup)
    run_id, _, _ = await _started_on_the_runner(setup, monkeypatch, queue_timeout_minutes=7)
    offer = await _offer(run_id)
    bound = offer.expires_at.replace(tzinfo=None) - offer.created_at.replace(tzinfo=None)
    assert abs(bound - timedelta(minutes=7)) < timedelta(seconds=30), bound


async def test_an_offer_holds_no_gateway_key(setup: Fixture, monkeypatch: pytest.MonkeyPatch) -> None:
    """A run waiting for an offline runner holds no key (ADR 0240, consequences): a runner runs subscription
    runs only and an offer carries none (§9), so none is minted while the offer waits, possibly for hours.
    Its reservation is S89-19's."""
    await _ada_s_space_and_runner(setup)
    await _started_on_the_runner(setup, monkeypatch)
    assert setup.adapters.gateway.keys == {}, "a live key for a run that may wait hours for a laptop"


async def test_behind_a_routing_executor_the_executor_that_takes_the_run_decides(
    setup: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`start_run` asks a routing executor which of its two would take THIS run (`capabilities_to_start`):
    a run the routing sends to the outpost executor is placed there, minted no token, and queued for its
    owner's runner, although the routing's first executor claims nothing and queues nothing."""
    from tranibor_adapters.executor.outpost_runs import OutpostRunExecutor
    from tranibor_adapters.executor.routing import RoutingExecutor
    from tranibor_adapters.fakes.executor import FakeExecutor
    from tranibor_api.services.outpost_run_offers import DatabaseRunOffers
    from tranibor_contracts import ExecutorKind

    class _Pool(FakeExecutor):
        kind = ExecutorKind.AGENT_SANDBOX

    pool = _Pool(capabilities=frozenset())
    # The run's runner image is not the pool's: the routing sends it to its second executor, the outpost.
    routing = RoutingExecutor(pool, OutpostRunExecutor(DatabaseRunOffers()), "registry.example/pool:1")
    _, runner_id = await _ada_s_space_and_runner(setup)
    run_id, started, minted = await _started_on_the_runner(setup, monkeypatch, executor=routing)

    assert minted == [] and pool.started == []
    assert started["kind"] == "outpost" and "claim" in started["capabilities"], started
    assert started["queued"] is True, "the outpost executor's queue, not the pool's"
    assert (await _offer(run_id)).outpost_id == runner_id


async def test_a_retried_wait_keeps_what_it_waited_in_the_queue(
    setup: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A retried `await_run` (a worker restarted, a heartbeat missed) goes on counting the queue from its last
    heartbeat: the queue bound is the run's, not each attempt's (ADR 0240 §6)."""
    from temporalio.testing import ActivityEnvironment
    from tranibor_orchestrator.activities import execution
    from tranibor_orchestrator.activities import stage as activities

    await _ada_s_space_and_runner(setup)
    run_id, _, _ = await _started_on_the_runner(setup, monkeypatch)
    environment = ActivityEnvironment()
    waited = execution.QUEUE_MAX_MINUTES * 60 - 0.01
    environment.info = replace(
        environment.info,
        attempt=2,
        heartbeat_details=[{"run_id": run_id, "waited_s": 0.0, "in_queue_s": waited}],
    )
    payload = {"project_id": setup.project_id, "run_id": run_id, "timeout_minutes": 30, "poll_seconds": 0.01}

    awaited = await asyncio.wait_for(environment.run(activities.await_run, payload), timeout=20)

    assert awaited["status"] == "queue_timed_out", awaited
    assert (await _offer(run_id)).state == "cancelled", "withdrawn at the bound"


async def _a_queueing_run_reported(
    setup: Fixture, monkeypatch: pytest.MonkeyPatch, states: list[str]
) -> tuple[str, Any]:
    """A run started on a queueing platform executor (a Job a cluster may re-queue), whose `status` answers
    `states` in turn, then the run's own end. Returns the run's id and the executor."""
    from tranibor_adapters.fakes.executor import FakeExecutor
    from tranibor_core import ExecRef, ExecStatus
    from tranibor_core.agent_isolation import SEPARATE_AGENT
    from tranibor_orchestrator.activities import stage as activities

    executor = FakeExecutor(capabilities=frozenset({SEPARATE_AGENT, "queue"}))
    setup.adapters.executor = executor
    plan = await _prepared(setup)
    run_id = str(plan["run_id"])
    await activities.start_run(
        {
            "project_id": setup.project_id,
            "work_item_id": setup.work_item_id,
            "run_id": run_id,
            "stage_input": plan["stage_input"],
        }
    )
    ended = executor.status
    told = iter(states)

    async def status(ref: ExecRef) -> ExecStatus:
        state = next(told, None)
        if state is None:
            return await ended(ref)
        return ExecStatus(state=state, message="re-queued" if state == "pending" else "")

    monkeypatch.setattr(executor, "status", status)
    return run_id, executor


async def _awaited_after(setup: Fixture, run_id: str, heartbeat: dict[str, Any]) -> dict[str, Any]:
    """`await_run`, retried after an attempt whose last heartbeat was `heartbeat`."""
    from temporalio.testing import ActivityEnvironment
    from tranibor_orchestrator.activities import stage as activities

    environment = ActivityEnvironment()
    environment.info = replace(environment.info, attempt=2, heartbeat_details=[heartbeat])
    payload = {"project_id": setup.project_id, "run_id": run_id, "timeout_minutes": 30, "poll_seconds": 0.01}
    return await asyncio.wait_for(environment.run(activities.await_run, payload), timeout=20)


@pytest.mark.parametrize(
    "ran",
    [
        pytest.param({"has_run": True}, id="the-attempt-said-the-run-had-left-the-queue"),
        pytest.param({"waited_s": 600.0}, id="an-attempt-that-counted-the-run-s-budget"),
    ],
)
async def test_a_retried_wait_never_counts_a_run_that_ran_back_into_the_queue(
    setup: Fixture, monkeypatch: pytest.MonkeyPatch, ran: dict[str, Any]
) -> None:
    """The retry resumes the whole wait, not only its queue count: a run that waited close to its queue bound,
    then ran, has left the queue. A retried `await_run` that finds it `pending` again (a Job re-queued or
    re-scheduled) counts that time against its budget, as the attempt before it would have, and never
    abandons a run that was admitted as 'never admitted'."""
    from tranibor_orchestrator.activities import execution

    run_id, executor = await _a_queueing_run_reported(setup, monkeypatch, ["pending"] * 5)
    near_the_bound = execution.QUEUE_MAX_MINUTES * 60 - 0.01
    heartbeat = {"run_id": run_id, "waited_s": 0.0, execution.QUEUED_DETAIL: near_the_bound, **ran}

    awaited = await _awaited_after(setup, run_id, heartbeat)

    assert awaited["status"] == "finished", awaited
    assert executor.cancelled == [], "a run that had been admitted was cancelled as never admitted"


async def test_the_wait_heartbeats_that_the_run_left_the_queue_from_its_first_poll_out_of_it(
    setup: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The heartbeat of the poll that first sees the run out of the queue already says so, before any of its
    budget is counted (`waited_s` is still 0): a worker lost during that poll's sleep leaves a retry that
    knows the run was admitted."""
    from temporalio.testing import ActivityEnvironment
    from tranibor_orchestrator.activities import execution
    from tranibor_orchestrator.activities import stage as activities

    run_id, _ = await _a_queueing_run_reported(setup, monkeypatch, ["pending", "running"])
    heartbeats: list[dict[str, Any]] = []
    environment = ActivityEnvironment()
    environment.on_heartbeat = lambda *details: heartbeats.extend(details)
    payload = {"project_id": setup.project_id, "run_id": run_id, "timeout_minutes": 30, "poll_seconds": 0.01}

    assert (await environment.run(activities.await_run, payload))["status"] == "finished"

    assert [beat.get("has_run") for beat in heartbeats[:2]] == [False, True], heartbeats
    assert heartbeats[1]["waited_s"] == 0.0 and heartbeats[1][execution.QUEUED_DETAIL] > 0, heartbeats


async def test_the_offer_is_written_with_no_connection_of_start_run_held(
    setup: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The outpost executor writes its offer in a transaction of its own (`DatabaseRunOffers`): `start_run`
    has committed and handed its connection back before it is called (#2311), so the two never wait on each
    other, and what `start_run` wrote of the run is there for the offer's checks to read."""
    from tranibor_adapters.executor.outpost_runs import OutpostRunExecutor
    from tranibor_api.db.session import get_engine
    from tranibor_api.services.outpost_run_offers import DatabaseRunOffers

    executor = OutpostRunExecutor(DatabaseRunOffers())
    real = executor.start
    held: list[int] = []

    async def watching(spec: Any) -> Any:
        held.append(get_engine().pool.checkedout())
        return await real(spec)

    monkeypatch.setattr(executor, "start", watching)
    await _ada_s_space_and_runner(setup)
    run_id, _, _ = await _started_on_the_runner(setup, monkeypatch, executor=executor)

    assert held == [0], "start_run held a pooled connection while the offer was written"
    assert (await _offer(run_id)).state == "offered"


async def test_a_policy_that_asks_a_runtime_class_is_never_offered(
    setup: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The executor is the last gate (ADR 0240 §10): a policy whose `sandbox.runtime` became `gvisor` after
    the run was placed on Ada's runner reaches `start_run`, which hands the executor what the policy asks of
    the place (`sandbox_runtime`), apart from the deployment's class. A person's machine has no such class:
    the run is refused `not_for_a_runner` and closed, and nothing is written for a machine to claim."""
    from temporalio.exceptions import ApplicationError
    from tranibor_adapters.executor.outpost_runs import NOT_FOR_A_RUNNER, OutpostRunExecutor
    from tranibor_api.db.models import PolicyDef
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.definitions import policy_model
    from tranibor_api.services.outpost_run_offers import DatabaseRunOffers
    from tranibor_orchestrator.activities import stage as activities

    _, runner_id = await _ada_s_space_and_runner(setup)
    setup.adapters.executor = OutpostRunExecutor(DatabaseRunOffers())
    plan = await _prepared(setup)
    assert (await _run(str(plan["run_id"]))).executed_at == f"outpost:{runner_id}", "placed on her runner"
    async with session_scope() as session:
        active = PolicyDef.project_id == setup.project_id, PolicyDef.is_active.is_(True)
        row = (await session.execute(select(PolicyDef).where(*active))).scalar_one()
        policy = policy_model(row).model_dump(mode="json", exclude_none=True)
        policy["sandbox"]["runtime"] = "gvisor"
        row.json_doc = policy

    with pytest.raises(ApplicationError) as refused:
        await activities.start_run(
            {
                "project_id": setup.project_id,
                "work_item_id": setup.work_item_id,
                "run_id": plan["run_id"],
                "stage_input": plan["stage_input"],
            }
        )

    assert refused.value.type == NOT_FOR_A_RUNNER and "gvisor" in str(refused.value), refused.value
    assert await _offers_at(runner_id) == [], "nothing is written for a laptop to claim"
    run = await _run(str(plan["run_id"]))
    assert run.status == "failed" and run.result["reason"] == NOT_FOR_A_RUNNER


async def test_a_retried_start_still_says_the_run_is_queued(
    setup: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A start retried after the offer was written (its first answer lost with a worker) finds the run's
    reference and starts nothing again; it still tells the workflow the run waits in the queue, which then
    gives the wait its queue bound (`await-run-covers-its-queue`)."""
    from tranibor_orchestrator.activities import stage as activities

    _, runner_id = await _ada_s_space_and_runner(setup)
    run_id, started, _ = await _started_on_the_runner(setup, monkeypatch)
    run = await _run(run_id)

    again = await activities.start_run(
        {
            "project_id": setup.project_id,
            "work_item_id": setup.work_item_id,
            "run_id": run_id,
            "stage_input": run.stage_input,
        }
    )

    assert again["reused"] is True and again["executor_ref"] == started["executor_ref"]
    assert again["queued"] is True, "the retried start forgot that the offer waits for Ada's runner"
    assert len(await _offers_at(runner_id)) == 1
