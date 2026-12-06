"""A person is told when runs wait for their offline runner (S89-55, ADR 0262 §6).

An offer nobody claims waits for its queue bound. While every machine of the owner's runner is offline, the
platform's sweep says so once an hour per runner: one notice that names the runs that wait and the time each
has left before its queue timeout. The notice goes to a sink (`outpost_runs.set_notice_sink`): Web Push is
that sink once S89-45 lands; until then the default sink writes the log line.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient
from tranibor_api.db.models import Outpost, OutpostInstance
from tranibor_api.db.session import in_platform_scope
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


class RaisingSink(Sink):
    """A sink that fails the first `failures` times it is asked."""

    def __init__(self, failures: int = 1) -> None:
        super().__init__()
        self.failures = failures

    async def send(self, notice: outpost_runs.WaitingNotice) -> None:
        if self.failures > 0:
            self.failures -= 1
            raise RuntimeError("push service down")
        await super().send(notice)


async def _notify(owner_id: str, at: datetime) -> outpost_runs.WaitingNotice | None:
    """`notify_waiting` called directly (offline), in a scope of its own, committed."""
    runner = await runs_kit.runner_of(owner_id)
    async with rendezvous.in_scope(runner.id) as scope:
        assert scope is not None
        async with in_platform_scope(scope.session):
            return await outpost_runs.notify_waiting(scope.session, runner.id, at, online=False)


async def test_a_sink_that_raises_gives_the_hour_back_and_the_next_sweep_tells_again(
    client: AsyncClient, org: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    sink = RaisingSink(failures=1)
    monkeypatch.setattr(outpost_runs, "_sink", sink)
    await login(client, ADA)
    (run,) = await _runner_with_runs(client, 1)
    start = datetime.now(UTC)

    await rendezvous.sweep(start)  # no exception escapes the sweep

    assert sink.notices == []
    assert (await runs_kit.runner_of(run.owner_id)).runs_noticed_at is None, "the hour was given back"

    await rendezvous.sweep(start + timedelta(minutes=5))
    (notice,) = sink.notices
    assert [each.run_id for each in notice.runs] == [run.id]


async def test_the_notice_goes_out_only_once_the_hour_is_committed(
    client: AsyncClient, org: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A later statement of the sweep failing would roll the hour back after a send, and the next sweep
    would send the notice again: so the send follows the commit, seen here from another session."""
    seen: list[datetime | None] = []

    class Looking(Sink):
        async def send(self, notice: outpost_runs.WaitingNotice) -> None:
            seen.append((await runs_kit.runner_of(notice.owner_user_id)).runs_noticed_at)
            await super().send(notice)

    sink = Looking()
    monkeypatch.setattr(outpost_runs, "_sink", sink)
    await login(client, ADA)
    await _runner_with_runs(client, 1)

    await rendezvous.sweep()

    assert len(sink.notices) == 1
    assert seen[0] is not None, "the hour was not yet visible to another session when the notice went out"


async def test_the_state_filter_alone_keeps_a_withdrawn_offer_out_of_the_notice(
    client: AsyncClient, org: str, sink: Sink
) -> None:
    await login(client, ADA)
    (run,) = await _runner_with_runs(client, 1)
    await runs_kit.change_offer(run.id, run.owner_id, state="cancelled")

    assert await _notify(run.owner_id, datetime.now(UTC)) is None


async def test_the_queue_bound_alone_keeps_an_overdue_offer_out_of_the_notice(
    client: AsyncClient, org: str, sink: Sink
) -> None:
    """Called directly, so the sweep's own lapse of the offer does not hide the bound's filter."""
    await login(client, ADA)
    (run,) = await _runner_with_runs(client, 1)

    assert await _notify(run.owner_id, datetime.now(UTC) + timedelta(minutes=91)) is None
    assert await _notify(run.owner_id, datetime.now(UTC) + timedelta(minutes=80)) is not None


