"""Several destinations of the audit export at once, supplied by an extension (ADR 0360)."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Iterator
from datetime import timedelta
from typing import Any

import pytest
from sqlalchemy import select
from tranibor_api import extensions
from tranibor_api.audit_export.destinations import (
    MAX_CONCURRENT,
    Backlog,
    DeliveryReport,
    Destination,
    DestinationRunner,
    DestinationSupervisor,
    backlog,
    cursors_at,
    declared,
    forget_cursors,
    retention_gates,
)
from tranibor_api.audit_export.sinks import FakeSink, Sink, SinkError
from tranibor_api.audit_retention import Pruner
from tranibor_api.config import Settings, get_settings
from tranibor_api.db.models import AuditExportCursor, Organization
from tranibor_api.db.session import session_scope

from .conftest import SUITE_ON_POSTGRES
from .kits.audit_export import T0, check_stream, write_chain

#: The chain is written by hand here, as in `test_audit_export.py`: on PostgreSQL the trigger numbers it, so
#: this file is SQLite's; the destinations on the trigger's chain are in `test_audit_export_postgres.py`.
pytestmark = pytest.mark.skipif(
    SUITE_ON_POSTGRES, reason="the chain is the trigger's on PostgreSQL: test_audit_export_postgres.py"
)


@pytest.fixture
async def orgs(app: Any) -> dict[str, str]:
    async with session_scope(orgs="*") as session:
        rows = [Organization(slug=slug, name=slug.upper()) for slug in ("a", "b")]
        session.add_all(rows)
        await session.flush()
        made = {row.slug: row.id for row in rows}
    for org_id in (*made.values(), None):
        await write_chain(org_id, 4)
    return made


@pytest.fixture
def declare() -> Iterator[Callable[[list[Destination]], None]]:
    """Declares the provider; the list it answers may change afterwards."""
    before = list(extensions._AUDIT_DESTINATIONS)
    extensions._AUDIT_DESTINATIONS.clear()

    def _declare(items: list[Destination]) -> None:
        async def provider(_session: Any) -> list[Destination]:
            return items

        extensions.declare_audit_destinations(provider)

    yield _declare
    extensions._AUDIT_DESTINATIONS[:] = before


def _opens(sink: Sink) -> Callable[[], Awaitable[Sink]]:
    async def _open() -> Sink:
        return sink

    return _open


def _settings(**changed: Any) -> Settings:
    return get_settings().model_copy(update=changed)


def _sent(sink: FakeSink, org: str) -> list[int]:
    return [event.seq for event in sink.delivered if event.org == org]


async def test_two_destinations_each_receive_their_chains_from_their_own_cursor(orgs: dict[str, str]) -> None:
    everything, only_a = FakeSink(), FakeSink()
    await DestinationRunner(Destination("d-all", _opens(everything), platform=True)).once()
    await DestinationRunner(Destination("d-a", _opens(only_a), orgs=("a",))).once()

    assert check_stream([e.as_json() for e in everything.delivered]) == {orgs["a"]: 4, orgs["b"]: 4, "": 4}
    assert check_stream([e.as_json() for e in only_a.delivered]) == {orgs["a"]: 4}


async def test_a_refused_delivery_is_told_and_does_not_move_the_other_destination(
    orgs: dict[str, str],
) -> None:
    told: list[DeliveryReport] = []

    async def tell(report: DeliveryReport) -> None:
        told.append(report)

    down, up = FakeSink(), FakeSink()
    down.fail(2)
    broken = DestinationRunner(Destination("d-down", _opens(down), orgs=("a", "b"), report=tell))
    await broken.once()
    await DestinationRunner(Destination("d-up", _opens(up), orgs=("a", "b"))).once()
    assert down.delivered == [] and len(up.delivered) == 8
    assert [label for label, _ in told[0].errors] == ["a", "b"] and told[0].shipped == 0

    await broken.once()
    assert len(down.delivered) == 8 and told[1].shipped == 8 and told[1].errors == ()
    await broken.once()
    assert len(told) == 2, "a pass with nothing to send tells nothing"


async def test_a_sink_that_cannot_be_opened_is_a_failed_delivery_and_is_told(orgs: dict[str, str]) -> None:
    told: list[DeliveryReport] = []

    async def tell(report: DeliveryReport) -> None:
        told.append(report)

    async def no_secret() -> Sink:
        raise SinkError("the secret cannot be read")

    result = await DestinationRunner(Destination("d", no_secret, report=tell)).once()
    assert result.failed == 1 and told[0].errors == (("", "the secret cannot be read"),)


async def test_a_filter_sends_what_it_selects_and_the_cursor_passes_the_rest(orgs: dict[str, str]) -> None:
    sink = FakeSink()
    even = Destination("d", _opens(sink), orgs=("a",), selects=lambda link: (link.seq or 0) % 2 == 0)
    await DestinationRunner(even).once()
    assert _sent(sink, "a") == [2, 4]
    async with session_scope(orgs="*") as session:
        assert (await backlog(session, "d", orgs=("a",), platform=False)) == Backlog(0, None)
        cursor = (
            await session.execute(select(AuditExportCursor).where(AuditExportCursor.sink == "d"))
        ).scalar_one()
        assert cursor.seq == 4


async def test_a_destination_starts_from_a_date_and_sends_again_from_one(orgs: dict[str, str]) -> None:
    sink = FakeSink()
    spec = Destination("d", _opens(sink), orgs=("a",))
    async with session_scope(orgs="*") as session:  # entry n was written at T0 + n seconds
        placed = await cursors_at(session, "d", orgs=("a",), platform=False, since=T0 + timedelta(seconds=3))
        assert placed == {"a": 2}
        behind = await backlog(session, "d", orgs=("a",), platform=False)
        assert behind.entries == 2 and behind.oldest is not None
    await DestinationRunner(spec).once()
    assert _sent(sink, "a") == [3, 4]

    async with session_scope(orgs="*") as session:
        await cursors_at(session, "d", orgs=("a",), platform=False, since=None)
    await DestinationRunner(spec).once()
    assert _sent(sink, "a") == [3, 4, 1, 2, 3, 4]

    async with session_scope(orgs="*") as session:
        await forget_cursors(session, "d")
        assert (await session.execute(select(AuditExportCursor))).first() is None


async def test_a_key_that_is_taken_is_refused(orgs: dict[str, str], declare: Any) -> None:
    sink = FakeSink()
    declare([Destination("siem", _opens(sink))])
    async with session_scope(orgs="*") as session:
        assert len(await declared(session, _settings(audit_export=False))) == 1
        with pytest.raises(ValueError, match="taken"):  # the deployment's own sink has that name
            await declared(session, _settings(audit_export=True, audit_export_name="siem"))


async def test_the_supervisor_follows_the_provider(orgs: dict[str, str], declare: Any) -> None:
    first, second = FakeSink(), FakeSink()
    items = [
        Destination("d-1", _opens(first), "v1", orgs=("a",)),
        Destination("d-2", _opens(second), orgs=("b",)),
    ]
    declare(items)
    supervisor = DestinationSupervisor(_settings())
    try:
        await supervisor.refresh()
        assert supervisor.running == {"d-1", "d-2"}
        await _until(lambda: len(first.delivered) == 4 and len(second.delivered) == 4)
        task = supervisor._running["d-1"][1]

        # The same destination answered again, with new functions: left running.
        items[0] = Destination("d-1", _opens(first), "v1", orgs=("a",))
        await supervisor.refresh()
        assert supervisor._running["d-1"][1] is task

        # Changed: opened again. Paused, or gone: stopped.
        items[0] = Destination("d-1", _opens(first), "v2", orgs=("a",))
        items[1] = Destination("d-2", _opens(second), orgs=("b",), paused=True)
        await supervisor.refresh()
        assert supervisor.running == {"d-1"} and supervisor._running["d-1"][1] is not task
        items.clear()
        await supervisor.refresh()
        assert supervisor.running == frozenset()
    finally:
        await supervisor.close()


async def test_the_retention_waits_for_every_destination_even_a_paused_one(
    orgs: dict[str, str], declare: Any
) -> None:
    sink = FakeSink()
    declare(
        [
            Destination("fast", _opens(sink), orgs=("a",)),
            Destination("paused", _opens(sink), orgs=("a",), paused=True),
            Destination("optional", _opens(sink), orgs=("a", "b"), holds_retention=False),
        ]
    )
    settings = _settings(audit_export=False, audit_retention_days=30)
    async with session_scope(orgs="*") as session:
        assert await retention_gates(session, settings) == {orgs["a"]: {"fast", "paused"}}

    await DestinationRunner(Destination("fast", _opens(sink), orgs=("a",))).once()
    later = Pruner.from_settings(settings)
    later._clock = lambda: T0 + timedelta(days=90)
    held = {r.label: r for r in (await later.run_pass(dry_run=True)).chains}
    assert held["a"].would_prune == 0 and held["a"].held_back, "the paused destination has nothing yet"
    assert held["b"].would_prune == 4, "nothing that holds the retention covers b"

    await DestinationRunner(Destination("paused", _opens(sink), orgs=("a",))).once()
    freed = {r.label: r for r in (await later.run_pass(dry_run=True)).chains}
    assert freed["a"].would_prune == 4 and not freed["a"].held_back


async def test_a_second_provider_stops_the_start(declare: Any) -> None:
    declare([])

    async def other(_session: Any) -> list[Destination]:
        return []

    with pytest.raises(RuntimeError, match="only one"):
        extensions.declare_audit_destinations(other)


async def _until(done: Callable[[], bool]) -> None:
    for _ in range(200):
        if done():
            return
        await asyncio.sleep(0.02)
    raise AssertionError("not delivered in time")


def test_a_destination_that_names_no_organisation_is_refused() -> None:
    """An empty list must never be read as every organisation."""
    with pytest.raises(ValueError, match="names no organisation"):
        Destination("d-none", _opens(FakeSink()), orgs=())


async def test_deliveries_under_way_are_bounded(orgs: dict[str, str], declare: Any) -> None:
    """Each delivery holds a database connection: many destinations must not take the API's pool."""
    under_way = peak = 0
    done: set[int] = set()

    def slow(number: int) -> Callable[[], Awaitable[Sink]]:
        async def _open() -> Sink:
            nonlocal under_way, peak
            under_way += 1
            peak = max(peak, under_way)
            await asyncio.sleep(0.02)
            under_way -= 1
            done.add(number)
            raise SinkError("not today")

        return _open

    count = MAX_CONCURRENT * 2
    declare([Destination(f"d-{n}", slow(n)) for n in range(count)])
    supervisor = DestinationSupervisor(_settings())
    await supervisor.refresh()
    try:
        async with asyncio.timeout(10):
            while len(done) < count:
                await asyncio.sleep(0.01)
    finally:
        await supervisor.close()
    assert peak == MAX_CONCURRENT
