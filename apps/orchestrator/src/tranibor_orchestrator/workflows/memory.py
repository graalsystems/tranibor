# SPDX-License-Identifier: Apache-2.0
"""`MemoryIngestion`: scheduled import tracker/SCM/CD to memory (docs/plan/04)."""

from __future__ import annotations

import asyncio
import contextlib
from collections import deque
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from temporalio import workflow
from temporalio.common import RetryPolicy
from temporalio.exceptions import ActivityError

from .scheduling import execute_on_its_queue

with workflow.unsafe.imports_passed_through():
    from ..activities import memory as memory_activities

RETRY = RetryPolicy(maximum_attempts=3, initial_interval=timedelta(seconds=5))
#: `workflow.patched` id (S51-02): a loop past `max_cycles` continues as new instead of returning.
LOOP_CONTINUES = "memory-loop-continues-as-new"
#: `workflow.patched` id: a cycle whose activity failed (its retries spent) no longer ends the loop.
CYCLE_FAILURE_SURVIVED = "memory-loop-survives-a-failed-cycle"
DEFAULT_SOURCES = ["closed_issues", "merged_prs", "adr", "docs", "deployments", "run_lessons"]


@dataclass
class MemoryInput:
    project_slug: str
    interval_minutes: int = 15
    sources: list[str] | None = None
    max_cycles: int = 96
    org: str = ""
    ab_report_weeks: int = 4
    last_report_week: int = 0
    #: Cursor of the `run_lessons` source (ISO timestamp): runs touched after it are not yet ingested.
    run_lessons_since: str = ""
    #: Cursor of the stateful sources (`closed_issues`, `findings`, `deployments`; ISO timestamp): the start
    #: of the last pass that succeeded. Without it every pass re-sent all of them, unchanged.
    facts_since: str = ""
    #: The project's organisation (its id): a slug alone may name a project in several organisations. Not
    #: `org`, which also makes the loop post the organisation's weekly report.
    project_org_id: str = ""


