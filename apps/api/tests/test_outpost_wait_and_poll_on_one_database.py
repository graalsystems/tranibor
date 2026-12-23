"""A call that waits for an outpost's claim and the poll that claims it share one database (#3647).

The poll writes to claim: a request that still held its transaction while it waited would keep SQLite's one
writer (and, on PostgreSQL, a pooled connection) from the very poll it waits for. So a waiting request holds
nothing. `test_broker_via_outpost_postgres` holds the same of a run's call on PostgreSQL; this runs on the
default SQLite file, for a discovery and for a run's call.
"""

from __future__ import annotations

import asyncio
import time
from typing import Any

import pytest
from httpx import AsyncClient

from .kits import outpost_daemon as daemon_kit
from .kits import outpost_route as route
from .kits import outposts as kit
from .kits.outpost_daemon import Daemon


@pytest.fixture(autouse=True)
def door(monkeypatch: pytest.MonkeyPatch) -> kit.Door:
    return route.switch_on(monkeypatch)


async def _serve_once_nothing_is_held(
    client: AsyncClient, daemon: Daemon, fake: Any, waiting: asyncio.Task[Any]
) -> Any:
    """Once the request waits, it holds no connection; then the instance polls, claims and answers, on the
    same database. Returns the request's response."""
    from tranibor_api.db.session import get_engine
    from tranibor_api.outposts import rendezvous

    pool = get_engine().pool
    deadline = time.monotonic() + 10
    while not (rendezvous.waiters().waiting() == 1 and pool.checkedout() == 0):  # type: ignore[attr-defined]
        assert not waiting.done(), f"it did not wait: {waiting.result().text}"
        assert time.monotonic() < deadline, "the request holds its connection while it waits"
        await asyncio.sleep(0.01)
    [call] = await daemon.calls(client, endpoints=fake.aliases, capacity=8)
    made = await fake.make(call)
    assert made.answer is not None, made
    sent = await daemon.answer(client, call, **made.answer)
    assert sent.status_code == 200, sent.text
    return await waiting


async def test_a_discovery_that_waits_lets_the_poll_claim_it(
    client: AsyncClient,
    project: dict[str, Any],  # `project` signs the administrator in
) -> None:
    fake = route.outpost()
    daemon = await daemon_kit.approved(client)
    await route.seen(client, daemon, fake)
    await route.declare(client)

    discovering = asyncio.create_task(client.post(f"{route.ORG}/connectors/{route.CONNECTOR}/discover"))
    try:
        discovered = await _serve_once_nothing_is_held(client, daemon, fake, discovering)
    finally:
        discovering.cancel()

    assert discovered.status_code == 200, discovered.text


async def test_a_runs_call_that_waits_lets_the_poll_claim_it(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    fake = route.outpost()
    daemon, headers = await route.prepared(client, project, fake)

    calling = asyncio.create_task(
        client.post(f"{route.BASE}/{route.CONNECTOR}__search_issues", headers=headers, json={"query": "door"})
    )
    try:
        answered = await _serve_once_nothing_is_held(client, daemon, fake, calling)
    finally:
        calling.cancel()

    assert answered.status_code == 200, answered.text
