# SPDX-License-Identifier: Apache-2.0
"""How long what is not the audit log stays (ADR 0358): a rule per kind of data, applied by the API.

Each rule is the deployment's, in days, 0 (the default) keeps for ever. A pass deletes in batches, each in a
short transaction that locks its rows with `FOR UPDATE SKIP LOCKED`, with a pause between two, so every
replica may run it. The audit log and the cost ledger are never touched.

A run's detail (`run_events`) goes only for a run that ended before the limit **and** has its `run.finish`
audit entry: a run without one gets it first, marked `backfilled`. The verdicts of its gates stay, they are
the evidence of what let the work item go on.

The optional compaction reduces an ended run's journal to what reads the same (`run_compaction`).
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from prometheus_client import Counter as PromCounter
from prometheus_client import Gauge
from sqlalchemy import ColumnElement, delete, func, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_core import utcnow
from tranibor_core.domain import aware
from tranibor_core.run_closure import CLOSED_RUN_STATUSES

from ..config import Settings
from ..db.models import (
    AssistantRead,
    Event,
    NetworkDecision,
    ReceivedEvent,
    RetentionPass,
    Run,
    RunEvent,
    WebhookDelivery,
)
from ..db.session import ALL_ORGS, session_scope
from ..logging import get_logger
from ..metrics import registry
from . import run_audit, run_compaction

log = get_logger("choregos.data.retention")

RUN_DETAIL = "run_detail"
COMPACTION = "compaction"
#: The row of `retention_passes` a replica takes to run the pass of the interval.
LEASE = "lease"
#: The journal lines the run-detail rule keeps: the gates' verdicts.
KEPT_TYPES = ("gate.outcome",)
MAX_BACKOFF_S = 3600.0
#: Runs a run-detail or compaction transaction takes at once.
RUNS_PER_BATCH = 50


@dataclass(frozen=True)
class Kind:
    key: str
    model: Any
    stamp: Any
    #: The shortest rule accepted: a typo must not empty the table.
    min_days: int
    setting: str


KINDS: tuple[Kind, ...] = (
    Kind(RUN_DETAIL, RunEvent, RunEvent.ts, 30, "data_retention_run_detail_days"),
    Kind("events", Event, Event.ts, 30, "data_retention_events_days"),
    Kind("webhook_deliveries", WebhookDelivery, WebhookDelivery.ts, 7, "data_retention_webhook_days"),
    Kind("received_events", ReceivedEvent, ReceivedEvent.received_at, 30, "data_retention_received_days"),
    Kind("network_decisions", NetworkDecision, NetworkDecision.last_at, 30, "data_retention_network_days"),
    Kind("assistant_reads", AssistantRead, AssistantRead.at, 90, "data_retention_assistant_reads_days"),
)

deleted_total = PromCounter(
    "tranibor_data_retention_deleted_rows_total",
    "Rows removed by the data retention rules and the compaction (this process)",
    ["kind"],
    registry=registry,
)
failures_total = PromCounter(
    "tranibor_data_retention_failures_total",
    "Data retention passes of one kind that raised an error (this process)",
    ["kind"],
    registry=registry,
)
last_pass = Gauge(
    "tranibor_data_retention_last_pass_timestamp_seconds",
    "When this process last finished a data retention pass",
    registry=registry,
)


def rules_from(settings: Settings) -> dict[str, int]:
    """Each kind's days, checked. `ValueError` says what is wrong: the API refuses to start on it."""
    rules: dict[str, int] = {}
    for kind in KINDS:
        days = getattr(settings, kind.setting)
        if days < 0 or (0 < days < kind.min_days):
            raise ValueError(
                f"data retention: TRANIBOR_{kind.setting.upper()} is 0 (keep) or at least {kind.min_days}"
            )
        rules[kind.key] = days
    return rules


@dataclass
class PassResult:
    #: Rows deleted by kind; with `dry_run`, rows that would be.
    rows: dict[str, int] = field(default_factory=dict)
    failed: list[str] = field(default_factory=list)
    #: Runs that get (dry run: would get) their missing audit summary first.
    backfilled: int = 0


