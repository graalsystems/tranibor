# SPDX-License-Identifier: Apache-2.0
"""When each opened host was last called: noted by the transport, written apart, read by whoever decides."""

from __future__ import annotations

import pathlib
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from alembic import command
from alembic.config import Config
from httpx import AsyncClient
from sqlalchemy import create_engine, text
from tranibor_api.config import get_settings

from .egress_support import ORG, as_person, rules_in_db

REVISION = "5d1f8b3c9e27"


@pytest.fixture(autouse=True)
def _nothing_noted_before() -> None:
    from tranibor_core.egress import take_calls

    take_calls()


async def _open(client: AsyncClient, host: str, *used_by: str) -> None:
    body = {"host": host, "used_by": list(used_by) or ["api"]}
    created = await client.post(f"{ORG}/egress/rules", json=body)
    assert created.status_code == 201, created.text


async def _call(url: str, family: str = "api") -> None:
    """A guarded call under the organisation's own list, as every caller of the platform makes it."""
    from sqlalchemy import select
    from tranibor_adapters.http.egress import guarded
    from tranibor_api.db.models import Organization
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.egress import egress_scope

    async with session_scope() as session:
        organisation = (
            await session.execute(select(Organization).where(Organization.slug == "northwind"))
        ).scalar_one()
        async with egress_scope(session, organisation, family, "test"):
            inner = httpx.MockTransport(lambda _request: httpx.Response(200))
            async with httpx.AsyncClient(transport=guarded(inner)) as caller:
                await caller.get(url)


async def _overview(client: AsyncClient) -> dict[str, dict[str, Any]]:
    return {r["host"]: r for r in (await client.get(f"{ORG}/egress")).json()["rules"]}


async def test_a_call_dates_its_host_and_a_host_nobody_calls_says_since_when(
    client: AsyncClient, admin: str
) -> None:
    from tranibor_api.services.egress_calls import write_calls

    await _open(client, "*.example.test")
    await _open(client, "quiet.example.org")
    changed = {row.host: row.updated_at for row in await rules_in_db()}
    await _call("https://a.example.test/x")
    assert (await _overview(client))["*.example.test"]["last_called_at"] is None, "noted, not written yet"
    assert await write_calls() == 1
    assert await write_calls() == 0, "nothing new: nothing written"

    rules = await _overview(client)
    assert rules["*.example.test"]["last_called_at"]
    assert rules["quiet.example.org"]["last_called_at"] is None
    assert rules["quiet.example.org"]["calls_recorded_since"]
    assert {row.host: row.updated_at for row in await rules_in_db()} == changed, "a call is not a change"

    async with as_person(client, "dev@northwind.dev", "contributor") as dev:
        read = await _overview(dev)
    assert all(r["last_called_at"] is None and r["calls_recorded_since"] is None for r in read.values())


async def test_a_refused_call_and_a_late_replica_do_not_move_the_date(
    client: AsyncClient, admin: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_api.services import egress_calls
    from tranibor_core.egress import AllowedRule, EgressPolicy, EgressRefusedError, take_calls, use_policy

    with use_policy(EgressPolicy(org="northwind", rules=(AllowedRule("ok.example.test"),))):
        from tranibor_core.egress import check_current

        with pytest.raises(EgressRefusedError):
            check_current("other.example.test")
        assert take_calls() == {}
        check_current("ok.example.test")
    assert list(take_calls()) == [("northwind", "ok.example.test")], "a git clone is a call too"

    await _open(client, "ok.example.test")
    now = datetime.now(UTC)
    for at in (now, now - timedelta(hours=1)):
        monkeypatch.setattr(egress_calls, "take_calls", lambda at=at: {("northwind", "ok.example.test"): at})
        await egress_calls.write_calls()
    (row,) = await rules_in_db()
    assert row.last_called_at.replace(tzinfo=UTC) == now


async def test_the_runs_calls_count_for_a_host_opened_to_them(client: AsyncClient, admin: str) -> None:
    """The agents call from their own pods: their proxy's counters say when."""
    from tranibor_api.services.egress_calls import last_call
    from tranibor_core.egress import AllowedRule

    old, new = datetime(2026, 1, 1, tzinfo=UTC), datetime(2026, 1, 2, tzinfo=UTC)
    runs = [("pypi.org", 443, new), ("other.test", 443, new)]
    assert last_call(AllowedRule("pypi.org", used_by=("api", "runners")), old, runs) == new
    assert last_call(AllowedRule("pypi.org", used_by=("api",)), old, runs) == old
    assert last_call(AllowedRule("quiet.test", used_by=("runners",)), None, runs) is None


async def test_what_could_not_be_written_waits_for_the_next_time(
    client: AsyncClient, admin: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_api.services import egress_calls
    from tranibor_core.egress import put_back_calls, take_calls

    await _open(client, "ok.example.test")
    await _call("https://ok.example.test/x")
    with monkeypatch.context() as broken:

        def no_database(**_: Any) -> Any:
            raise ConnectionError("the database is away")

        broken.setattr(egress_calls, "session_scope", no_database)
        with pytest.raises(ConnectionError):
            await egress_calls.write_calls()
    assert await egress_calls.write_calls() == 1

    key, now = ("northwind", "ok.example.test"), datetime.now(UTC)
    put_back_calls({key: now})
    put_back_calls({key: now - timedelta(hours=1)})
    assert take_calls() == {key: now}, "a later call is not covered by an older one"


async def test_the_dates_are_written_when_the_process_stops(monkeypatch: pytest.MonkeyPatch) -> None:
    import asyncio

    from tranibor_api.services import egress_calls

    written: list[int] = []

    async def write() -> int:
        written.append(1)
        return 1

    monkeypatch.setattr(egress_calls, "write_calls", write)
    loop = asyncio.create_task(egress_calls.write_calls_forever(3600))
    await asyncio.sleep(0)
    loop.cancel()
    with pytest.raises(asyncio.CancelledError):
        await loop
    assert written == [1]


def test_the_rules_that_exist_are_recorded_from_the_migration_on(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    api = pathlib.Path(__file__).resolve().parents[1]
    config = Config(str(api / "alembic.ini"))
    config.set_main_option("script_location", str(api / "src" / "tranibor_api" / "migrations"))
    monkeypatch.setenv("TRANIBOR_DATABASE_URL", f"sqlite+aiosqlite:///{tmp_path / 'migrated.db'}")
    get_settings.cache_clear()
    try:
        command.upgrade(config, f"{REVISION}-1")
        engine = create_engine(f"sqlite:///{tmp_path / 'migrated.db'}")
        with engine.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO org_egress_rules (id, org_id, host, ports, used_by, status, reason, origin, "
                    "created_at, updated_at) VALUES ('r1', 'o1', 'x.test', '[443]', '[\"api\"]', 'allowed', "
                    "'', 'manual', '2026-01-01', '2026-01-01')"
                )
            )
        command.upgrade(config, REVISION)
        with engine.connect() as connection:
            row = connection.execute(
                text("SELECT last_called_at, calls_recorded_since FROM org_egress_rules")
            ).one()
        command.downgrade(config, f"{REVISION}-1")
        with engine.connect() as connection:
            columns = {r[1] for r in connection.execute(text("PRAGMA table_info(org_egress_rules)"))}
    finally:
        get_settings.cache_clear()
    assert row.last_called_at is None and str(row.calls_recorded_since) > "2026-01-01"
    assert not columns & {"last_called_at", "calls_recorded_since"}
