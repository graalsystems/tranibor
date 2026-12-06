"""S89-51 (ADR 0262 §10, ADR 0222): a run is placed natively on a person's runner only under the
organisation's `sandbox.personal_runner.native: accepted`, and the opt-out is logged and journaled for each
run.

The runner announced `native` at its last poll (`outpost_instances.run_modes`); placement follows it. The
work item is started by Bob, the space is Ada's (see `test_placement.py`).
"""

from __future__ import annotations

from typing import Any

import structlog
from sqlalchemy import select, update

from .conftest import Fixture
from .test_placement import _prepared, _refused, _scene, _start

REQUIRED = {"placement": "required", "credential": ["subscription"]}
ACCEPTED = {**REQUIRED, "native": "accepted"}
PREFERRED_REFUSING = {"placement": "preferred", "credential": ["gateway", "subscription"]}


async def _on_every_runner(**values: Any) -> None:
    """`UPDATE outpost_instances SET ...` for every runner. The table's row-level security shows a session the
    rows of the one outpost it names (ADR 0148 §6): on PostgreSQL an update naming none matches nothing."""
    from tranibor_api.db.models import Outpost, OutpostInstance
    from tranibor_api.db.session import in_outpost_scope, session_scope

    async with session_scope(orgs="*") as session:
        outposts = list((await session.execute(select(Outpost.id))).scalars())
        for outpost_id in outposts:
            async with in_outpost_scope(session, outpost_id):
                await session.execute(
                    update(OutpostInstance).where(OutpostInstance.outpost_id == outpost_id).values(**values)
                )


async def _announce(modes: list[str]) -> None:
    await _on_every_runner(run_modes=modes)


async def _placement_line(run_id: str) -> dict[str, Any]:
    from tranibor_api.db.models import RunEvent
    from tranibor_api.db.session import session_scope
    from tranibor_core.run_journal import RUN_PLACEMENT

    async with session_scope() as session:
        payload = (
            await session.execute(
                select(RunEvent.payload).where(RunEvent.run_id == run_id, RunEvent.type == RUN_PLACEMENT)
            )
        ).scalar_one()
    return dict(payload)


async def test_a_native_runner_is_refused_without_the_organisation_s_acceptance(setup: Fixture) -> None:
    await _scene(setup, ada_runner="online", personal_runner=REQUIRED)
    await _announce(["native"])
    error = await _refused(setup)
    assert "native_not_accepted" in str(error) and "sandbox.personal_runner.native" in str(error)


async def test_a_runner_that_never_announced_a_mode_is_a_docker_runner(setup: Fixture) -> None:
    await _scene(setup, ada_runner="online", personal_runner=REQUIRED)
    run = await _prepared(setup)
    assert (await _placement_line(run.id))["mode"] == "docker"


async def test_accepted_places_the_run_natively_logs_the_opt_out_and_journals_it(setup: Fixture) -> None:
    await _scene(setup, ada_runner="online", personal_runner=ACCEPTED)
    await _announce(["native"])
    with structlog.testing.capture_logs() as logs:
        run = await _prepared(setup)
    assert run.executed_at.startswith("outpost:")
    line = await _placement_line(run.id)
    assert line["mode"] == "native"
    assert line["agent_isolation"]["none_accepted"] is True
    assert line["agent_isolation"]["egress"] == "not observed"
    [logged] = [log for log in logs if log["event"] == "agent_isolation.none_accepted"]
    assert logged["executed_at"] == run.executed_at


async def test_a_docker_run_logs_no_opt_out(setup: Fixture) -> None:
    await _scene(setup, ada_runner="online", personal_runner=ACCEPTED)
    await _announce(["docker"])
    with structlog.testing.capture_logs() as logs:
        run = await _prepared(setup)
    assert "agent_isolation" not in await _placement_line(run.id)
    assert not [log for log in logs if log["event"] == "agent_isolation.none_accepted"]


async def test_the_native_run_is_offered_as_a_process_and_a_docker_run_as_a_container(
    setup: Fixture,
) -> None:
    from tranibor_adapters.executor.outpost_runs import OutpostRunExecutor
    from tranibor_adapters.fakes.outpost_runs import FakeRunOffers

    await _scene(setup, ada_runner="online", personal_runner=ACCEPTED)
    await _announce(["native"])
    run = await _prepared(setup)
    offers = FakeRunOffers()
    setup.adapters.executor = OutpostRunExecutor(offers)
    await _start(setup, run)
    assert [offer.isolation for offer in offers.asked] == ["process"]


