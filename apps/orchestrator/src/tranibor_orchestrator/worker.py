# SPDX-License-Identifier: Apache-2.0
"""Temporal workers: one deployment per task queue (docs/plan/02 §2.1)."""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import signal
from datetime import timedelta
from typing import Any, TypedDict

from tranibor_api.logging import configure_logging, get_logger
from tranibor_api.services.egress_calls import write_calls_forever
from tranibor_api.services.projects import Loop, active_projects
from tranibor_core import telemetry

from .config import ALL_QUEUES, OrchestratorSettings, get_settings
from .extension_parts import all_activities, all_workflows, extension_parts
from .outage import OutageInterceptor
from .queues import ACTIVITIES_BY_QUEUE, WAIT_QUEUE, WAITS, queues_served

logger = get_logger("choregos.worker")


def activities_for(queue: str) -> list[Any]:
    """The `orchestrator` queue carries everything; the others carry their specialty.

    The net is deliberate: the workflows now schedule each activity on its own queue
    (`workflows.scheduling`), but a task already waiting on `orchestrator` at the time of a version
    upgrade must not be left orphaned. The split is guaranteed by a test, not by an absence of
    registration. The extensions' activities (the worker seam, ADR 0181 round D) are in it, placed on
    their queues once `all_activities` resolved them.
    """
    everything = all_activities()
    if queue == "orchestrator":
        return everything
    names = WAITS if queue == WAIT_QUEUE else ACTIVITIES_BY_QUEUE.get(queue, ())
    selected: list[Any] = []
    for candidate in everything:
        definition = getattr(candidate, "__temporal_activity_definition", None)
        if definition is not None and getattr(definition, "name", "") in names:
            selected.append(candidate)
    return selected


async def start_reconciliation_loops() -> list[str]:
    """One catch-up loop per active project that needs one (S3-06, S105-19).

    The start is idempotent: restarting a worker does not create a second loop, and a project added
    afterwards is picked up at the next restart or by the API. A member's space gets one only when it has
    something to catch up (schedules, an open work item): the loops of the others are stopped, so that an
    upgrade cleans up the ones an earlier start gave every space (#3843). A space's loop comes back when a
    work item is born in it (`ensure_tracker_reconciliation`).
    """
    from tranibor_core.temporal_connection import organisation_scope

    from .train_client import retire_legacy_reconciliation_loop, start_reconciliation_loop

    settings = get_settings()
    if settings.reconcile_interval_seconds <= 0:
        logger.info("tracker catch-up disabled")
        return []
    slugs = await active_projects(loop="reconciliation")
    started: list[str] = []
    for slug, org_id in slugs:
        # The loop's payloads under its organisation's key (ADR 0225).
        with organisation_scope(org_id):
            fresh = await start_reconciliation_loop(slug, org_id)
            # A loop started before the id carried the organisation would poll beside the new one.
            await retire_legacy_reconciliation_loop(slug, org_id)
        if fresh:
            started.append(slug)
    stopped = await _stop_idle_loops("reconciliation")
    logger.info("tracker catch-up", projects=len(slugs), started=len(started), stopped=stopped)
    return started


async def start_memory_loops() -> list[str]:
    """One memory loop per active project whose policy keeps memory (S51-02) and that has something to
    ingest (S105-19).

    Idempotent like the tracker loops: restarting a worker does not create a second loop, and a loop
    that died in failure starts again. A project whose policy says `memory.enabled: false` gets none, and
    neither does a member's space with no work item: its loop is stopped (#3843), and comes back when a
    work item is born in it (`ensure_memory_ingestion`).
    """
    from tranibor_core.temporal_connection import organisation_scope

    from .train_client import retire_legacy_memory_loop, start_memory_loop

    slugs = await active_projects(loop="memory")
    started: list[str] = []
    for slug, org_id in slugs:
        with organisation_scope(org_id):
            fresh = await start_memory_loop(slug, org_id)
            # A loop started before the id carried the organisation would run beside the new one.
            await retire_legacy_memory_loop(slug, org_id)
        if fresh:
            started.append(slug)
    stopped = await _stop_idle_loops("memory")
    logger.info("memory loops", projects=len(slugs), started=len(started), stopped=stopped)
    return started