class DataPruner:
    def __init__(
        self,
        rules: dict[str, int],
        *,
        compact: bool = False,
        compact_after: timedelta = timedelta(hours=24),
        batch: int = 1000,
        pause_s: float = 0.1,
        scope: Callable[..., AbstractAsyncContextManager[AsyncSession]] = session_scope,
        clock: Callable[[], datetime] = utcnow,
    ) -> None:
        self.rules = rules
        self.compact = compact
        self.compact_after = compact_after
        self.batch = max(1, batch)
        self.pause_s = pause_s
        self._scope = scope
        self._clock = clock

    @classmethod
    def from_settings(cls, settings: Settings) -> DataPruner:
        return cls(
            rules_from(settings),
            compact=settings.data_compaction,
            compact_after=timedelta(hours=max(1.0, settings.data_compaction_after_hours)),
            batch=settings.data_retention_batch,
            pause_s=settings.data_retention_batch_pause_s,
        )

    @property
    def active(self) -> bool:
        return self.compact or any(days > 0 for days in self.rules.values())

    async def run_pass(self, *, dry_run: bool = False) -> PassResult:
        """Every rule that is on, once. A kind that fails does not stop the others."""
        result = PassResult()
        steps: list[str] = [kind.key for kind in KINDS if self.rules.get(kind.key, 0) > 0]
        # Compaction last: nothing is compacted that the run-detail rule is about to remove.
        if self.compact and not dry_run:
            steps.append(COMPACTION)
        for key in steps:
            try:
                if key == RUN_DETAIL:
                    await self._run_detail(result, dry_run)
                elif key == COMPACTION:
                    await self._compaction(result)
                else:
                    await self._by_age(result, next(k for k in KINDS if k.key == key), dry_run)
            except asyncio.CancelledError:
                raise
            except Exception as error:
                failures_total.labels(kind=key).inc()
                result.failed.append(key)
                log.warning("data.retention.failed", kind=key, error=str(error)[:300])
            if not dry_run:
                await self._remember(key, result.rows.get(key, 0), key in result.failed)
        if not dry_run:
            last_pass.set(self._clock().timestamp())
            if any(result.rows.values()):
                log.info("data.retention.pruned", **result.rows)
        return result

    def _cutoff(self, key: str) -> datetime:
        return self._clock() - timedelta(days=self.rules[key])

    def _count(self, result: PassResult, key: str, rows: int) -> None:
        result.rows[key] = result.rows.get(key, 0) + rows
        deleted_total.labels(kind=key).inc(rows)

    async def _by_age(self, result: PassResult, kind: Kind, dry_run: bool) -> None:
        old = kind.stamp < self._cutoff(kind.key)
        result.rows.setdefault(kind.key, 0)
        if dry_run:
            async with self._scope(orgs=ALL_ORGS) as session:
                count = await session.execute(select(func.count()).select_from(kind.model).where(old))
                result.rows[kind.key] = int(count.scalar_one())
            return
        while True:
            async with self._scope(orgs=ALL_ORGS) as session:
                ids = list(
                    (
                        await session.execute(
                            select(kind.model.id)
                            .where(old)
                            .limit(self.batch)
                            .with_for_update(skip_locked=True)
                        )
                    ).scalars()
                )
                if ids:
                    await session.execute(delete(kind.model).where(kind.model.id.in_(ids)))
            self._count(result, kind.key, len(ids))
            if len(ids) < self.batch:
                return
            await asyncio.sleep(self.pause_s)

    def _expired_runs(self) -> tuple[ColumnElement[bool], ...]:
        """The ended runs past the rule whose detail is still there."""
        return (
            Run.status.in_(sorted(CLOSED_RUN_STATUSES)),
            Run.imported.is_(False),
            Run.detail_pruned_at.is_(None),
            run_audit.ended_at() < self._cutoff(RUN_DETAIL),
        )

    async def _run_detail(self, result: PassResult, dry_run: bool) -> None:
        result.rows.setdefault(RUN_DETAIL, 0)
        if dry_run:
            async with self._scope(orgs=ALL_ORGS) as session:
                lines = await session.execute(
                    select(func.count())
                    .select_from(RunEvent)
                    .join(Run, Run.id == RunEvent.run_id)
                    .where(*self._expired_runs(), RunEvent.type.not_in(KEPT_TYPES))
                )
                missing = await session.execute(
                    select(func.count())
                    .select_from(Run)
                    .where(*self._expired_runs(), Run.finish_audited_at.is_(None))
                )
                result.rows[RUN_DETAIL] = int(lines.scalar_one())
                result.backfilled = int(missing.scalar_one())
            return
        # The summaries first: a run that cannot get one keeps its detail.
        while True:
            async with self._scope(orgs=ALL_ORGS) as session:
                ids = list(
                    (
                        await session.execute(
                            select(Run.id)
                            .where(*self._expired_runs(), *run_audit.unsummarised())
                            .limit(RUNS_PER_BATCH)
                        )
                    ).scalars()
                )
            written = await run_audit.summarise_each(ids, backfilled=True, scope=self._scope)
            result.backfilled += written
            if len(ids) < RUNS_PER_BATCH or not written:
                break
            await asyncio.sleep(self.pause_s)
        while True:
            async with self._scope(orgs=ALL_ORGS) as session:
                runs = list(
                    (
                        await session.execute(
                            select(Run.id)
                            .where(*self._expired_runs(), Run.finish_audited_at.is_not(None))
                            .limit(RUNS_PER_BATCH)
                            .with_for_update(skip_locked=True)
                        )
                    ).scalars()
                )
                if not runs:
                    return
                ids = list(
                    (
                        await session.execute(
                            select(RunEvent.id)
                            .where(RunEvent.run_id.in_(runs), RunEvent.type.not_in(KEPT_TYPES))
                            .limit(self.batch)
                        )
                    ).scalars()
                )
                if ids:
                    await session.execute(delete(RunEvent).where(RunEvent.id.in_(ids)))
                if len(ids) < self.batch:
                    await session.execute(
                        update(Run)
                        .where(Run.id.in_(runs))
                        .values(detail_pruned_at=self._clock(), updated_at=Run.updated_at)
                    )
            self._count(result, RUN_DETAIL, len(ids))
            await asyncio.sleep(self.pause_s)

    async def _compaction(self, result: PassResult) -> None:
        result.rows.setdefault(COMPACTION, 0)
        due = (
            Run.status.in_(sorted(CLOSED_RUN_STATUSES)),
            Run.compacted_at.is_(None),
            Run.detail_pruned_at.is_(None),
            run_audit.ended_at() < self._clock() - self.compact_after,
        )
        while True:
            async with self._scope(orgs=ALL_ORGS) as session:
                ids = list(
                    (await session.execute(select(Run.id).where(*due).limit(RUNS_PER_BATCH))).scalars()
                )
            for run_id in ids:
                # One run per transaction, its row locked: a run reopened meanwhile waits, or is skipped.
                async with self._scope(orgs=ALL_ORGS) as session:
                    locked = await session.execute(
                        select(Run.id).where(Run.id == run_id, *due).with_for_update(skip_locked=True)
                    )
                    if locked.first() is None:
                        continue
                    removed = await compact_run(session, run_id, at=self._clock())
                self._count(result, COMPACTION, removed)
                await asyncio.sleep(self.pause_s)
            if len(ids) < RUNS_PER_BATCH:
                return

    async def _remember(self, key: str, deleted: int, failed: bool) -> None:
        async with self._scope(orgs=ALL_ORGS) as session:
            row = await session.get(RetentionPass, key)
            if row is None:
                row = RetentionPass(kind=key, at=self._clock())
                session.add(row)
            row.at, row.deleted, row.failed = self._clock(), deleted, failed

    async def take_lease(self, interval_s: float) -> bool:
        """Whether this replica runs the pass now: one does in each interval, so that "the last pass" means
        the deployment's. The batches are safe without it."""
        now = self._clock()
        async with self._scope(orgs=ALL_ORGS) as session:
            if await session.get(RetentionPass, LEASE) is None:
                session.add(RetentionPass(kind=LEASE, at=now))
                return True
            due = now - timedelta(seconds=interval_s / 2)
            taken = await session.execute(
                update(RetentionPass)
                .where(RetentionPass.kind == LEASE, RetentionPass.at <= due)
                .values(at=now)
            )
            return bool(taken.rowcount == 1)  # type: ignore[attr-defined]


