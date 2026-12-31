# SPDX-License-Identifier: Apache-2.0
"""The platform's Prometheus metrics: computed from the database, exposed by the API.

WHY FROM THE DATABASE
---------------------
The chart shipped a ServiceMonitor, four alerts and six dashboards that read sixteen `choregos_*`
series that no process emitted (inventory of 2026-09-24). The classic way, in-memory counters in
every process, would have given per-replica numbers to stitch together, and would have required an
HTTP server in the orchestrator. Here, everything that counts (runs, costs, tickets, refusals) is
ALREADY in the database: one truth, the same on every API replica, refreshed every few seconds and
served on `/metrics`. Only `http_requests_total` and the durations of `call_durations` count in the process.

A scrape reads the last snapshot and no database. The series that add up the whole history (`HISTORY`:
they cost more as the history grows) are recomputed far less often than the others, and carried over in
between.

WHAT IT DOES NOT DO
-------------------
No traces. This module gives the series that the dashboards read; the inventory `NAMES` is what a
test compares with the dashboards and the alerts, so that a panel never again cites a metric that
does not exist.
"""

from __future__ import annotations

import asyncio
import contextlib
from collections import Counter, defaultdict
from collections.abc import Iterable
from datetime import timedelta
from typing import Any

from prometheus_client import CollectorRegistry, generate_latest
from prometheus_client import Counter as PromCounter
from prometheus_client.core import GaugeMetricFamily, HistogramMetricFamily
from prometheus_client.registry import Collector
from sqlalchemy import case, func, select
from tranibor_core import utcnow

from . import __version__
from .capacity_metrics import CapacitySeries, capacity_families, capacity_series
from .edition import current as current_edition
from .failure_cause import cause_of
from .logging import get_logger
from .metric_series import (  # noqa: F401 - the names `metrics` has always exposed
    _SERIES,
    NAMES,
    declare_series,
    emitted_names,
    forget_series,
)
from .services.spaces import is_space, label
from .usage_metrics import UsageSeries, usage_families, usage_series

logger = get_logger("choregos.metrics")

START_SECONDS = (5.0, 15.0, 30.0, 60.0, 120.0, 300.0, 600.0, 1800.0)
DELIVERY_SECONDS = (3600.0, 4 * 3600.0, 8 * 3600.0, 24 * 3600.0, 3 * 86400.0, 7 * 86400.0, 30 * 86400.0)
registry = CollectorRegistry()
http_requests = PromCounter(
    "http_requests_total",
    "HTTP requests received by the API",
    ["method", "route", "status"],
    registry=registry,
)

#: Tools a server listed for a person that the platform never discovered: Ask does not offer them (S63-130,
#: ADR 0285), and an administrator who sees this rise discovers the connector again.
ask_listing_undiscovered = PromCounter(
    "tranibor_ask_listing_undiscovered_total",
    "Tools a connector lists for a person that were never discovered, left out of Ask",
    registry=registry,
)


#: The `Snapshot` fields computed over the whole history.
HISTORY = ("runs_total", "cost", "prompt_tokens", "first_pass", "denials", "outpost_poll_conflicts")


def _buckets(values: Iterable[float], bounds: tuple[float, ...]) -> tuple[list[tuple[str, float]], float]:
    """Cumulative counts per bound, as Prometheus expects them, and the sum."""
    items = list(values)
    cumulative = [(str(b), float(sum(1 for v in items if v <= b))) for b in bounds]
    cumulative.append(("+Inf", float(len(items))))
    return cumulative, float(sum(items))