async def test_an_organisation_outpost_is_never_noticed(client: AsyncClient, org: str, sink: Sink) -> None:
    from sqlalchemy import update
    from tranibor_api.db.session import session_scope

    await login(client, ADA)
    (run,) = await _runner_with_runs(client, 1)
    runner = await runs_kit.runner_of(run.owner_id)
    async with session_scope(orgs="*") as session:
        await session.execute(update(Outpost).where(Outpost.id == runner.id).values(owner_user_id=None))

    await rendezvous.sweep()
    assert sink.notices == []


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


async def _set_noticed_at(owner_id: str, value: datetime | None) -> None:
    from sqlalchemy import update
    from tranibor_api.db.session import session_scope

    runner = await runs_kit.runner_of(owner_id)
    async with session_scope(orgs="*") as session:
        await session.execute(update(Outpost).where(Outpost.id == runner.id).values(runs_noticed_at=value))


@without_postgres
async def test_on_postgres_a_notice_an_hour_after_an_earlier_one_is_taken_and_recorded(
    pg_client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`runs_noticed_at IS $1` is not PostgreSQL: the compare-and-set must be null-safe when an earlier notice
    exists, which is every notice but the first."""
    sink = Sink()
    monkeypatch.setattr(outpost_runs, "_sink", sink)
    await login(pg_client, ADA)
    (run,) = await _runner_with_runs(pg_client, 1)
    now = datetime.now(UTC)
    await _set_noticed_at(run.owner_id, now - timedelta(hours=2))

    await rendezvous.sweep(now)

    assert len(sink.notices) == 1
    taken = (await runs_kit.runner_of(run.owner_id)).runs_noticed_at
    assert abs(taken.replace(tzinfo=UTC) - now) < timedelta(seconds=1)


@without_postgres
async def test_on_postgres_replicas_that_sweep_together_send_one_notice(
    pg_client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    sink = Sink()
    monkeypatch.setattr(outpost_runs, "_sink", sink)
    await login(pg_client, ADA)
    (run,) = await _runner_with_runs(pg_client, 1)
    now = datetime.now(UTC)
    await _set_noticed_at(run.owner_id, now - timedelta(hours=2))

    await asyncio.gather(*(rendezvous.sweep(now) for _ in range(4)))

    assert len(sink.notices) == 1


class _RaceLost:
    """A session whose `UPDATE outposts` is preceded by another replica's committed write of the hour."""

    def __init__(self, session: Any, other_replica: Any) -> None:
        self._session = session
        self._other_replica = other_replica
        self.raced = False

    def __getattr__(self, name: str) -> Any:
        return getattr(self._session, name)

    async def execute(self, statement: Any, *args: Any, **kwargs: Any) -> Any:
        from sqlalchemy.sql.dml import Update

        if isinstance(statement, Update) and statement.table.name == "outposts" and not self.raced:
            self.raced = True
            await self._other_replica()
        return await self._session.execute(statement, *args, **kwargs)


@without_postgres
async def test_on_postgres_a_replica_that_lost_the_race_for_the_hour_sends_nothing(
    pg_client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The race the sweep's compare-and-set decides: this replica read the old hour, and another committed
    its notice before this one's UPDATE. The UPDATE then matches no row, and nothing is returned to send.
    (Four sweeps gathered in one test run one after another, the first one's commit already in view of the
    others; this one places the other replica's write between the read and the write.)"""
    sink = Sink()
    monkeypatch.setattr(outpost_runs, "_sink", sink)
    await login(pg_client, ADA)
    (run,) = await _runner_with_runs(pg_client, 1)
    runner = await runs_kit.runner_of(run.owner_id)
    now = datetime.now(UTC)
    earlier = now - timedelta(hours=2)
    await _set_noticed_at(run.owner_id, earlier)

    async def the_other_replica_takes_the_hour() -> None:
        await _set_noticed_at(run.owner_id, now)

    async with rendezvous.in_scope(runner.id) as scope:
        assert scope is not None
        async with in_platform_scope(scope.session):
            racing = _RaceLost(scope.session, the_other_replica_takes_the_hour)
            notice = await outpost_runs.notify_waiting(racing, runner.id, now, online=False)  # type: ignore[arg-type]

    assert racing.raced
    assert notice is None