async def _stop_idle_loops(loop: Loop) -> int:
    """Send `stop` to the `loop` of every active space that needs none; the number of running loops that
    received it. Best effort: a loop that does not run is the expected case, and a failure is logged."""
    from tranibor_core.memory_scope import memory_loop_id
    from tranibor_core.reconciliation_scope import reconciliation_loop_id
    from tranibor_core.temporal_connection import organisation_scope

    from .train_client import stop_loop

    loop_id = reconciliation_loop_id if loop == "reconciliation" else memory_loop_id
    stopped = 0
    for slug, org_id in await active_projects(loop=loop, idle=True):
        workflow_id = loop_id(slug, org_id)
        try:
            with organisation_scope(org_id):
                stopped += await stop_loop(workflow_id)
        except Exception as error:  # deliberately broad: a stop that fails must not stop the worker's start
            logger.warning("idle loop not stopped", project=slug, workflow_id=workflow_id, error=str(error))
    return stopped


async def start_knowledge_sync_loops() -> list[str]:
    """One sync loop per knowledge source (S33-04). Idempotent like the tracker loops: the API
    starts a source's loop when it creates it; the worker restarts the ones a failure ended."""
    from sqlalchemy import select
    from tranibor_api.db.models import KnowledgeSource, Organization
    from tranibor_api.db.session import session_scope
    from tranibor_api.temporal import knowledge_sync_id
    from tranibor_core.temporal_connection import organisation_scope

    from .train_client import start_workflow_once

    async with session_scope(orgs="*") as session:
        rows = (
            await session.execute(
                select(
                    Organization.slug,
                    KnowledgeSource.id,
                    KnowledgeSource.interval_minutes,
                    KnowledgeSource.org_id,
                ).join(Organization, Organization.id == KnowledgeSource.org_id)
            )
        ).tuples()
        sources = list(rows)
    started: list[str] = []
    for org, source_id, minutes, org_id in sources:
        with organisation_scope(org_id):
            fresh = await start_workflow_once(
                "KnowledgeSync",
                knowledge_sync_id(source_id),
                {"org": org, "source_id": source_id, "interval_seconds": minutes * 60},
                relancer_si_echoue=True,  # lang: fr-ok (the keyword test_reconciliation pins)
            )
        if fresh:
            started.append(source_id)
    logger.info("knowledge sync loops", sources=len(sources), started=len(started))
    return started


async def start_app_rollouts() -> list[str]:
    """The pass of every rollout that should be running (S112-43): one whose start was lost, or whose run a
    failure ended, starts again and goes on where its rows are."""
    from tranibor_core.temporal_connection import organisation_scope

    from .activities.base import rollout_passes
    from .train_client import start_workflow_once

    started: list[str] = []
    for org_id, org, rollout_id in await rollout_passes.unfinished():
        with organisation_scope(org_id):
            fresh = await start_workflow_once(
                "AppRollout",
                rollout_passes.workflow_id(org, rollout_id),
                {"rollout_id": rollout_id, "org": org, "org_id": org_id},
                relancer_si_echoue=True,  # lang: fr-ok (the keyword test_reconciliation pins)
            )
        if fresh:
            started.append(rollout_id)
    logger.info("app rollouts", started=len(started))
    return started


async def run_start_hooks(client: Any) -> list[str]:
    """Each extension's `on_start` (`WorkerParts`): what an upgrade does to its running workflows, such as
    ending the release trains (ADR 0302). Returns the plugins whose hook ran to its end: a hook that fails is
    logged and leaves the worker, its other queues and the other plugins' hooks alone."""
    ran: list[str] = []
    for plugin, parts in extension_parts():
        if parts.on_start is None:
            continue
        try:
            await parts.on_start(client)
        except Exception as error:
            logger.warning("worker.start_hook_failed", plugin=plugin, error=str(error)[:300])
            continue
        ran.append(plugin)
    return ran