class Snapshot:
    """What the database said at the last refresh. Empty until one has happened."""

    def __init__(self) -> None:
        self.runs_active = 0.0
        #: By (final state, cause): `failure_cause.cause_of`, empty for a run that did not end badly.
        self.runs_total: dict[tuple[str, str], float] = {}
        # An empty histogram still has its buckets: `HistogramMetricFamily` reads the first one, and a
        # scrape before the first refresh answered 500 on every API start (#2384).
        self.run_start: tuple[list[tuple[str, float]], float] = _buckets((), START_SECONDS)
        self.cost: dict[tuple[str, str, str], float] = {}
        self.daily_cost: dict[str, float] = {}
        #: By (organisation, assistant, kind): the prompt tokens of the assistants' turns, `fresh` /
        #: `cache_read` / `cache_write` (the provider's cache, S63-128): the three add up to `tokens_in`.
        self.prompt_tokens: dict[tuple[str, str, str], float] = {}
        #: By organisation: an estimate of the tokens of the tools every member is offered alike, the
        #: prompt cache's shared prefix (S63-128, ADR 0283).
        self.ask_tool_tokens: dict[str, float] = {}
        self.daily_budget: dict[str, float] = {}
        self.first_pass: dict[str, float] = {}
        self.lead_time: tuple[list[tuple[str, float]], float] = _buckets((), DELIVERY_SECONDS)
        #: The families the extensions' series rendered at this refresh.
        self.extension_families: list[Any] = []
        self.denials: dict[str, float] = {}
        self.memory_pending = 0.0
        self.context_pack_empty: dict[str, float] = {}
        self.outpost_poll_conflicts: dict[str, float] = {}
        #: By sink: the audit entries written and not yet accepted by it, and when its cursors last moved.
        self.audit_export_lag: dict[str, float] = {}
        self.audit_export_progress: dict[str, float] = {}
        #: When the least recently signed audit chain was last signed (ADR 0363); `None` without a chain.
        self.audit_checkpoint: float | None = None
        #: The runs' capacity and its occupation (ADR 0340, round 3).
        self.capacity = CapacitySeries()
        #: The open month of each organisation (ADR 0383).
        self.usage = UsageSeries()
        self.refreshed_at: float | None = None
        #: When the `HISTORY` fields were computed.
        self.history_at: float | None = None


class _Current:
    """The latest snapshot. A holder rather than a `global`: it is replaced in one piece."""

    snapshot = Snapshot()