@workflow.defn(name="MemoryIngestion", sandboxed=False)
class MemoryIngestion:
    def __init__(self) -> None:
        self.events: deque[dict[str, Any]] = deque()
        self.requested: list[str] | None = None
        self.cycles = 0
        self.ingested = 0
        self.stopped = False
        self.last_report_week = 0
        self.last_report: dict[str, Any] = {}
        self.run_lessons_since = ""
        self.facts_since = ""

    @workflow.signal
    def reimport(self, payload: dict[str, Any]) -> None:
        self.requested = list(payload.get("sources") or DEFAULT_SOURCES)

    @workflow.signal
    def alert(self, payload: dict[str, Any]) -> None:
        """An alert becomes an incident in memory, without waiting for the next cycle."""
        self.events.append(payload)

    @workflow.signal
    def stop(self, payload: dict[str, Any]) -> None:
        self.stopped = True

    @workflow.signal
    def ab_report_now(self, payload: dict[str, Any] | None = None) -> None:
        """Force the A/B report at the next cycle, without waiting for the week to change."""
        self.last_report_week = 0

    @workflow.query
    def status(self) -> dict[str, Any]:
        return {
            "cycles": self.cycles,
            "ingested": self.ingested,
            "queued": len(self.events),
            "last_report": self.last_report,
        }

    @workflow.run
    async def run(self, payload: dict[str, Any]) -> dict[str, Any]:
        params = MemoryInput(**payload)
        sources = params.sources or DEFAULT_SOURCES
        self.run_lessons_since = params.run_lessons_since
        self.facts_since = params.facts_since
        while self.cycles < params.max_cycles and not self.stopped:
            with contextlib.suppress(asyncio.TimeoutError):
                await workflow.wait_condition(
                    lambda: bool(self.events) or self.requested is not None or self.stopped,
                    timeout=timedelta(minutes=params.interval_minutes),
                )
            while self.events:
                event = self.events.popleft()
                await self._attempt(
                    memory_activities.ingest_alert,
                    {**self._scope(params), "event": event},
                    timedelta(minutes=2),
                )
            reimport = self.requested is not None
            wanted = self.requested or sources
            self.requested = None
            request: dict[str, Any] = {**self._scope(params), "sources": wanted}
            if params.org:  # the project is the organisation's: a slug alone may name two
                request["org"] = params.org
            if self.run_lessons_since and not reimport:  # a requested re-import reads everything again
                request["run_lessons_since"] = self.run_lessons_since
            if self.facts_since and not reimport:
                request["facts_since"] = self.facts_since
            # A failed cycle is recorded by the activity (`memory_ingestions`) and tried again at the next.
            ingest = memory_activities.ingest_sources
            outcome = await self._attempt(ingest, request, timedelta(minutes=15)) or {}
            self.run_lessons_since = str(outcome.get("run_lessons_watermark") or self.run_lessons_since)
            self.facts_since = str(outcome.get("facts_watermark") or self.facts_since)
            self.ingested += int(outcome.get("facts", 0))
            self.cycles += 1
            await self._weekly_ab_report(params)
            if workflow.info().get_current_history_length() > 10_000:
                workflow.continue_as_new(self._carried(payload))
        if not self.stopped and workflow.patched(LOOP_CONTINUES):
            # The loop is a project's for its whole life (S51-02): a completed `mem-<org id>-<slug>` cannot be
            # started again under its id (the start reuses only a FAILED id), so after `max_cycles` it
            # carries on as a new run instead of returning. Only `stop` (the project archived) ends it.
            workflow.continue_as_new(self._carried(payload))
        return {"cycles": self.cycles, "ingested": self.ingested}

    @staticmethod
    async def _attempt(activity: Any, request: dict[str, Any], limit: timedelta) -> dict[str, Any] | None:
        """The activity's result, or None when its retries are spent: the loop is a project's for its whole
        life, and one refusal of the memory backend (a timeout, an outage) used to end it until the
        orchestrator worker's next start. A history recorded before the patch still fails there."""
        try:
            result: dict[str, Any] = await execute_on_its_queue(
                activity, request, start_to_close_timeout=limit, retry_policy=RETRY
            )
        except ActivityError as error:
            if not workflow.patched(CYCLE_FAILURE_SURVIVED):
                raise
            workflow.logger.warning(
                "memory cycle failed, the loop carries on",
                extra={
                    "project": request.get("project_slug") or request.get("org"),
                    "error": str(error.cause),
                },
            )
            return None
        return result

    @staticmethod
    def _scope(params: MemoryInput) -> dict[str, Any]:
        """Which project the activities load: its slug, and its organisation when the loop knows it."""
        scope: dict[str, Any] = {"project_slug": params.project_slug}
        if params.project_org_id:
            scope["project_org_id"] = params.project_org_id
        return scope

    def _carried(self, payload: dict[str, Any]) -> dict[str, Any]:
        """The payload of the next run: what the loop remembers goes with it."""
        return {
            **payload,
            "last_report_week": self.last_report_week,
            "run_lessons_since": self.run_lessons_since,
            "facts_since": self.facts_since,
        }

    async def _weekly_ab_report(self, params: MemoryInput) -> None:
        """Once per ISO week: does the memory pay off? (docs/plan/04, decision 4)

        `workflow.now()` is deterministic: the report goes out once a week, even if the workflow
        is replayed or resumes after a `continue_as_new`.
        """
        if not params.org:
            return
        year, week, _ = workflow.now().isocalendar()
        if week == (self.last_report_week or params.last_report_week):
            return
        report = await self._attempt(
            memory_activities.memory_ab_report,
            {
                "org": params.org,
                "weeks": params.ab_report_weeks,
                "notify": True,
                # The loops of an organisation's projects each ask for it: one notice a week, not one each.
                "period": f"{year}-W{week:02d}",
            },
            timedelta(minutes=5),
        )
        if report is None:  # not sent: the next cycle sends it
            return
        self.last_report = report
        self.last_report_week = week
