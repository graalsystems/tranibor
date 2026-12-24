# SPDX-License-Identifier: Apache-2.0
"""Several destinations at once for the audit export, supplied by an extension (ADR 0360).

The deployment's own sink (`TRANIBOR_AUDIT_EXPORT*`, ADR 0207) is one, set in the chart. An extension that
keeps destinations of its own (a table, a console section) declares ONE provider
(`extensions.declare_audit_destinations`): `await provider(session)` answers the `Destination`s that exist
now, in a session of the platform's scope. The core does the rest, and keeps what ADR 0207 promises: each
chain in order, at least once, never ahead of the sink, from a cursor of `audit_export_cursors` whose `sink`
is the destination's `key`.

`destinations_loop` runs in every API replica. It asks the provider every few seconds and keeps one task per
destination (`MAX_CONCURRENT` of them deliver at a time), so that a receiver that is slow or down does not
hold the others back; a destination that changed (`fingerprint`) is opened again, one that is gone or paused
is closed. The cursor's row lock is what makes one replica ship a chain at a time, as for the deployment's
sink.

`cursors_at`, `forget_cursors` and `backlog` are what a console needs: send again from a date, start from now,
forget a destination that was deleted, and how far behind one is.
"""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import Awaitable, Callable, Collection, Mapping, Sequence
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass, field
from datetime import datetime

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_core import utcnow

from ..audit_chain import GENESIS, PLATFORM, Link, chains
from ..config import Settings
from ..db.models import AuditChainHead, AuditExportCursor, AuditLog
from ..db.session import ALL_ORGS, session_scope
from ..extensions import audit_destinations_provider
from ..logging import get_logger
from .exporter import MAX_BACKOFF_S, Exporter, PassResult
from .sinks import Sink

log = get_logger("tranibor.audit.destinations")

#: `audit_export_cursors.sink` holds 64 characters.
KEY_MAX = 64
#: Deliveries under way at once in one process. Each holds a database connection while the receiver answers,
#: and the API's pool is for its requests first.
MAX_CONCURRENT = 4


@dataclass(frozen=True)
class DeliveryReport:
    """What one pass did for one destination: something was accepted, or something was refused. A pass that
    found nothing to send reports nothing."""

    key: str
    at: datetime
    shipped: int = 0
    #: `(organisation's slug or "platform", what the receiver or the sink said)`, one per chain that failed.
    errors: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True)
class Destination:
    #: The cursors' key: stable for the destination's life, since another key ships everything again.
    key: str
    #: Opens the sink (reads its secret, builds its client). Raises `SinkError` when it cannot: the pass
    #: failed, and is tried again. The core closes what it opened.
    open: Callable[[], Awaitable[Sink]] = field(compare=False)
    #: Changes whenever `open` or `selects` would do something else (a revision, a digest of the settings):
    #: two functions cannot be compared, so this is what makes the core open the sink again.
    fingerprint: str = ""
    #: The organisations whose chain is sent, by slug; `None`: every one, those created later included.
    orgs: tuple[str, ...] | None = None
    #: The platform's chain is sent too.
    platform: bool = False
    #: Which entries are sent; `None`: all. The cursor passes the others, so the receiver sees gaps in `seq`:
    #: each event still proves itself (`hash`, `canonical`), a missing one no longer shows.
    selects: Callable[[Link], bool] | None = field(default=None, compare=False)
    with_canonical: bool = True
    source: str = "tranibor"
    batch: int = 500
    interval_s: float = 10.0
    #: Not shipped to for now. It keeps its cursors, and still holds the audit's retention back.
    paused: bool = False
    #: The audit's retention (ADR 0221) waits until this destination has what it is about to remove.
    holds_retention: bool = True
    report: Callable[[DeliveryReport], Awaitable[None]] | None = field(default=None, compare=False)

    def __post_init__(self) -> None:
        # `chains` reads "none named" as every organisation: here it would send all of them to one receiver.
        if self.orgs is not None and not self.orgs:
            raise ValueError(f"audit export: the destination {self.key!r} names no organisation")