class PlatformCollector(Collector):
    """Renders the snapshot as series. No side effect, no database: reading is instantaneous."""

    def collect(self) -> Iterable[Any]:
        s = _Current.snapshot
        # The edition does not come from the database: it is a property of the process. An `_info`
        # series at 1 with the edition as a label is the usual form: it joins the others, so a
        # dashboard can say "which edition produced this figure". Without it, the only way to know
        # what an operator is connected to is to call `/edition` by hand, and nothing says it in
        # the history of the metrics.
        edition = GaugeMetricFamily(
            "tranibor_edition_info", "Edition that is running (ADR 0024)", labels=["edition", "version"]
        )
        edition.add_metric([current_edition(), __version__], 1.0)
        yield edition
        yield GaugeMetricFamily("tranibor_runs_active", "Runs queued or running", value=s.runs_active)
        g = GaugeMetricFamily(
            "tranibor_runs_total",
            "Runs by final state, and by cause for one that did not succeed",
            labels=["status", "cause"],
        )
        for (status, cause), n in s.runs_total.items():
            g.add_metric([status, cause], n)
        yield g
        yield HistogramMetricFamily(
            "tranibor_run_start_seconds",
            "From the creation of a run to its start (last 30 days)",
            buckets=s.run_start[0],
            sum_value=s.run_start[1],
        )
        g = GaugeMetricFamily(
            "tranibor_cost_usd_total", "Spend in the ledger, USD", labels=["project", "stage", "model"]
        )
        for (project, stage, model), v in s.cost.items():
            g.add_metric([project, stage, model], v)
        yield g
        g = GaugeMetricFamily(
            "tranibor_assistant_prompt_tokens_total",
            "Prompt tokens of the assistants' turns by what the provider's cache did with them (S63-128)",
            labels=["org", "assistant", "kind"],
        )
        for (org, assistant, kind), v in s.prompt_tokens.items():
            g.add_metric([org, assistant, kind], v)
        yield g
        g = GaugeMetricFamily(
            "tranibor_ask_tool_definition_tokens",
            "Estimated tokens of the tool definitions every member of an organisation is offered alike "
            "(Ask, the prompt cache's shared prefix, S63-128)",
            labels=["org"],
        )
        for org, v in s.ask_tool_tokens.items():
            g.add_metric([org], v)
        yield g
        g = GaugeMetricFamily(
            "tranibor_project_daily_cost_usd", "Spend of the day (UTC) per project", labels=["project"]
        )
        for project, v in s.daily_cost.items():
            g.add_metric([project], v)
        yield g
        g = GaugeMetricFamily(
            "tranibor_project_daily_budget_usd", "Daily budget of the policy", labels=["project"]
        )
        for project, v in s.daily_budget.items():
            g.add_metric([project], v)
        yield g
        g = GaugeMetricFamily(
            "tranibor_first_pass_merge_rate", "Share of PRs merged on the first pass", labels=["project"]
        )
        for project, v in s.first_pass.items():
            g.add_metric([project], v)
        yield g
        yield HistogramMetricFamily(
            "tranibor_lead_time_seconds",
            "From the creation of a ticket to its closing (last 90 days)",
            buckets=s.lead_time[0],
            sum_value=s.lead_time[1],
        )
        g = GaugeMetricFamily(
            "tranibor_permission_denials_total", "Permission requests refused", labels=["project"]
        )
        for project, v in s.denials.items():
            g.add_metric([project], v)
        yield g
        yield GaugeMetricFamily(
            "tranibor_memory_pending", "Memory facts awaiting validation", value=s.memory_pending
        )
        g = GaugeMetricFamily(
            "tranibor_context_pack_empty_total", "Runs started with an empty context pack", labels=["project"]
        )
        for project, v in s.context_pack_empty.items():
            g.add_metric([project], v)
        yield g
        g = GaugeMetricFamily(
            "tranibor_outpost_poll_conflicts_total",
            "Alerts raised for a second poll under one outpost instance's key (ADR 0148)",
            labels=["org"],
        )
        for org, v in s.outpost_poll_conflicts.items():
            g.add_metric([org], v)
        yield g
        g = GaugeMetricFamily(
            "tranibor_audit_export_lag_entries",
            "Audit entries written and not yet accepted by the SIEM sink (ADR 0207)",
            labels=["sink"],
        )
        for sink, v in s.audit_export_lag.items():
            g.add_metric([sink], v)
        yield g
        g = GaugeMetricFamily(
            "tranibor_audit_export_progress_timestamp_seconds",
            "When the SIEM sink's cursors last moved (ADR 0207)",
            labels=["sink"],
        )
        for sink, v in s.audit_export_progress.items():
            g.add_metric([sink], v)
        yield g
        g = GaugeMetricFamily(
            "tranibor_audit_checkpoint_timestamp_seconds",
            "When the least recently signed audit chain was last signed; its first entry if never (ADR 0363)",
        )
        if s.audit_checkpoint is not None:
            g.add_metric([], s.audit_checkpoint)
        yield g
        yield from capacity_families(s.capacity)
        yield from usage_families(s.usage)
        # The series the installed extensions declared (`declare_series`), as rendered at the last refresh.
        yield from s.extension_families


registry.register(PlatformCollector())


def expose() -> bytes:
    """Every family under its `tranibor_*` name only: the `choregos_*` twins are gone since 0.34.0 (ADR 0226,
    R9b)."""
    return generate_latest(registry)


def _summed[K](pairs: Iterable[tuple[K, Any]]) -> dict[K, float]:
    """The values of the pairs, added up per label: several rows map to one label (each member's space to
    `personal`, ADR 0134), and the gauge is their sum."""
    sums: dict[K, float] = {}
    for key, value in pairs:
        sums[key] = sums.get(key, 0.0) + float(value or 0.0)
    return sums