class ConcurrencyOptions(TypedDict):
    max_concurrent_activities: int
    max_concurrent_workflow_tasks: int
    max_concurrent_local_activities: int
    max_cached_workflows: int


def concurrency_options(settings: OrchestratorSettings, queue: str = "") -> ConcurrencyOptions:
    """The `Worker` keywords that bound one process's load (S80-07a): settings, not literals. The queue of
    the waits has a bound of its own (ADR 0371)."""
    waits = queue == WAIT_QUEUE
    return {
        "max_concurrent_activities": settings.worker_max_concurrent_waits
        if waits
        else settings.worker_max_concurrent_activities,
        "max_concurrent_workflow_tasks": settings.worker_max_concurrent_workflow_tasks,
        "max_concurrent_local_activities": settings.worker_max_concurrent_local_activities,
        "max_cached_workflows": settings.worker_max_cached_workflows,
    }


async def fit_the_pool(queues: list[str], settings: OrchestratorSettings) -> dict[str, int]:
    """Make this process's activities queue for a database connection rather than fail (#2331).

    One process runs `worker_max_concurrent_activities` activities on EACH of its queues (the local
    install's `worker-local` serves four: 80), against one pool of `size + overflow` connections (15 by
    default), sized for PostgreSQL's `max_connections`, not for the activities. When the database slows
    down, the activities queue for a connection: they now wait `worker_db_pool_timeout_s` for one,
    instead of the API's 10 s, after which each failed and was retried from its start. When the
    activities can outnumber the connections, the start says so, with the settings that move it.

    The runs followed on the queue of the waits (ADR 0371) are not counted: each holds a connection for the
    few milliseconds of a read, not for its length."""
    from .activities.base import queue_activities_for_connections

    capacity = await queue_activities_for_connections(settings.worker_db_pool_timeout_s)
    activities = len(queues) * settings.worker_max_concurrent_activities
    fit = {"activities": activities, "connections": capacity, "wait_s": settings.worker_db_pool_timeout_s}
    if capacity and activities > capacity:
        logger.warning(
            "worker.activities_outnumber_connections",
            **fit,
            settings="TRANIBOR_WORKER_MAX_CONCURRENT_ACTIVITIES, TRANIBOR_DB_POOL_SIZE, "
            "TRANIBOR_DB_MAX_OVERFLOW, TRANIBOR_WORKER_DB_POOL_TIMEOUT_S",
        )
    return fit


def build_workers(client: Any, queues: list[str], settings: OrchestratorSettings) -> list[Any]:
    """One `Worker` per queue, registered as the chart's deployments are (shared with the inline demo
    worker of ADR 0212, so that a demo never registers anything the product does not), and one for the runs
    followed beside `executor` (ADR 0371): `start_run`, on `executor`, sends them there, so the process that
    serves the one always serves the other."""
    from temporalio.worker import Worker

    # The core's workflows and the extensions' (the worker seam): a clash of names stops the start here.
    workflows = all_workflows()
    return [
        Worker(
            client,
            task_queue=queue,
            workflows=workflows if queue == "orchestrator" else [],
            activities=activities_for(queue),
            interceptors=[OutageInterceptor()],
            graceful_shutdown_timeout=timedelta(seconds=settings.worker_graceful_shutdown_s),
            **concurrency_options(settings, queue),
        )
        for queue in queues_served(queues)
    ]


async def _cancelled(task: asyncio.Task[None]) -> None:
    """Stop a background task and wait for its last words."""
    task.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await task


def stop_on_signals() -> asyncio.Event:
    """Set when the process is told to stop (`SIGTERM`, what a release sends a pod, or `SIGINT`)."""
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for told in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(told, stop.set)
    return stop