async def declared(session: AsyncSession, settings: Settings) -> list[Destination]:
    """What the provider answers, checked: a key that is empty, too long, twice there or the deployment's own
    sink's is refused, since two exporters would share a cursor and each miss what the other sent."""
    provider = audit_destinations_provider()
    if provider is None:
        return []
    found: dict[str, Destination] = {}
    for item in await provider(session):
        taken = item.key in found or (settings.audit_export and item.key == settings.audit_export_name)
        if not item.key or len(item.key) > KEY_MAX or taken:
            raise ValueError(f"audit export: the destination key {item.key!r} is empty, too long or taken")
        found[item.key] = item
    return list(found.values())


class DestinationRunner:
    """One destination's deliveries in this process, until cancelled."""

    def __init__(
        self,
        destination: Destination,
        *,
        scope: Callable[..., AbstractAsyncContextManager[AsyncSession]] = session_scope,
        slots: asyncio.Semaphore | None = None,
    ) -> None:
        self.destination = destination
        self._scope = scope
        self._slots = slots or asyncio.Semaphore(1)
        self._sink: Sink | None = None

    async def once(self) -> PassResult:
        """One pass. Opening the sink is part of it: a secret that cannot be read is a failed delivery, told
        like a refusal, not a crash."""
        spec = self.destination
        try:
            if self._sink is None:
                self._sink = await spec.open()
            exporter = Exporter(
                self._sink,
                name=spec.key,
                orgs=list(spec.orgs) if spec.orgs is not None else None,
                platform=spec.platform,
                batch=spec.batch,
                source=spec.source,
                with_canonical=spec.with_canonical,
                selects=spec.selects,
                scope=self._scope,
            )
            result = await exporter.run_pass()
        except Exception as error:
            log.warning("audit.export.pass_failed", sink=spec.key, error=str(error)[:200])
            result = PassResult(failed=1, errors=[("", str(error)[:300])])
        if spec.report is not None and (result.shipped or result.failed):
            report = DeliveryReport(spec.key, utcnow(), result.shipped, tuple(result.errors))
            try:
                await spec.report(report)
            except Exception as error:  # telling is not delivering: the cursor already moved
                log.warning("audit.export.report_failed", sink=spec.key, error=str(error)[:200])
        return result

    async def close(self) -> None:
        sink, self._sink = self._sink, None
        if sink is not None:
            with contextlib.suppress(Exception):
                await sink.close()

    async def run(self) -> None:
        interval = max(1.0, self.destination.interval_s)
        failures = 0
        try:
            while True:
                async with self._slots:
                    result = await self.once()
                failures = failures + 1 if result.failed else 0
                if failures:
                    # The next pass opens a new sink: a token or an address may have been put right.
                    await self.close()
                await asyncio.sleep(
                    min(MAX_BACKOFF_S, interval * 2 ** min(failures, 8)) if failures else interval
                )
        finally:
            await self.close()


class DestinationSupervisor:
    """Keeps one runner per destination that exists and is not paused."""

    def __init__(
        self,
        settings: Settings,
        *,
        scope: Callable[..., AbstractAsyncContextManager[AsyncSession]] = session_scope,
    ) -> None:
        self.settings = settings
        self._scope = scope
        self._running: dict[str, tuple[Destination, asyncio.Task[None]]] = {}
        self._slots = asyncio.Semaphore(MAX_CONCURRENT)

    @property
    def running(self) -> frozenset[str]:
        return frozenset(self._running)

    async def refresh(self) -> None:
        """Starts, restarts and stops the runners so that they match the provider's answer. A provider that
        fails leaves them as they are: deliveries do not stop because a list could not be read."""
        async with self._scope(orgs=ALL_ORGS) as session:
            wanted = {item.key: item for item in await declared(session, self.settings) if not item.paused}
        for key in list(self._running):
            spec, task = self._running[key]
            if wanted.get(key) != spec or task.done():
                await self._stop(key)
        for key, item in wanted.items():
            if key not in self._running:
                runner = DestinationRunner(item, scope=self._scope, slots=self._slots)
                self._running[key] = (item, asyncio.create_task(runner.run(), name=f"audit-export:{key}"))

    async def _stop(self, key: str) -> None:
        _, task = self._running.pop(key)
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError, Exception):
            await task

    async def close(self) -> None:
        for key in list(self._running):
            await self._stop(key)


async def destinations_loop(settings: Settings, supervisor: DestinationSupervisor | None = None) -> None:
    """Background task of the API (every replica), started only when an extension declared a provider."""
    supervisor = supervisor or DestinationSupervisor(settings)
    interval = max(1.0, settings.audit_export_interval_s)
    try:
        while True:
            try:
                await supervisor.refresh()
            except Exception as error:
                log.warning("audit.export.destinations_unread", error=str(error)[:200])
            await asyncio.sleep(interval)
    finally:
        await supervisor.close()