async def _history(session: Any, fresh: Snapshot, slug: dict[str, str], projects: dict[str, Any]) -> None:
    """The `HISTORY` fields: what adds up every run, ledger line, event and audit entry there is."""
    from .db.models import AssistantInstallation, AuditLog, CostLedger, Organization, Run, RunEvent
    from .services import first_pass_merge_rates
    from .services.outposts import POLL_CONFLICT

    # A demonstration history's rows were never measured (ADR 0216): no gauge counts them.
    measured_run = Run.imported.is_(False)
    measured_cost = CostLedger.imported.is_(False)
    # The result is read for the runs that ended badly only: the others have no cause.
    ended_badly = Run.status.in_(["failed", "timed_out"])
    # Read in a subquery: PostgreSQL does not match an expression with bound values in the select list
    # to the same one repeated in GROUP BY, its parameters being numbered apart.
    ran = (
        select(
            Run.status.label("status"),
            case((ended_badly, Run.result["reason"].as_string()), else_=None).label("reason"),
            case((ended_badly, Run.result["status"].as_string()), else_=None).label("said"),
        )
        .where(measured_run)
        .subquery()
    )
    by_status = await session.execute(
        select(ran.c.status, ran.c.reason, ran.c.said, func.count()).group_by(
            ran.c.status, ran.c.reason, ran.c.said
        )
    )
    fresh.runs_total = _summed(
        ((str(st), cause_of(str(st), why, said)), n) for st, why, said, n in by_status.all()
    )
    costs = await session.execute(
        select(CostLedger.project_id, CostLedger.stage_role, CostLedger.model, func.sum(CostLedger.cost_usd))
        # An organisation-level line has no project label.
        .where(CostLedger.project_id.is_not(None), measured_cost)
        .group_by(CostLedger.project_id, CostLedger.stage_role, CostLedger.model)
    )
    # Summed, not assigned: every space shares the `personal` label, and a comprehension kept only the
    # last space's row (S105-06, ADR 0348 §7).
    fresh.cost = _summed(
        ((slug.get(str(pid), "?"), str(stage or ""), str(model or "")), total)
        for pid, stage, model, total in costs.all()
    )
    # The prompt cache, per assistant (S63-128): `tokens_cached` and `tokens_cache_write` are parts of
    # `tokens_in` (`cache_pricing`), clamped as the pricing clamps them, so the three kinds add up.
    # `case`, not `least`/`greatest`: the same query runs on SQLite in the tests.
    reads = case(
        (CostLedger.tokens_cached < 0, 0),
        (CostLedger.tokens_cached > CostLedger.tokens_in, CostLedger.tokens_in),
        else_=CostLedger.tokens_cached,
    )
    writes = case(
        (CostLedger.tokens_cache_write < 0, 0),
        (CostLedger.tokens_cache_write > CostLedger.tokens_in - reads, CostLedger.tokens_in - reads),
        else_=CostLedger.tokens_cache_write,
    )
    prompts = await session.execute(
        select(
            Organization.slug,
            AssistantInstallation.slug,
            func.sum(CostLedger.tokens_in),
            func.sum(reads),
            func.sum(writes),
        )
        .select_from(CostLedger)
        .join(AssistantInstallation, AssistantInstallation.id == CostLedger.installation_id)
        .join(Organization, Organization.id == AssistantInstallation.org_id)
        .where(CostLedger.kind == "model", measured_cost)
        .group_by(Organization.slug, AssistantInstallation.slug)
    )
    for org_slug, assistant, total_in, total_read, total_written in prompts.all():
        read, written = int(total_read or 0), int(total_written or 0)
        for kind, n in (
            ("fresh", int(total_in or 0) - read - written),
            ("cache_read", read),
            ("cache_write", written),
        ):
            fresh.prompt_tokens[(str(org_slug), str(assistant), kind)] = float(n)
    rates = await first_pass_merge_rates(session, list(projects))
    fresh.first_pass = {projects[pid].slug: rate for pid, rate in rates.items()}
    denials = await session.execute(
        select(Run.project_id, func.count())
        .select_from(RunEvent)
        .join(Run, Run.id == RunEvent.run_id)
        .where(
            RunEvent.type == "session/request_permission",
            RunEvent.payload["allowed"].as_boolean().is_(False),
            measured_run,
        )
        .group_by(Run.project_id)
    )
    fresh.denials = _summed((slug.get(str(pid), "?"), n) for pid, n in denials.all())
    # What an alert rule reads: the door raises one audit event for a second poll under a key that
    # already has one waiting, which is what a stolen key looks like (ADR 0148 §7).
    conflicts = await session.execute(
        select(Organization.slug, func.count())
        .select_from(AuditLog)
        .join(Organization, Organization.id == AuditLog.org_id)
        .where(AuditLog.action == POLL_CONFLICT)
        .group_by(Organization.slug)
    )
    fresh.outpost_poll_conflicts = {str(org): float(n) for org, n in conflicts.all()}