async def compact_run(session: AsyncSession, run_id: str, *, at: datetime) -> int:
    """Compact one ended run's journal in the caller's transaction; how many lines were removed."""
    rows = list(
        (
            await session.execute(select(RunEvent).where(RunEvent.run_id == run_id).order_by(RunEvent.seq))
        ).scalars()
    )
    plan = run_compaction.plan([run_compaction.Line(r.id, r.type, r.payload) for r in rows])
    by_id = {r.id: r for r in rows}
    for line_id, payload in plan.rewrites.items():
        by_id[line_id].payload = payload
    await session.flush()
    for start in range(0, len(plan.deletes), 500):
        await session.execute(delete(RunEvent).where(RunEvent.id.in_(plan.deletes[start : start + 500])))
    await session.execute(
        update(Run).where(Run.id == run_id).values(compacted_at=at, updated_at=Run.updated_at)
    )
    return len(plan.deletes)


@dataclass
class KindStats:
    kind: str
    table: str
    days: int
    min_days: int
    size_bytes: int | None
    rows: int | None
    oldest: datetime | None
    last_pass_at: datetime | None
    last_deleted: int | None
    last_failed: bool


async def stats(session: AsyncSession, settings: Settings) -> list[KindStats]:
    """What each kind weighs, in a platform-scoped `session`. Sizes and the estimate of the rows are
    PostgreSQL's (`pg_class`); SQLite counts and gives no size."""
    postgres = session.get_bind().dialect.name == "postgresql"
    passes = {p.kind: p for p in (await session.execute(select(RetentionPass))).scalars()}
    out = []
    for kind in KINDS:
        table = kind.model.__tablename__
        size: int | None = None
        rows: int | None
        if postgres:
            found = (
                await session.execute(
                    text(
                        "SELECT pg_total_relation_size(c.oid), c.reltuples::bigint FROM pg_class c "
                        "WHERE c.oid = to_regclass(:table)"
                    ),
                    {"table": table},
                )
            ).one()
            # -1: never analysed, the number of rows is not known.
            size, rows = int(found[0]), int(found[1]) if found[1] >= 0 else None
        else:
            rows = int((await session.execute(select(func.count()).select_from(kind.model))).scalar_one())
        oldest = (await session.execute(select(func.min(kind.stamp)))).scalar_one()
        done = passes.get(kind.key)
        out.append(
            KindStats(
                kind=kind.key,
                table=table,
                days=getattr(settings, kind.setting),
                min_days=kind.min_days,
                size_bytes=size,
                rows=rows,
                oldest=aware(oldest),
                last_pass_at=aware(done.at) if done else None,
                last_deleted=done.deleted if done else None,
                last_failed=done.failed if done else False,
            )
        )
    return out


async def last_compaction(session: AsyncSession) -> tuple[datetime | None, int | None, bool]:
    done = await session.get(RetentionPass, COMPACTION)
    return (aware(done.at), done.deleted, done.failed) if done else (None, None, False)


async def data_retention_loop(settings: Settings, pruner: DataPruner | None = None) -> None:
    """Background task of the API (every replica). A failed pass does not stop the API."""
    pruner = pruner or DataPruner.from_settings(settings)
    interval = max(1.0, settings.data_retention_interval_s)
    failures = 0
    log.info("data.retention.started", rules=pruner.rules, compaction=pruner.compact)
    while True:
        try:
            if await pruner.take_lease(interval):
                failures = failures + 1 if (await pruner.run_pass()).failed else 0
        except asyncio.CancelledError:
            raise
        except Exception as error:
            failures += 1
            log.warning("data.retention.pass_failed", error=str(error)[:200])
        await asyncio.sleep(min(MAX_BACKOFF_S, interval * 2 ** min(failures, 8)) if failures else interval)