async def test_a_policy_withdrawn_between_placement_and_start_refuses_the_native_run(
    setup: Fixture,
) -> None:
    """The acceptance is read again at the start: the organisation may withdraw it, and a project may only
    tighten it. The run is then offered as a container, which a native runner never claims; it is never
    offered as a process."""
    from tranibor_adapters.executor.outpost_runs import OutpostRunExecutor
    from tranibor_adapters.fakes.outpost_runs import FakeRunOffers
    from tranibor_api.db.models import PolicyDef
    from tranibor_api.db.session import session_scope

    await _scene(setup, ada_runner="online", personal_runner=ACCEPTED)
    await _announce(["native"])
    run = await _prepared(setup)
    async with session_scope() as session:
        row = (
            await session.execute(
                select(PolicyDef).where(
                    PolicyDef.project_id == setup.project_id, PolicyDef.is_active.is_(True)
                )
            )
        ).scalar_one()
        doc = dict(row.json_doc)
        doc["sandbox"] = {**doc["sandbox"], "personal_runner": REQUIRED}
        row.json_doc = doc
    offers = FakeRunOffers()
    setup.adapters.executor = OutpostRunExecutor(offers)
    await _start(setup, run)
    assert [offer.isolation for offer in offers.asked] == ["container"]


async def test_a_revoked_machine_s_announcement_no_longer_steers_placement(setup: Fixture) -> None:
    """Only a machine still approved counts: the one that announced `native` is revoked, so the runner is
    the default, docker, and a native-only acceptance is not needed."""
    await _scene(setup, ada_runner="online", personal_runner=REQUIRED)
    await _announce(["native"])
    await _on_every_runner(status="revoked")
    # No approved machine is left to run it, but what was announced is not read: not a `native_not_accepted`.
    try:
        run = await _prepared(setup)
    except Exception as error:  # the runner has no approved machine: any refusal but the native one
        assert "native_not_accepted" not in str(error)
    else:
        assert (await _placement_line(run.id))["mode"] == "docker"


async def test_the_machines_seen_now_say_what_is_offered_not_one_that_went_quiet(setup: Fixture) -> None:
    """A native machine that last polled an hour ago and a docker one that polled just now: the runner is a
    docker runner. When no machine is recent, the last announcement stands (offline runner)."""
    from datetime import timedelta

    from tranibor_api.db.models import Outpost, OutpostInstance
    from tranibor_api.db.session import in_outpost_scope, session_scope
    from tranibor_api.services.run_placement import runner_of
    from tranibor_core import utcnow

    ids = await _scene(setup, ada_runner="online", personal_runner=ACCEPTED)
    await _announce(["native"])
    async with session_scope(orgs="*") as session, in_outpost_scope(session, ids["ada_runner"]):
        first = (
            await session.execute(
                select(OutpostInstance).where(OutpostInstance.outpost_id == ids["ada_runner"])
            )
        ).scalar_one()
        session.add(
            OutpostInstance(
                id=f"{first.id}-second",
                org_id=first.org_id,
                outpost_id=first.outpost_id,
                status="active",
                signing_key=first.signing_key[::-1],
                sealing_key=first.sealing_key[::-1],
                fingerprint="SHA256:second",
                daemon_version="0.30.0",
                protocol=2,
                capabilities=["runs"],
                run_modes=["docker"],
                last_seen_at=utcnow(),
            )
        )
        first.last_seen_at = utcnow() - timedelta(hours=1)
        await session.flush()  # inside the scope: a later flush would be judged without the outpost named

    async def modes() -> tuple[str, ...]:
        async with session_scope(orgs="*") as session:
            org = (await session.execute(select(Outpost.org_id).limit(1))).scalar_one()
            seen = await runner_of(session, str(org), ids["ada"])
        assert seen is not None
        return seen.modes

    assert await modes() == ("docker",)
    async with session_scope(orgs="*") as session, in_outpost_scope(session, ids["ada_runner"]):
        await session.execute(
            update(OutpostInstance)
            .where(OutpostInstance.id.like("%-second"))
            .values(last_seen_at=utcnow() - timedelta(hours=2))
        )
    assert await modes() == ("docker", "native")  # nobody recent: what they last said
