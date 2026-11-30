"""S87-17 (ADR 0226 §4, §6): a run on its work owner's runner is offered, waits under that person's name, and
is minted nothing when it starts.

The outpost executor declares `claim`: the run token is the door's, minted when one of the owner's machines
claims the offer (S87-16), so `start_run` mints none and none crosses a Temporal payload. The offer waits in
the platform's queue: at the queue bound (`QUEUE_MAX_MINUTES`, or the run's `queue_timeout_minutes`) the
orchestrator withdraws it and closes the run `queue_timeout`, as any queued run, and an offer that expired by
its own bound first closes the run the same way.

These run the real port (`DatabaseRunOffers`, over `services.outpost_runs`) on the suite's database."""

from __future__ import annotations

import json
import re
from datetime import timedelta
from typing import Any

import pytest
from sqlalchemy import select

from .conftest import Fixture

pytestmark = pytest.mark.asyncio

OWNER = "Ada Lovelace"
#: A token of the platform, whatever its claims: a JWS whose header is base64url JSON.
JWT_SHAPE = re.compile(r"eyJ[A-Za-z0-9_-]*\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+")


async def _ada_s_space_and_runner(setup: Fixture) -> tuple[str, str]:
    """The fixture's project made Ada's personal space (ADR 0134), with the policy that places its runs on her
    runner (`sandbox.personal_runner`, S87-18), and Ada's runner in its organisation (ADR 0226 §1). Returns
    her id and her runner's."""
    from tranibor_api.db.models import Outpost, PolicyDef, Project, User
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.definitions import policy_model

    async with session_scope() as session:
        row = (
            await session.execute(
                select(PolicyDef).where(
                    PolicyDef.project_id == setup.project_id, PolicyDef.is_active.is_(True)
                )
            )
        ).scalar_one()
        policy = policy_model(row).model_dump(mode="json", exclude_none=True)
        policy["sandbox"]["personal_runner"] = {"placement": "required", "credential": ["subscription"]}
        row.json_doc = policy
        ada = User(email="ada@northwind.dev", display_name=OWNER)
        session.add(ada)
        await session.flush()
        project = await session.get(Project, setup.project_id)
        assert project is not None
        project.kind, project.owner_user_id = "personal", ada.id
        runner = Outpost(
            org_id=project.org_id,
            slug="personal-0123456789ab",
            display_name="Ada's runner",
            capabilities=["runs"],
            owner_user_id=ada.id,
        )
        session.add(runner)
        await session.flush()
        return str(ada.id), str(runner.id)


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
    setup: Fixture, monkeypatch: pytest.MonkeyPatch
) -> tuple[str, dict[str, Any], list[str]]:
    """Start a run of Ada's space on the outpost executor over the real port. Returns the run's id, what
    `start_run` returned to the workflow, and the run ids a run token was minted for."""
    from tranibor_adapters.executor.outpost_runs import OutpostRunExecutor
    from tranibor_api.services.outpost_run_offers import DatabaseRunOffers
    from tranibor_orchestrator.activities import execution
    from tranibor_orchestrator.activities import stage as activities

    minted: list[str] = []

    def mint_run_token(run_id: str, **_: Any) -> str:
        minted.append(run_id)
        return "eyJhbGciOiJFUzI1NiJ9.eyJzdWIiOiJydW4ifQ.c2lnbmF0dXJl"

    monkeypatch.setattr(execution, "mint_run_token", mint_run_token)
    setup.adapters.executor = OutpostRunExecutor(DatabaseRunOffers())
    plan = await _prepared(setup)
    run_id = str(plan["run_id"])
    started = await activities.start_run(
        {
            "project_id": setup.project_id,
            "work_item_id": setup.work_item_id,
            "run_id": run_id,
            "stage_input": plan["stage_input"],
        }
    )
    return run_id, started, minted


async def _offer(run_id: str, **changes: Any) -> Any:
    """The run's offer, read (and changed) as the platform under its outpost's name, which the executor's
    reference keeps: on PostgreSQL a session that names no outpost sees no offer."""
    from tranibor_api.db.models import OutpostRun
    from tranibor_api.db.session import in_outpost_scope, session_scope

    outpost_id = str((await _run(run_id)).executor_ref).partition("/")[0]
    async with session_scope() as session, in_outpost_scope(session, outpost_id):
        rows = (await session.execute(select(OutpostRun).where(OutpostRun.id == run_id))).scalars().all()
        assert len(rows) == 1, f"{len(rows)} offers for {run_id}"
        for name, value in changes.items():
            setattr(rows[0], name, value)
        await session.flush()
        return rows[0]


async def _run(run_id: str) -> Any:
    from tranibor_api.db.models import Run
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        run = await session.get(Run, run_id)
        assert run is not None
        return run


async def test_no_run_token_is_minted_at_start(setup: Fixture, monkeypatch: pytest.MonkeyPatch) -> None:
    """The token is the claim's (ADR 0226 §4): `start_run` mints none for an executor that declares `claim`,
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
    `queued`, not `running`, and its timeline says for whom it waits (ADR 0226 §6)."""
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
    lags the clock), the run closes `queue_timeout` all the same, never as a bare failure."""
    from tranibor_core import utcnow
    from tranibor_orchestrator.activities import execution
    from tranibor_orchestrator.activities import stage as activities

    await _ada_s_space_and_runner(setup)
    run_id, _, _ = await _started_on_the_runner(setup, monkeypatch)
    offer = await _offer(run_id)
    bound = offer.expires_at.replace(tzinfo=None) - offer.created_at.replace(tzinfo=None)
    assert abs(bound - timedelta(minutes=execution.QUEUE_MAX_MINUTES)) < timedelta(minutes=1), bound
    await _offer(run_id, expires_at=utcnow() - timedelta(seconds=1))

    awaited = await activities.await_run(
        {"project_id": setup.project_id, "run_id": run_id, "timeout_minutes": 30, "poll_seconds": 0.01}
    )

    assert awaited["status"] == "queue_timed_out", awaited
    assert awaited["result"]["reason"] == "queue_timeout"
    assert (await _offer(run_id)).state == "expired"
    assert (await _run(run_id)).result["reason"] == "queue_timeout"
