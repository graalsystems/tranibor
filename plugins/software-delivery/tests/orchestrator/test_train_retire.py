# SPDX-License-Identifier: Apache-2.0
"""The trains still running when the release train is removed are ended by the first worker that starts
(`train.retire`, ADR 0302, S58-30c): nobody can approve, freeze or abort one any more."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Iterator
from types import SimpleNamespace
from typing import Any

import pytest
from tranibor_core import worker_parts
from tranibor_software_delivery import NAME
from tranibor_software_delivery.train.retire import RUNNING, end_running_trains
from tranibor_testkit.delivery.train_and_work_item import start_prod_train, wait_until_state
from tranibor_testkit.orchestrator import Fixture

pytestmark = [pytest.mark.asyncio, pytest.mark.usefixtures("train_policy")]


class Listing:
    """The test's Temporal client with the visibility its time-skipping server does not serve: it answers the
    one query `retire` asks with `trains`."""

    def __init__(self, client: Any, *trains: str) -> None:
        self._client, self._trains = client, trains
        self.queries: list[str] = []

    def __getattr__(self, name: str) -> Any:
        return getattr(self._client, name)

    async def list_workflows(self, query: str) -> AsyncIterator[Any]:
        self.queries.append(query)
        for train in self._trains:
            yield SimpleNamespace(id=train)


async def _releases() -> list[Any]:
    from sqlalchemy import select
    from tranibor_api.db.models import Release
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        return list((await session.execute(select(Release))).scalars())


async def test_a_train_that_collects_ends_and_one_that_is_gone_stops_nobody(
    setup: Fixture, temporal_env: Any, worker_factory: Any
) -> None:
    with temporal_env.auto_time_skipping_disabled():
        async with worker_factory():
            train = await start_prod_train(temporal_env, setup)
            await train.signal("merged", {"work_item_key": "northwind/billing-api#1", "sha": "a1"})
            await wait_until_state(train, "status_query", lambda s: s["batch_size"] == 1)
            client = Listing(temporal_env.client, "train-ended-meanwhile-prod", train.id)
            assert await end_running_trains(client) == [train.id], "the one that is gone is left, and logged"
            await asyncio.wait_for(train.result(), timeout=30)
    assert client.queries == [RUNNING]
    assert await _releases() == [] and not setup.adapters.cd.rollouts


async def test_a_train_that_waits_for_its_approval_ends_and_deploys_nothing(
    setup: Fixture, temporal_env: Any, worker_factory: Any
) -> None:
    setup.adapters.cd.set_health("billing-api", "Healthy")
    with temporal_env.auto_time_skipping_disabled():
        async with worker_factory():
            train = await start_prod_train(temporal_env, setup)
            await train.signal("merged", {"work_item_key": "northwind/billing-api#1", "sha": "a1"})
            await train.signal("depart_now", {"by": "augustin"})
            await wait_until_state(train, "status_query", lambda s: s["status"] == "awaiting_approval")
            await end_running_trains(Listing(temporal_env.client, train.id))
            await asyncio.wait_for(train.result(), timeout=30)
    (release,) = await _releases()
    assert (release.status, release.approved_by) == ("collecting", None)
    assert not setup.adapters.cd.rollouts, "nothing is deployed without its approval"


async def test_a_train_that_deploys_finishes_its_departure_then_ends(
    setup: Fixture, temporal_env: Any, worker_factory: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from temporalio import activity
    from tranibor_software_delivery.train import activities as train_activities

    deploying, arrived = asyncio.Event(), asyncio.Event()

    async def observe(seconds: float) -> None:
        if activity.info().activity_type == "promote_canary_step":
            deploying.set()
            await arrived.wait()

    monkeypatch.setattr(train_activities, "_observe", observe)
    setup.adapters.cd.set_health("billing-api", "Healthy")
    with temporal_env.auto_time_skipping_disabled():
        async with worker_factory():
            train = await start_prod_train(temporal_env, setup)
            await train.signal("merged", {"work_item_key": "northwind/billing-api#1", "sha": "a1"})
            await train.signal("depart_now", {"by": "augustin"})
            await wait_until_state(train, "status_query", lambda s: s["status"] == "awaiting_approval")
            await train.signal("approve", {"by": "marie"})
            await asyncio.wait_for(deploying.wait(), timeout=30)
            await end_running_trains(Listing(temporal_env.client, train.id))
            arrived.set()
            await asyncio.wait_for(train.result(), timeout=60)
    (release,) = await _releases()
    assert release.status == "done", release.verdict


# ───────────────────────── at the worker's start ─────────────────────────


@pytest.fixture
def a_hook_that_fails() -> Iterator[None]:
    async def broken(client: Any) -> None:
        raise RuntimeError("its database is away")

    ours = worker_parts.declared_worker_parts()[NAME]
    worker_parts.forget(NAME)
    worker_parts.declare_worker_parts("broken-at-start", lambda: worker_parts.WorkerParts(on_start=broken))
    worker_parts.declare_worker_parts(NAME, ours)
    try:
        yield
    finally:
        worker_parts.forget("broken-at-start")


@pytest.mark.usefixtures("a_hook_that_fails")
async def test_a_worker_that_starts_ends_the_trains_whatever_another_hook_does() -> None:
    from tranibor_orchestrator.worker import run_start_hooks

    client = Listing(None)
    assert await run_start_hooks(client) == [NAME], "a failed hook is logged, the others run"
    assert client.queries == [RUNNING]
