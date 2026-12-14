"""S89-89 (ADR 0262 §6 and §12, amended 2026-12-13): on a hosted deployment that serves personal runners, a
run placed on its work owner's runner is offered there, and every other run starts on the platform.

The deployment's executor is the platform's (the suite's fake) with the outpost executor beside it
(`PlacedRunExecutor`, as `with_personal_runner_executor` builds it under `TRANIBOR_PERSONAL_RUNNERS`):

- a run placed on Ada's runner is offered to it through the real port (`DatabaseRunOffers`), is minted no
  token and no gateway key, starts nothing on the platform, and calls back at the runner's run door
  (`TRANIBOR_RUNNER_API_URL`), never at the cluster's own address;
- a run placed on the platform starts on the platform's executor, on the gateway, at the cluster's address,
  and is offered to nobody;
- without the outpost executor beside it, the platform's executor still refuses a run placed on a runner
  (`test_placement.py::test_a_run_placed_on_a_runner_is_never_started_on_the_platform`)."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from sqlalchemy import select
from temporalio.exceptions import ApplicationError

from .conftest import Fixture
from .test_placement import GATEWAY_ONLY, PREFERRED, REQUIRED, _prepared, _run, _scene, _start

pytestmark = pytest.mark.asyncio

#: The cluster's own address, which the platform's pods call and no laptop is ever told.
CLUSTER = "http://tranibor-api:8000"
#: The run door a person's runner calls back at.
RUN_DOOR = "https://runs.northwind.example"


@pytest.fixture
def hosted(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """A hosted deployment that serves personal runners, as the chart renders it: the cluster's address for
    the platform's runs, a run door for a runner's, and that door named to the API."""
    from tranibor_api.config import get_settings as api_settings
    from tranibor_orchestrator.config import get_settings

    monkeypatch.setenv("TRANIBOR_INTERNAL_API_URL", CLUSTER)
    monkeypatch.setenv("TRANIBOR_RUNNER_API_URL", RUN_DOOR)
    monkeypatch.setenv("TRANIBOR_RUN_DOOR_HOSTS", '["runs.northwind.example"]')
    get_settings.cache_clear()
    api_settings.cache_clear()
    yield
    monkeypatch.undo()
    get_settings.cache_clear()
    api_settings.cache_clear()


def _beside_the_platform(setup: Fixture, offers: Any = None) -> tuple[Any, Any]:
    """The outpost executor put beside the fixture's platform executor. Returns the platform's and the
    wrapper."""
    from tranibor_adapters.executor.outpost_runs import OutpostRunExecutor
    from tranibor_adapters.executor.placed import PlacedRunExecutor
    from tranibor_api.services.outpost_run_offers import DatabaseRunOffers

    platform = setup.adapters.executor
    placed = PlacedRunExecutor(platform, OutpostRunExecutor(offers or DatabaseRunOffers()))
    setup.adapters.executor = placed
    return platform, placed


async def _offers_at(runner_id: str) -> list[Any]:
    from tranibor_api.db.models import OutpostRun
    from tranibor_api.db.session import in_outpost_scope, session_scope

    # Read under the runner's name, which PostgreSQL's row-level security asks for; SQLite has none, so the
    # query names it too.
    async with session_scope() as session, in_outpost_scope(session, runner_id):
        rows = await session.execute(select(OutpostRun).where(OutpostRun.outpost_id == runner_id))
        return list(rows.scalars().all())


async def test_a_run_placed_on_a_runner_is_offered_to_it_and_starts_nothing_on_the_platform(
    setup: Fixture, hosted: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_orchestrator.activities import execution

    ids = await _scene(setup, ada_runner="online", personal_runner=REQUIRED)
    platform, _ = _beside_the_platform(setup)
    minted: list[str] = []

    def mint_run_token(run_id: str, **_: Any) -> str:
        minted.append(run_id)
        return "minted"

    monkeypatch.setattr(execution, "mint_run_token", mint_run_token)
    gateway = setup.adapters.gateway
    keys_before = dict(gateway.keys)
    run = await _prepared(setup)
    assert run.executed_at == f"outpost:{ids['ada_runner']}" and run.credential == "subscription"
    assert run.stage_input["callbacks"]["api_url"] == f"{RUN_DOOR}/api/v1/internal"

    started = await _start(setup, run)

    assert started["kind"] == "outpost" and "claim" in started["capabilities"], started
    assert started["queued"] is True
    assert platform.started == [], "never started on the platform's executor"
    assert minted == [], "the run token is minted when a machine claims the offer (ADR 0262 §4)"
    assert gateway.keys == keys_before, "no gateway key for a run on a person's subscription"
    [offer] = await _offers_at(ids["ada_runner"])
    assert offer.id == run.id and offer.state == "offered" and offer.credential == "subscription"
    assert offer.api_url == f"{RUN_DOOR}/api/v1/internal", "a run door, never the cluster's own address"
    assert await _offers_at(ids["bob_runner"]) == [], "never the initiator's runner"
    stored = await _run(run.id)
    assert stored.executor_kind == "outpost" and stored.executor_ref == f"{ids['ada_runner']}/{run.id}"


async def test_a_run_placed_on_the_platform_starts_there_and_is_offered_to_nobody(
    setup: Fixture, hosted: None
) -> None:
    from tranibor_adapters.fakes.outpost_runs import FakeRunOffers

    ids = await _scene(setup, ada_runner="online", personal_runner=GATEWAY_ONLY)
    offers = FakeRunOffers()
    platform, _ = _beside_the_platform(setup, offers)
    run = await _prepared(setup)
    assert run.executed_at == "platform" and run.credential == "gateway"
    assert run.stage_input["callbacks"]["api_url"] == f"{CLUSTER}/api/v1/internal"

    started = await _start(setup, run)

    assert started["kind"] == "fake" and "claim" not in started["capabilities"], started
    [spec] = platform.started
    assert spec.run_id == run.id and spec.placed_on_a_runner is False
    assert spec.api_url == f"{CLUSTER}/api/v1/internal"
    assert offers.asked == [] and await _offers_at(ids["ada_runner"]) == []


async def test_a_preferred_run_whose_runner_is_offline_starts_on_the_platform(
    setup: Fixture, hosted: None
) -> None:
    """What `preferred` decided is what starts: the platform, when the owner's runner is not online."""
    from tranibor_adapters.fakes.outpost_runs import FakeRunOffers

    await _scene(setup, ada_runner="offline", personal_runner=PREFERRED)
    offers = FakeRunOffers()
    platform, _ = _beside_the_platform(setup, offers)

    run = await _prepared(setup)
    await _start(setup, run)

    assert run.executed_at == "platform"
    assert [spec.run_id for spec in platform.started] == [run.id] and offers.asked == []


