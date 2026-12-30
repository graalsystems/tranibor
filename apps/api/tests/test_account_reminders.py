"""A person is told once, five days before a connected account ends (S100-23, ADR 0388)."""

# ruff: noqa: F811 - a fixture imported from another module is redefined by the parameter that names it

from __future__ import annotations

import asyncio
from contextlib import suppress
from datetime import timedelta
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from tranibor_adapters.fakes.oauth_provider import FakeOAuthProvider
from tranibor_core import utcnow

from .kits.assistant_install import offline  # noqa: F401
from .kits.connected_accounts import (  # noqa: F401 - fixtures imported for their use here
    _consent,
    _declare,
    provider,
    sealed_store,
)
from .kits.personal_notices import Recorder, _channels, _deliver, _rows
from .kits.user_exchange import source  # noqa: F401
from .test_agent_sessions import upstream  # noqa: F401

DAY = 24 * 3600


@pytest.fixture(autouse=True)
def _reset() -> Any:
    from tranibor_api.services import account_reminders, personal_notices

    account_reminders.forget_the_last_sweep()
    yield
    account_reminders.forget_the_last_sweep()
    personal_notices.set_channels(None)


async def _connected(client: AsyncClient, provider: FakeOAuthProvider, *, days: int = 60) -> None:
    provider.refreshing, provider.access_ttl_s = False, days * DAY
    await _declare(client)
    await _consent(client, provider, [])


async def _sweep(**later: float) -> int:
    from tranibor_api.db.session import ALL_ORGS, session_scope
    from tranibor_api.services import account_reminders

    async with session_scope(orgs=ALL_ORGS) as session:
        return await account_reminders.sweep(session, now=utcnow() + timedelta(**later))


async def _tell_on(channel: Recorder) -> None:
    from tranibor_api.db.models import Organization
    from tranibor_api.db.session import ALL_ORGS, session_scope

    _channels(teams=channel)
    async with session_scope(orgs=ALL_ORGS) as session:
        organisation = (
            await session.execute(select(Organization).where(Organization.slug == "northwind"))
        ).scalar_one()
        organisation.settings = {**(organisation.settings or {}), "notice_connectors": ["teams"]}


async def test_the_person_is_told_once_before_their_account_ends(
    client: AsyncClient, project: dict[str, Any], source: Any, provider: FakeOAuthProvider, sealed_store: None
) -> None:
    await _connected(client, provider)
    teams = Recorder()
    await _tell_on(teams)
    assert await _sweep(days=54) == 0, "nothing five days and more before the end"
    assert await _sweep(days=56) == 1
    assert await _sweep(days=57) == 0, "once per connection"

    assert (await _deliver())["sent"] == 1
    (told,) = teams.sent
    (account,) = (await client.get("/api/v1/me/connected-accounts")).json()["items"]
    assert told["title"] == "One of your connected accounts ends soon"
    assert told["line"] == f"fournisseur: connect it again before {account['ends_at'][:10]} to keep using it."
    assert told["url"].endswith("/me/connected-accounts/fournisseur/connect?org=northwind")


async def test_an_account_whose_source_renews_or_that_has_ended_is_not_told(
    client: AsyncClient, project: dict[str, Any], source: Any, provider: FakeOAuthProvider, sealed_store: None
) -> None:
    await _connected(client, provider)
    assert await _sweep(days=61) == 0, "it has ended: the console says reconnect"
    provider.refreshing, provider.access_ttl_s = True, 3600
    await _consent(client, provider, [])
    assert await _sweep() == 0, "the hour's token of a source that renews is no end the person must know"


async def test_the_shortest_connection_is_not_told_on_the_day_it_is_made(
    client: AsyncClient, project: dict[str, Any], source: Any, provider: FakeOAuthProvider, sealed_store: None
) -> None:
    await _connected(client, provider, days=7)
    assert await _sweep() == 0
    assert await _sweep(days=3) == 1


async def test_connecting_again_closes_the_notice_and_the_new_connection_has_its_own(
    client: AsyncClient, project: dict[str, Any], source: Any, provider: FakeOAuthProvider, sealed_store: None
) -> None:
    await _connected(client, provider)
    teams = Recorder()
    await _tell_on(teams)
    assert await _sweep(days=56) == 1
    provider.access_ttl_s = 90 * DAY
    await _consent(client, provider, [])
    assert (await _deliver())["moot"] == 1 and teams.sent == []
    assert await _sweep(days=86) == 1
    assert len({row.reference for row in await _rows()}) == 2


async def test_a_disconnected_account_is_not_told(
    client: AsyncClient, project: dict[str, Any], source: Any, provider: FakeOAuthProvider, sealed_store: None
) -> None:
    await _connected(client, provider)
    teams = Recorder()
    await _tell_on(teams)
    assert await _sweep(days=56) == 1
    gone = await client.delete("/api/v1/me/connected-accounts/fournisseur", params={"org": "northwind"})
    assert gone.status_code == 204
    assert (await _deliver())["moot"] == 1 and teams.sent == []


async def test_the_loop_sweeps_once_an_hour(
    client: AsyncClient, project: dict[str, Any], source: Any, provider: FakeOAuthProvider, sealed_store: None
) -> None:
    from tranibor_api.services import account_reminders

    await _connected(client, provider)
    start = utcnow()
    assert await account_reminders.sweep_when_due(now=start) == 0
    late = start + timedelta(days=56)
    assert await account_reminders.sweep_when_due(now=late) == 1
    await _consent(client, provider, [])
    provider.access_ttl_s = 61 * DAY
    await _consent(client, provider, [])
    soon = late + timedelta(minutes=59)
    assert await account_reminders.sweep_when_due(now=soon) == 0, "not before an hour"
    assert await account_reminders.sweep_when_due(now=late + timedelta(hours=2)) == 1


async def test_the_task_loop_runs_the_sweep(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    from tranibor_api.services import account_reminders, assistant_tasks

    swept = asyncio.Event()

    async def sweep() -> int:
        swept.set()
        return 0

    monkeypatch.setattr(account_reminders, "sweep_when_due", sweep)
    loop = asyncio.create_task(assistant_tasks.task_loop(3600))
    try:
        await asyncio.wait_for(swept.wait(), 30)
    finally:
        loop.cancel()
        with suppress(asyncio.CancelledError):
            await loop
