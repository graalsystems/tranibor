# SPDX-License-Identifier: Apache-2.0
"""The runs' capacity as series (ADR 0340, round 3): what the card says, for a dashboard and an alert.

Computed at each refresh of `/metrics` (`tranibor_api.metrics.refresh`), from the same sources as the card:
the runs not ended (slots held, runs waiting, the longest wait per project), the admitted runs of the last
seven days (how long a run waited for its slot), and the executors' last reports (caps, the namespace's
quotas, what the runs' pods use). A personal space's runs are summed under `personal`, as the other series
do: a label never names a person.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from prometheus_client.core import GaugeMetricFamily, HistogramMetricFamily
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_core.domain import aware
from tranibor_core.runner_capacity import cpu_cores, memory_bytes

#: How long a run waited for its slot, in seconds: from a breath to an hour.
ADMISSION_SECONDS = (1.0, 5.0, 15.0, 30.0, 60.0, 120.0, 300.0, 600.0, 900.0, 1800.0, 3600.0)
#: The admitted runs the histogram reads.
ADMISSION_WINDOW = timedelta(days=7)


def _buckets(values: list[float]) -> tuple[list[tuple[str, float]], float]:
    cumulative = [(str(b), float(sum(1 for v in values if v <= b))) for b in ADMISSION_SECONDS]
    cumulative.append(("+Inf", float(len(values))))
    return cumulative, float(sum(values))


@dataclass
class CapacitySeries:
    """The values of one refresh, keyed as their labels."""

    holding: dict[tuple[str, str], float] = field(default_factory=dict)  # (project, slot)
    waiting: dict[str, float] = field(default_factory=dict)  # project
    oldest_wait: dict[str, float] = field(default_factory=dict)  # project
    slots: dict[tuple[str, str], float] = field(default_factory=dict)  # (executor, slot)
    quota: dict[tuple[str, str, str, str], float] = field(
        default_factory=dict
    )  # (executor, quota, resource, kind)
    usage: dict[tuple[str, str], float] = field(default_factory=dict)  # (executor, what)
    reported_at: dict[str, float] = field(default_factory=dict)  # executor
    admission: tuple[list[tuple[str, float]], float] = field(default_factory=lambda: _buckets([]))


def quantity(resource: str, value: str) -> float | None:
    """A quota's quantity as a number: cores for CPU, bytes for memory and storage, a count otherwise."""
    try:
        if "cpu" in resource:
            return cpu_cores(value)
        if "memory" in resource or "storage" in resource:
            return memory_bytes(value)
        return float(value)
    except ValueError:
        return None


def _aware(moment: datetime) -> datetime:
    return aware(moment) or moment


async def capacity_series(session: AsyncSession, now: datetime, personal: set[str]) -> CapacitySeries:
    """One refresh's values; `personal` holds the slugs of the personal spaces (summed under `personal`)."""
    from .services.capacity import executor_reports

    series = CapacitySeries()
    await _occupation(session, now, personal, series)
    series.admission = await _admission(session, now)
    for report in await executor_reports(session):
        _report(report, series)
    return series


async def _occupation(
    session: AsyncSession, now: datetime, personal: set[str], series: CapacitySeries
) -> None:
    from .services.capacity import occupancy

    for line in await occupancy(session, None):
        project = "personal" if line.project in personal else line.project
        for slot, count in (("agent", line.agents_running), ("job", line.jobs_running)):
            if count:
                series.holding[(project, slot)] = series.holding.get((project, slot), 0.0) + count
        if line.queued:
            series.waiting[project] = series.waiting.get(project, 0.0) + line.queued
        if line.oldest_queued_at is not None:
            wait = max(0.0, (now - _aware(line.oldest_queued_at)).total_seconds())
            series.oldest_wait[project] = max(series.oldest_wait.get(project, 0.0), wait)


async def _admission(session: AsyncSession, now: datetime) -> tuple[list[tuple[str, float]], float]:
    from .db.models import Run

    admitted = await session.execute(
        select(Run.started_at, Run.admitted_at).where(
            Run.admitted_at.is_not(None),
            Run.started_at.is_not(None),
            Run.admitted_at >= now - ADMISSION_WINDOW,
        )
    )
    waits = [max(0.0, (_aware(a) - _aware(q)).total_seconds()) for q, a in admitted.all() if q and a]
    return _buckets(waits)


def _report(report: Any, series: CapacitySeries) -> None:
    name = report.executor
    for slot, cap in (
        ("agent", report.max_active),
        ("job", report.max_active_jobs),
        ("per_project", report.max_active_per_project),
    ):
        if cap:
            series.slots[(name, slot)] = float(cap)
    for quota in report.quotas:
        for kind, values in (("hard", quota.hard), ("used", quota.used)):
            for resource, raw in values.items():
                number = quantity(resource, raw)
                if number is not None:
                    series.quota[(name, quota.name, resource, kind)] = number
    if report.usage is not None:
        series.usage[(name, "pods")] = float(report.usage.pods)
        if report.usage.cpu:
            series.usage[(name, "cpu_cores")] = cpu_cores(report.usage.cpu)
        if report.usage.memory:
            series.usage[(name, "memory_bytes")] = memory_bytes(report.usage.memory)
    if report.reported_at is not None:
        series.reported_at[name] = _aware(report.reported_at).timestamp()


def capacity_families(s: CapacitySeries) -> list[Any]:
    """The series, rendered from one refresh's values."""
    families: list[Any] = []

    def gauge(name: str, doc: str, labels: list[str], values: dict[Any, float]) -> None:
        family = GaugeMetricFamily(name, doc, labels=labels)
        for key, value in values.items():
            family.add_metric(list(key) if isinstance(key, tuple) else [key], value)
        families.append(family)

    gauge(
        "tranibor_runs_holding_slot",
        "Runs holding a slot now, per project and slot (`agent`, or a `job` step's own, ADR 0332)",
        ["project", "slot"],
        s.holding,
    )
    gauge(
        "tranibor_runs_waiting_for_slot", "Runs waiting for a slot now, per project", ["project"], s.waiting
    )
    gauge(
        "tranibor_run_oldest_wait_seconds",
        "How long the longest-waiting run of a project has waited for its slot",
        ["project"],
        s.oldest_wait,
    )
    families.append(
        HistogramMetricFamily(
            "tranibor_run_admission_wait_seconds",
            "From a run's creation to its slot (admitted runs of the last 7 days, ADR 0326)",
            buckets=s.admission[0],
            sum_value=s.admission[1],
        )
    )
    gauge(
        "tranibor_runner_slots",
        "The executor's caps, as it last reported them (`agent`, `job`, `per_project`; absent: no ceiling)",
        ["executor", "slot"],
        s.slots,
    )
    gauge(
        "tranibor_runner_namespace_quota",
        "The runs' namespace's ResourceQuotas (`hard`, `used`): cores, bytes or a count",
        ["executor", "quota", "resource", "kind"],
        s.quota,
    )
    gauge(
        "tranibor_runner_usage",
        "What the runs' pods use now, per the cluster's metrics API (`pods`, `cpu_cores`, `memory_bytes`)",
        ["executor", "what"],
        s.usage,
    )
    gauge(
        "tranibor_runner_report_timestamp_seconds",
        "When the executor last reported its capacity",
        ["executor"],
        s.reported_at,
    )
    return families
