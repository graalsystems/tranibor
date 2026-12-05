"""A person is told when runs wait for their offline runner (S89-55, ADR 0262 §6).

An offer nobody claims waits for its queue bound. While every machine of the owner's runner is offline, the
platform's sweep says so once an hour per runner: one notice that names the runs that wait and the time each
has left before its queue timeout. The notice goes to a sink (`outpost_runs.set_notice_sink`): Web Push is
that sink once S89-45 lands; until then the default sink writes the log line.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient
from tranibor_api.db.models import OutpostInstance
from tranibor_api.outposts import rendezvous
from tranibor_api.services import outpost_runs

from .conftest import login, without_postgres
from .kits import outpost_daemon as daemon_kit
from .kits import outpost_runs as runs_kit
from .kits import outposts as kit
from .kits.outpost_runs import ADA, BOB


class Sink:
    def __init__(self) -> None:
        self.notices: list[outpost_runs.WaitingNotice] = []

    async def send(self, notice: outpost_runs.WaitingNotice) -> None:
        self.notices.append(notice)


@pytest.fixture(autouse=True)
def door(monkeypatch: pytest.MonkeyPatch) -> kit.Door:
    daemon_kit.key_wrapper(monkeypatch)
    door = kit.switch_on(monkeypatch)
    kit.configure(monkeypatch, personal_runners="on")
    return door


@pytest.fixture
def sink(monkeypatch: pytest.MonkeyPatch) -> Sink:
    sink = Sink()
    monkeypatch.setattr(outpost_runs, "_sink", sink)
    return sink


async def _seen(daemon: daemon_kit.Daemon, owner_id: str, ago: timedelta) -> None:
    runner = await runs_kit.runner_of(owner_id)
    await daemon_kit.change(
        OutpostInstance, daemon.instance_id, runner.slug, last_seen_at=datetime.now(UTC) - ago
    )


async def _offline(daemon: daemon_kit.Daemon, owner_id: str) -> None:
    """The machine last polled long ago: the lid is closed."""
    await _seen(daemon, owner_id, timedelta(hours=1))


async def _online(daemon: daemon_kit.Daemon, owner_id: str) -> None:
    await _seen(daemon, owner_id, timedelta())


async def _runner_with_runs(
    client: AsyncClient, count: int, *, offline: bool = True
) -> list[runs_kit.PersonalRun]:
    daemon = await runs_kit.runner_daemon(client)
    runs = [await runs_kit.a_run_of() for _ in range(count)]
    for run in runs:
        await runs_kit.offer(run, queue_minutes=90)
    # A machine that polled a moment ago is online; one that polled an hour ago is not.
    await (_offline if offline else _online)(daemon, runs[0].owner_id)
    return runs


async def test_one_notice_names_the_runs_that_wait_and_their_time_left(
    client: AsyncClient, org: str, sink: Sink
) -> None:
    await login(client, ADA)
    first, second = await _runner_with_runs(client, 2)

    await rendezvous.sweep()

    (notice,) = sink.notices
    assert notice.owner_user_id == first.owner_id
    assert {run.run_id for run in notice.runs} == {first.id, second.id}
    assert {run.work_item_key for run in notice.runs} == {first.work_item_key, second.work_item_key}
    for run in notice.runs:
        assert timedelta(minutes=88) <= run.time_left <= timedelta(minutes=90)
    assert first.work_item_key in notice.line and second.work_item_key in notice.line
    assert "1 h 30 min" in notice.line, "the time left is rounded up to the minute"


async def test_a_second_sweep_within_the_hour_says_nothing_and_one_after_it_says_it_again(
    client: AsyncClient, org: str, sink: Sink
) -> None:
    await login(client, ADA)
    (run,) = await _runner_with_runs(client, 1)
    start = datetime.now(UTC)

    await rendezvous.sweep(start)
    await rendezvous.sweep(start + timedelta(minutes=30))
    await rendezvous.sweep(start + timedelta(minutes=59))
    assert len(sink.notices) == 1

    await rendezvous.sweep(start + timedelta(minutes=61))
    assert len(sink.notices) == 2
    (waiting,) = sink.notices[1].runs
    assert waiting.run_id == run.id
    assert waiting.time_left < sink.notices[0].runs[0].time_left - timedelta(minutes=55)


async def test_a_runner_that_is_online_or_has_nothing_waiting_says_nothing(
    client: AsyncClient, org: str, sink: Sink
) -> None:
    await login(client, ADA)
    online = await _runner_with_runs(client, 1, offline=False)
    await rendezvous.sweep()
    assert sink.notices == [], "a machine polled a moment ago: it will claim the run"

    await runs_kit.change_offer(online[0].id, online[0].owner_id, state="cancelled")
    await rendezvous.sweep(datetime.now(UTC) + timedelta(hours=2))
    assert sink.notices == [], "nothing waits: the offer was withdrawn"


async def test_a_run_past_its_queue_bound_is_not_named(client: AsyncClient, org: str, sink: Sink) -> None:
    await login(client, ADA)
    (run,) = await _runner_with_runs(client, 1)

    await rendezvous.sweep(datetime.now(UTC) + timedelta(minutes=91))

    assert sink.notices == [], f"{run.id} expired at its bound: there is nothing left to wait for"


async def test_each_runner_has_its_own_hour(client: AsyncClient, org: str, sink: Sink) -> None:
    await login(client, ADA)
    ada_runs = await _runner_with_runs(client, 1)
    await login(client, BOB)
    bob_runs = await _runner_with_runs_of(client, BOB)

    await rendezvous.sweep()

    assert sorted(n.owner_user_id for n in sink.notices) == sorted([ada_runs[0].owner_id, bob_runs.owner_id])
    for notice in sink.notices:
        assert all(run.run_id in {ada_runs[0].id, bob_runs.id} for run in notice.runs)
    assert len(sink.notices) == 2


async def _runner_with_runs_of(client: AsyncClient, email: str) -> runs_kit.PersonalRun:
    daemon = await runs_kit.runner_daemon(client)
    run = await runs_kit.a_run_of(email)
    await runs_kit.offer(run, queue_minutes=90)
    await _offline(daemon, run.owner_id)
    return run


@pytest.fixture
async def pg_client(
    door: kit.Door, pg_app: Any, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[AsyncClient]:
    """The application on the migrated schema, as the application role; the organisation `northwind`."""
    from tranibor_api.config import reset_settings_cache
    from tranibor_api.db.models import Organization
    from tranibor_api.db.session import session_scope

    monkeypatch.setenv("TRANIBOR_OIDC_DEFAULT_ORG", kit.ORG)
    reset_settings_cache()
    async with session_scope(orgs="*") as session:
        session.add(Organization(slug=kit.ORG, name="Northwind"))
    async with AsyncClient(transport=ASGITransport(app=pg_app), base_url="http://test") as http:
        yield http


@without_postgres
async def test_on_postgres_the_sweep_tells_the_owner_once_under_row_level_security(
    pg_client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The sweep reads the offers of a personal runner and takes the hour on its row under the platform's
    scope, with the policies of `outposts` and `outpost_runs` in force."""
    sink = Sink()
    monkeypatch.setattr(outpost_runs, "_sink", sink)
    await login(pg_client, ADA)
    (run,) = await _runner_with_runs(pg_client, 1)
    start = datetime.now(UTC)

    await rendezvous.sweep(start)
    await rendezvous.sweep(start + timedelta(minutes=10))

    (notice,) = sink.notices
    assert [each.run_id for each in notice.runs] == [run.id]
    assert (await runs_kit.runner_of(run.owner_id)).runs_noticed_at is not None