async def test_a_run_door_the_api_does_not_name_refuses_the_offer_and_starts_nothing(
    setup: Fixture, hosted: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The runner's address is no run door of this deployment (a chart that names one and not the other):
    the offer is refused `no_run_door`, not retried, and the run is not started on the platform instead."""
    from tranibor_api.config import get_settings as api_settings

    monkeypatch.setenv("TRANIBOR_RUN_DOOR_HOSTS", '["elsewhere.northwind.example"]')
    api_settings.cache_clear()
    ids = await _scene(setup, ada_runner="online", personal_runner=REQUIRED)
    platform, _ = _beside_the_platform(setup)
    run = await _prepared(setup)

    with pytest.raises(ApplicationError) as refused:
        await _start(setup, run)

    assert refused.value.non_retryable and refused.value.type == "no_run_door", refused.value.type
    assert platform.started == [] and await _offers_at(ids["ada_runner"]) == []


async def test_the_project_s_executor_is_built_with_the_outpost_s_beside_it_where_runners_are_served(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`AdapterSet.from_connectors`, as the workers build a project's adapters: under
    `TRANIBOR_PERSONAL_RUNNERS` the deployment's executor has the outpost executor beside it, over the
    platform's own port; without it the executor is the deployment's alone."""
    from tranibor_adapters.executor.outpost_runs import OutpostRunExecutor
    from tranibor_adapters.executor.placed import PlacedRunExecutor
    from tranibor_adapters.registry import AdapterSet
    from tranibor_api.services.outpost_run_offers import DatabaseRunOffers
    from tranibor_orchestrator.activities import base  # noqa: F401 - attaches the platform's factories

    monkeypatch.delenv("TRANIBOR_FAKES", raising=False)
    monkeypatch.setenv("TRANIBOR_EXECUTOR_KIND", "local_docker")
    monkeypatch.delenv("TRANIBOR_PERSONAL_RUNNERS", raising=False)
    alone = AdapterSet.from_connectors({}).executor
    assert not isinstance(alone, PlacedRunExecutor) and str(alone.kind) == "local_docker"

    monkeypatch.setenv("TRANIBOR_PERSONAL_RUNNERS", "true")
    served = AdapterSet.from_connectors({}).executor
    assert isinstance(served, PlacedRunExecutor)
    assert str(served.platform.kind) == "local_docker" and str(served.kind) == "local_docker"
    assert isinstance(served.runner, OutpostRunExecutor)
    assert isinstance(served.runner.offers, DatabaseRunOffers)