async def refresh(history_every_s: float = 0.0) -> Snapshot:
    """Recomputes the snapshot from the database. The `HISTORY` fields are recomputed when the last ones are
    `history_every_s` old, and carried over until then (0: at every pass)."""
    from .db.models import (
        AuditChainHead,
        AuditExportCursor,
        CostLedger,
        MemoryFact,
        Organization,
        OrgConnector,
        Project,
        Run,
        WorkItem,
    )
    from .db.session import session_scope
    from .services import effective_policy

    now = utcnow()
    fresh = Snapshot()
    last = _Current.snapshot
    history = last.history_at is None or now.timestamp() - last.history_at >= history_every_s
    if history:
        fresh.history_at = now.timestamp()
    else:
        fresh.history_at = last.history_at
        for name in HISTORY:
            setattr(fresh, name, getattr(last, name))
    # A demonstration history's rows were never measured (ADR 0216): no gauge counts them.
    measured_run = Run.imported.is_(False)
    measured_cost = CostLedger.imported.is_(False)
    async with session_scope(orgs="*") as session:
        everything = list((await session.execute(select(Project))).scalars())
        # A personal space is one person's (ADR 0134): never a label of its own, which would name a
        # person and grow with every user; their spend is summed under `personal`.
        slug = {p.id: label(p) for p in everything}
        projects = {p.id: p for p in everything if not is_space(p)}

        active = await session.execute(
            select(func.count()).select_from(Run).where(Run.status.in_(["queued", "running"]), measured_run)
        )
        fresh.runs_active = float(active.scalar_one())

        since = now - timedelta(days=30)
        started = await session.execute(
            select(Run.created_at, Run.started_at).where(
                Run.started_at.is_not(None), Run.created_at >= since, measured_run
            )
        )
        durations = [max(0.0, (_aware(s) - _aware(c)).total_seconds()) for c, s in started.all() if s and c]
        fresh.run_start = _buckets(durations, START_SECONDS)

        # What the shared prefix of Ask's tools weighs (ADR 0283), for the organisations that opened a
        # connector to it: an estimate from the discovered definitions, not a measure.
        from .services.ask_sources import shared_definition_tokens

        opened = await session.execute(
            select(Organization.id, Organization.slug)
            .join(OrgConnector, OrgConnector.org_id == Organization.id)
            .where(OrgConnector.offered_to_ask.is_(True))
            .distinct()
        )
        for org_id, org_slug in opened.all():
            fresh.ask_tool_tokens[str(org_slug)] = float(await shared_definition_tokens(session, str(org_id)))
        midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
        today = await session.execute(
            select(CostLedger.project_id, func.sum(CostLedger.cost_usd))
            .where(CostLedger.ts >= midnight, CostLedger.project_id.is_not(None), measured_cost)
            .group_by(CostLedger.project_id)
        )
        fresh.daily_cost = _summed((slug.get(str(pid), "?"), total) for pid, total in today.all())
        for pid, project in projects.items():
            policy = await effective_policy(session, pid)
            budget = policy.budgets.daily_project_usd
            if budget:
                fresh.daily_budget[project.slug] = float(budget)

        closed = await session.execute(
            select(WorkItem.created_at, WorkItem.closed_at).where(
                WorkItem.closed_at.is_not(None),
                WorkItem.closed_at >= now - timedelta(days=90),
                WorkItem.imported.is_(False),
            )
        )
        fresh.lead_time = _buckets(
            [max(0.0, (_aware(f) - _aware(c)).total_seconds()) for c, f in closed.all() if f and c],
            DELIVERY_SECONDS,
        )

        pending = await session.execute(
            select(func.count()).select_from(MemoryFact).where(MemoryFact.status == "pending")
        )
        fresh.memory_pending = float(pending.scalar_one())

        empty: Counter[str] = Counter()
        packs = await session.execute(
            select(Run.project_id, Run.context_pack).where(Run.created_at >= since, measured_run)
        )
        for pid, pack in packs.all():
            if pack is not None and not (pack.get("facts") or pack.get("items") or pack.get("snippets")):
                empty[slug.get(str(pid), "?")] += 1
        fresh.context_pack_empty = {k: float(v) for k, v in empty.items()}

        if history:
            await _history(session, fresh, slug, projects)

        # The runs' capacity (ADR 0340): slots held, waits, the executors' caps, quotas and use.
        personal = {p.slug for p in everything if is_space(p)}
        fresh.capacity = await capacity_series(session, now, personal)
        fresh.usage = await usage_series(session, now)

        from .audit_chain import signed_since

        signed = await signed_since(session)
        fresh.audit_checkpoint = signed.timestamp() if signed is not None else None

        # The export's lag, from the cursors and the chains' heads, the same on every replica (ADR 0207).
        cursors = await session.execute(
            select(
                AuditExportCursor.sink,
                func.coalesce(func.sum(AuditChainHead.seq - AuditExportCursor.seq), 0),
                func.max(AuditExportCursor.updated_at),
            )
            .select_from(AuditExportCursor)
            .join(AuditChainHead, AuditChainHead.chain == AuditExportCursor.chain, isouter=True)
            .group_by(AuditExportCursor.sink)
        )
        for sink, behind, moved in cursors.all():
            fresh.audit_export_lag[str(sink)] = float(max(0, behind or 0))
            if moved is not None:
                fresh.audit_export_progress[str(sink)] = _aware(moved).timestamp()

    fresh.extension_families = await _extension_series(list(slug.values()))
    fresh.refreshed_at = now.timestamp()
    _Current.snapshot = fresh
    return fresh


async def _extension_series(slugs: list[str]) -> list[Any]:
    """The families of the extensions' series. A refresh that fails leaves its series missing; the API
    lives."""
    families: list[Any] = []
    for plugin, _names, refresh_series in list(_SERIES):
        try:
            families.extend(await refresh_series(slugs))
        except Exception as exc:
            logger.warning("extension series not refreshed", plugin=plugin, error=str(exc)[:200])
    return families


def _aware(moment: Any) -> Any:
    from datetime import UTC

    return moment if moment.tzinfo is not None else moment.replace(tzinfo=UTC)


async def refresh_loop(interval_s: float, history_every_s: float) -> None:
    """Background task: a failed refresh does not kill the API, it shows in `refreshed_at`."""
    while True:
        try:
            await refresh(history_every_s)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.warning("metrics refresh failed", error=str(exc)[:200])
        await asyncio.sleep(interval_s)


def _stub_for_type_checkers() -> None:  # pragma: no cover
    _ = defaultdict, contextlib
