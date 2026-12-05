"""S89-51 (ADR 0240 §10, ADR 0222): a run is placed natively on a person's runner only under the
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


async def _announce(modes: list[str]) -> None:
    from tranibor_api.db.models import OutpostInstance
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        await session.execute(update(OutpostInstance).values(run_modes=modes))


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
