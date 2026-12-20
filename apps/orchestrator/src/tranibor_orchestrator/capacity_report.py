# SPDX-License-Identifier: Apache-2.0
"""The executor's own account of what the runs may hold, written where the console reads it (ADR 0340).

The worker that runs the executor's activities is the one process that holds both the executor's settings
and its right to read the cluster: it asks the deployment's executor to describe itself
(`describe_capacity`) and keeps the latest report in `runner_capacity_reports`, at its start and every
`REPORT_EVERY_SECONDS`. A report that fails is logged and tried again at the next turn: it never stops a
worker, and the console then says how old the last report is.
"""

from __future__ import annotations

import asyncio
import os
import socket
from typing import Any

import structlog
from tranibor_core.domain import utcnow
from tranibor_core.runner_capacity import REPORT_EVERY_SECONDS, RunnerCapacity

from .config import get_settings

logger = structlog.get_logger(__name__)


def _deployment_executor() -> Any:
    from tranibor_adapters.registry import build, default_executor_kind

    return build("runtime", default_executor_kind(), {})


async def describe(executor: Any, namespace: str) -> RunnerCapacity:
    """The executor's report, or the little a report can say of an executor that does not describe itself."""
    kind = str(getattr(getattr(executor, "kind", None), "value", getattr(executor, "kind", "")) or "unknown")
    describe_capacity = getattr(executor, "describe_capacity", None)
    if describe_capacity is None:
        return RunnerCapacity(executor=kind, gaps=[f"the {kind} executor does not describe its capacity"])
    report: RunnerCapacity = await describe_capacity(namespace)
    return report


async def write_report(report: RunnerCapacity) -> None:
    """Keep `report` as its executor's latest, in the platform's scope (no organisation owns the table)."""
    from tranibor_api.db.models import RunnerCapacityReport
    from tranibor_api.db.session import session_scope

    now = utcnow()
    stamped = report.model_copy(
        update={"reported_at": now, "reported_by": os.environ.get("HOSTNAME") or socket.gethostname()}
    )
    async with session_scope(orgs="*") as session:
        row = await session.get(RunnerCapacityReport, stamped.executor)
        if row is None:
            row = RunnerCapacityReport(executor=stamped.executor)
            session.add(row)
        row.report = stamped.model_dump(mode="json")
        row.reported_at = now


async def report_once(executor: Any | None = None) -> RunnerCapacity | None:
    """One report, written: the report, or None when it could not be made (logged)."""
    try:
        executor = executor if executor is not None else _deployment_executor()
        report = await describe(executor, str(get_settings().runner_namespace_pattern))
        await write_report(report)
    except Exception as exc:  # a report is information: it never stops a worker
        logger.warning("capacity.report_failed", error=str(exc)[:300])
        return None
    logger.info("capacity.reported", executor=report.executor, gaps=len(report.gaps))
    return report


async def report_forever(every_s: float = REPORT_EVERY_SECONDS) -> None:
    """Report at once, then every `every_s` seconds, for as long as the worker runs."""
    executor: Any | None = None
    while True:
        if executor is None:
            try:
                executor = _deployment_executor()
            except Exception as exc:
                logger.warning("capacity.executor_not_built", error=str(exc)[:300])
        if executor is not None:
            await report_once(executor)
        await asyncio.sleep(every_s)