async def drain_when_told(workers: list[Any], stop: asyncio.Event) -> None:
    """Runs until `stop`, then shuts every queue's worker down at once, not one after the other: the pod's
    grace period covers one drain, not one per queue.

    A worker told to stop takes no more work, lets what runs finish for `worker_graceful_shutdown_s`, then
    cancels it and says so to Temporal, which hands it to another worker at once. A process that dies
    without saying anything is only noticed at the activity's heartbeat or time limit, minutes later."""
    await stop.wait()
    logger.info("workers draining", workers=len(workers))
    await asyncio.gather(*(worker.shutdown() for worker in workers))
    logger.info("workers drained")


async def run_worker(queues: list[str]) -> None:
    from tranibor_adapters import load_extensions
    from tranibor_core.temporal_connection import TemporalSecurity, connect_temporal

    # Extensions also declare EFFECTS of governed actions (ADR 0035): the API knows them in order
    # to propose, and the worker must know them in order to PLAY them. It did not load them, so an
    # extension's effect was "unknown" in the very place where it had to run (S20-08).
    load_extensions()  # lang: fr-ok (renamed by S45-10)
    settings = get_settings()
    # Before anything connects: no fakes in staging and prod (S80-03).
    settings.refuse_fakes_in_production()
    # A person's model subscription is never a platform process's (ADR 0264).
    from tranibor_core.subscription_credentials import refuse_in_environment

    refuse_in_environment("orchestrator's workers")
    # Before the first session: the pool's wait is set when the engine is built (#2331).
    pool = await fit_the_pool(queues, settings)
    # An organisation's payloads under its own data key, read through the deployment's key wrapper
    # (ADR 0225): installed before the converter is built, so every client of this process carries it.
    from tranibor_api.services.temporal_keys import install_organisation_data_keys

    data_keys = install_organisation_data_keys()
    # The workers decode what the clients encode: one converter for the whole deployment (ADR 0183).
    security = TemporalSecurity.from_env()
    # No clear payloads in staging and prod unless the operator said so (ADR 0220).
    security.refuse_clear_in_production(settings.env)
    client = await connect_temporal(settings.temporal_address, settings.temporal_namespace, security=security)
    workers = build_workers(client, queues, settings)
    stop = stop_on_signals()
    logger.info(
        "workers started",
        queues=queues_served(queues),
        max_concurrent_waits=settings.worker_max_concurrent_waits,
        address=settings.temporal_address,
        **concurrency_options(settings),
        pool_connections=pool["connections"],
        pool_wait_s=pool["wait_s"],
        tls=security.tls,
        payload_codec=security.encrypts,
        organisation_data_keys=data_keys is not None,
    )
    async with contextlib.AsyncExitStack() as stack:
        for worker in workers:
            await stack.enter_async_context(worker)
        # When each opened host was last called, by this process too (ADR 0066).
        stack.push_async_callback(_cancelled, asyncio.create_task(write_calls_forever()))
        if "executor" in queues:
            # The executor's own account of what the runs may hold, for the console (ADR 0340).
            from .capacity_report import report_forever

            reporting = asyncio.create_task(report_forever())
            stack.callback(reporting.cancel)
        if "orchestrator" in queues:
            await start_reconciliation_loops()
            await start_memory_loops()
            await start_knowledge_sync_loops()
            await start_app_rollouts()
            await run_start_hooks(client)
        await drain_when_told(workers, stop)


def main() -> None:
    parser = argparse.ArgumentParser(description="Workers Temporal de Tranibor")
    parser.add_argument(
        "--queues",
        default=",".join(ALL_QUEUES),
        help=f"comma-separated task queues (default: {','.join(ALL_QUEUES)})",
    )
    args = parser.parse_args()
    settings = get_settings()
    configure_logging(settings.log_level, settings.log_json)
    telemetry.configure_tracing("choregos-orchestrator")
    queues = [queue.strip() for queue in args.queues.split(",") if queue.strip()]
    try:
        asyncio.run(run_worker(queues))
    finally:
        telemetry.shutdown_tracing()


if __name__ == "__main__":
    main()
