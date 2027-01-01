# SPDX-License-Identifier: Apache-2.0
"""The pass as a workflow (S112-43): a real Temporal server, the orchestrator's workers, the API's database.

`TRANIBOR_RECORD_ROLLOUT_HISTORY=1` archives the history of the first test into `tests/replay/histories/`."""

from __future__ import annotations

import asyncio
import json
import os
import socket
from collections.abc import AsyncIterator, Callable
from pathlib import Path
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from .kits import app_fleet as kit

pytestmark = pytest.mark.slow

QUEUE = "tranibor-rollout-test"
HISTORY = Path(__file__).resolve().parents[3] / "tests" / "replay" / "histories" / "app-rollout-S112-43.json"


@pytest.fixture
async def temporal_server() -> AsyncIterator[Any]:
    from tranibor_api.temporal import FakeTemporal, set_temporal
    from tranibor_testkit.temporal_dev import start_local_dev_server

    env = await start_local_dev_server()
    try:
        yield env
    finally:
        set_temporal(FakeTemporal())
        await env.shutdown()


@pytest.fixture
async def desk(
    temporal_server: Any,  # first: its start can be slow, and the admin's session must be fresh after it
    client: AsyncClient,
    admin: str,
    tmp_path: Path,
) -> AsyncIterator[AsyncClient]:
    async with kit.fleet(client, tmp_path / "plugins") as signed_in:
        yield signed_in


def _gateway(server: Any, address: str | None = None) -> None:
    from tranibor_api.temporal import RealTemporal, set_temporal

    target = address or server.client.service_client.config.target_host
    set_temporal(RealTemporal(target, server.client.namespace, QUEUE))


def _workers(server: Any) -> Any:
    from tranibor_orchestrator.extension_parts import all_activities, all_workflows
    from tranibor_orchestrator.testing import workers_by_queue

    return workers_by_queue(
        server.client,
        activities=all_activities(),
        workflows=all_workflows(),
        workflow_queue=QUEUE,
        deadlock_seconds=20,
    )


async def _until(said: Callable[[], Any], what: str) -> Any:
    for _ in range(600):
        found = await said()
        if found:
            return found
        await asyncio.sleep(0.1)
    raise AssertionError(f"never: {what}")


async def _status(desk: AsyncClient, rollout_id: str, wanted: str) -> dict[str, Any]:
    async def said() -> dict[str, Any] | None:
        now = await kit.read(desk, rollout_id)
        return now if now["status"] == wanted else None

    return dict(await _until(said, wanted))


def _workflow_of(rollout_id: str) -> str:
    return f"app-rollout-northwind/{rollout_id}"


async def test_it_survives_a_worker_restart(desk: AsyncClient, temporal_server: Any) -> None:
    kit.declare_fleet()
    for n in range(8):
        await kit.make(desk, f"shop-{n}")
    await kit.upgrade(desk)
    _gateway(temporal_server)

    async with _workers(temporal_server):
        rollout = await kit.start(desk, first=["shop-3"])
        now = await _status(desk, rollout["id"], "waiting")
        assert now["counts"]["done"] == 1
    # No worker: the answer is kept for the one that comes back.
    assert (await kit.control(desk, rollout["id"], "continue")).status_code == 202
    async with _workers(temporal_server):
        now = await _status(desk, rollout["id"], "done")
        handle = temporal_server.client.get_workflow_handle(_workflow_of(rollout["id"]))
        assert await handle.result() == {"status": "done"}
        history = await handle.fetch_history()
    assert now["counts"]["done"] == 8
    if os.environ.get("TRANIBOR_RECORD_ROLLOUT_HISTORY"):
        HISTORY.write_text(json.dumps(json.loads(history.to_json()), indent=1) + "\n", encoding="utf-8")