# ───────────────────────── what a console does with a destination's cursors ─────────────────────────


def _of(chain: str) -> object:
    return AuditLog.org_id.is_(None) if chain == PLATFORM else AuditLog.org_id == chain


async def cursors_at(
    session: AsyncSession,
    key: str,
    *,
    orgs: Sequence[str] | None,
    platform: bool,
    since: datetime | None,
) -> dict[str, int]:
    """Puts the destination's cursors so that the next pass starts with the first entry written at `since` or
    later: a date in the past sends again, the present starts from now. `None`: from the first entry kept.
    Returns the place of each chain by its label. The session must be of the platform's scope.

    Waits for a pass that holds a cursor (`FOR UPDATE`), so what it was sending cannot put it back."""
    placed: dict[str, int] = {}
    for chain, label in await chains(session, list(orgs or ()), platform):
        seq, digest = 0, GENESIS
        if since is not None:
            before = (
                await session.execute(
                    select(AuditLog.seq, AuditLog.hash)
                    .where(_of(chain), AuditLog.seq.is_not(None), AuditLog.ts < since)  # type: ignore[arg-type]
                    .order_by(AuditLog.seq.desc())
                    .limit(1)
                )
            ).first()
            if before is not None:
                seq, digest = int(before[0] or 0), str(before[1])
        cursor = (
            await session.execute(
                select(AuditExportCursor)
                .where(AuditExportCursor.sink == key, AuditExportCursor.chain == chain)
                .with_for_update()
            )
        ).scalar_one_or_none()
        if cursor is None:
            session.add(
                AuditExportCursor(
                    sink=key, chain=chain, org_id=chain or None, seq=seq, hash=digest, updated_at=utcnow()
                )
            )
        else:
            cursor.seq, cursor.hash, cursor.updated_at = seq, digest, utcnow()
        placed[label] = seq
    await session.flush()
    return placed


async def forget_cursors(session: AsyncSession, key: str) -> None:
    """The destination is gone: its cursors go, and stop counting in the lag."""
    await session.execute(delete(AuditExportCursor).where(AuditExportCursor.sink == key))


@dataclass(frozen=True)
class Backlog:
    """How far behind a destination is: entries its cursors have not passed (those its filter leaves out
    included, until the next pass goes over them), and when the oldest of them was written."""

    entries: int = 0
    oldest: datetime | None = None


async def backlog(session: AsyncSession, key: str, *, orgs: Sequence[str] | None, platform: bool) -> Backlog:
    entries, oldest = 0, None
    cursors: Mapping[str, int] = {
        str(chain): int(seq)
        for chain, seq in await session.execute(
            select(AuditExportCursor.chain, AuditExportCursor.seq).where(AuditExportCursor.sink == key)
        )
    }
    heads: Mapping[str, int] = {
        str(chain): int(seq)
        for chain, seq in await session.execute(select(AuditChainHead.chain, AuditChainHead.seq))
    }
    for chain, _label in await chains(session, list(orgs or ()), platform):
        behind = heads.get(chain, 0) - cursors.get(chain, 0)
        if behind <= 0:
            continue
        entries += behind
        first = await session.scalar(
            select(func.min(AuditLog.ts)).where(
                _of(chain),  # type: ignore[arg-type]
                AuditLog.seq > cursors.get(chain, 0),
            )
        )
        if first is not None and (oldest is None or first < oldest):
            oldest = first
    return Backlog(entries, oldest)


async def retention_gates(session: AsyncSession, settings: Settings) -> dict[str, set[str]]:
    """The cursors the audit's retention waits for, by chain: every destination that holds it, paused ones
    included. An organisation it names and that is not there (yet) is passed over."""
    gates: dict[str, set[str]] = {}
    known = await chains(session)
    for item in await declared(session, settings):
        if not item.holds_retention:
            continue
        for chain in _covered(known, item.orgs, platform=item.platform):
            gates.setdefault(chain, set()).add(item.key)
    return gates


def _covered(known: Sequence[tuple[str, str]], orgs: Collection[str] | None, *, platform: bool) -> list[str]:
    return [
        chain for chain, label in known if (platform if chain == PLATFORM else orgs is None or label in orgs)
    ]