async def test_a_lost_start_is_made_again(desk: AsyncClient, temporal_server: Any) -> None:
    from tranibor_orchestrator import train_client
    from tranibor_orchestrator.worker import start_app_rollouts

    await kit.make(desk, "acme")
    await kit.upgrade(desk)
    with socket.socket() as taken:
        taken.bind(("127.0.0.1", 0))
        closed = f"127.0.0.1:{taken.getsockname()[1]}"
    _gateway(temporal_server, closed)
    rollout = await kit.start(desk)
    assert rollout["status"] == "planned"

    _gateway(temporal_server)
    async with _workers(temporal_server):
        # What the worker does when it starts; its own connection is the test's server.
        with pytest.MonkeyPatch.context() as patched:
            patched.setattr(train_client, "start_workflow_once", _start_once(temporal_server))
            assert await start_app_rollouts() == [rollout["id"]]
        await _status(desk, rollout["id"], "done")
    assert (await kit.held("acme"))["version"] == "1.1.0"


def _start_once(server: Any) -> Any:
    async def start(name: str, workflow_id: str, payload: dict[str, Any], **_: Any) -> bool:
        await server.client.start_workflow(name, payload, id=workflow_id, task_queue=QUEUE)
        return True

    return start


async def test_reading_a_rollout_starts_the_pass_that_was_lost(
    desk: AsyncClient, temporal_server: Any
) -> None:
    await kit.make(desk, "acme")
    await kit.upgrade(desk)
    with socket.socket() as taken:
        taken.bind(("127.0.0.1", 0))
        _gateway(temporal_server, f"127.0.0.1:{taken.getsockname()[1]}")
    rollout = await kit.start(desk)

    _gateway(temporal_server)
    async with _workers(temporal_server):
        await _status(desk, rollout["id"], "done")


async def test_work_in_progress_ends_under_its_own_definition(
    desk: AsyncClient, temporal_server: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_adapters.fakes.tracker import FakeTracker
    from tranibor_api.db.models import HumanRequest, WorkItem
    from tranibor_api.db.session import session_scope

    # The fake tracker keeps its items in one process's memory: the item the API made is not in the one
    # the activities build, and mirroring a state there is not what is under test.
    built = FakeTracker.__init__

    def with_every_item(self: Any, *args: Any, **more: Any) -> None:
        built(self, *args, **more)

        class Items(dict):  # type: ignore[type-arg]
            def __missing__(items, key: str) -> Any:  # noqa: N805
                items[key] = items.pop(self.seed(key))
                return items[key]

            def __contains__(items, key: object) -> bool:  # noqa: N805
                return True

        self.items = Items(self.items)

    monkeypatch.setattr(FakeTracker, "__init__", with_every_item)
    made = await kit.make(desk, "acme")
    project = made["project"]["id"]
    await kit.upgrade(desk)
    _gateway(temporal_server)

    async def opened(title: str) -> str:
        asked = await desk.post(
            f"/api/v1/projects/{project}/work-items",
            json={"title": title, "workflow": "request", "fields": {"number": "1"}},
        )
        assert asked.status_code == 201, asked.text
        item = str(asked.json()["id"])

        async def waits() -> bool:
            async with session_scope(orgs="*") as session:
                found = await session.execute(
                    select(HumanRequest.id).where(HumanRequest.work_item_id == item)
                )
                return found.first() is not None

        await _until(waits, "a decision asked")
        return item

    async def decided(item: str) -> str:
        said = await desk.post(f"/api/v1/work-items/{item}/decisions", json={"kind": "approve"})
        assert said.status_code == 202, said.text

        async def closed() -> str | None:
            async with session_scope(orgs="*") as session:
                row = await session.get(WorkItem, item)
                assert row is not None
                return row.state if row.closed_at is not None else None

        return str(await _until(closed, "the item closed"))

    async with _workers(temporal_server):
        before = await opened("Begun before")
        rollout = await kit.start(desk)
        await _status(desk, rollout["id"], "done")
        assert "t-answer" in (await kit.held("acme"))["workflows"]["request"]
        after = await opened("Begun after")

        assert await decided(before) == "handled"  # the definition it began with
        assert await decided(after) == "answered"
