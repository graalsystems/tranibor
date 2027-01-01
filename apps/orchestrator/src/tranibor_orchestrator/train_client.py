# SPDX-License-Identifier: Apache-2.0
"""Sending signals to Temporal workflows from an activity (findings, memory). The module
keeps the name of the release train it first served (removed by ADR 0302).

In fakes mode, the signals are queued in memory: the demo and the tests work without a Temporal
server, and the content of the signals stays checkable.
"""

from __future__ import annotations

import asyncio
from collections import defaultdict
from typing import Any

from tranibor_core.memory_scope import memory_loop_id
from tranibor_core.reconciliation_scope import reconciliation_loop_id

from .config import get_settings

_FAKE_SIGNALS: dict[str, list[tuple[str, dict[str, Any]]]] = defaultdict(list)
_FAKE_STARTS: dict[str, dict[str, Any]] = {}
_FAKE_RESTARTS: list[str] = []


def fake_signals(workflow_id: str | None = None) -> Any:
    if workflow_id is None:
        return dict(_FAKE_SIGNALS)
    return list(_FAKE_SIGNALS.get(workflow_id, []))


def fake_starts() -> dict[str, dict[str, Any]]:
    return dict(_FAKE_STARTS)


def fake_restarts() -> list[str]:
    """The ids `restart_interpreter` started a new pass under, in order (C1)."""
    return list(_FAKE_RESTARTS)


#: The process's client and what it was opened for: an event loop, a server, the data keys installed then.
_CLIENT: dict[tuple[Any, ...], asyncio.Future[Any]] = {}


async def _connect() -> Any:
    """The process's client, the deployment's way: TLS and the payload codec when configured (ADR 0183).

    One connection for all the starts and signals: the catch-up makes one per open work item, every
    minute. The organisation a payload is sealed under is read when it is encoded, not here. A
    connection that failed is not kept."""
    from tranibor_core.temporal_connection import connect_temporal, installed_data_keys

    settings = get_settings()
    key = (
        asyncio.get_running_loop(),
        settings.temporal_address,
        settings.temporal_namespace,
        installed_data_keys(),
    )
    opening = _CLIENT.get(key)
    if opening is None or (opening.done() and (opening.cancelled() or opening.exception() is not None)):
        _CLIENT.clear()
        opening = _CLIENT[key] = asyncio.ensure_future(
            connect_temporal(settings.temporal_address, settings.temporal_namespace)
        )
    # Shielded: one caller cancelled must not cancel the connection the others await.
    return await asyncio.shield(opening)


def _memo() -> dict[str, str] | None:
    """The workflow's memo: the organisation in scope (ADR 0220), so that a later signal finds its key."""
    from tranibor_core.temporal_connection import ORG_MEMO, current_organisation

    org_id = current_organisation()
    return {ORG_MEMO: org_id} if org_id else None


def clear_fake_signals() -> None:
    _FAKE_SIGNALS.clear()
    _FAKE_STARTS.clear()
    _FAKE_RESTARTS.clear()


async def _holds_its_id(client: Any, workflow_id: str, *, failed_runs_again: bool) -> bool:
    """Whether `workflow_id` already has a run that a start would not replace.

    Asked BEFORE the start: Temporal writes the first history branch of a new run and only then finds the id
    taken, so every refused start leaves an orphan branch behind. The catch-up asks every minute for every
    open work item: that had left 220 000 of them in one deployment's database."""
    from temporalio.client import WorkflowExecutionStatus
    from temporalio.service import RPCError, RPCStatusCode

    try:
        run = await client.get_workflow_handle(workflow_id).describe()
    except RPCError as error:
        if error.status is RPCStatusCode.NOT_FOUND:
            return False
        raise
    if not failed_runs_again:
        return True
    # What `ALLOW_DUPLICATE_FAILED_ONLY` lets run again: anything closed that did not complete.
    return run.status in {
        WorkflowExecutionStatus.RUNNING,
        WorkflowExecutionStatus.COMPLETED,
        WorkflowExecutionStatus.CONTINUED_AS_NEW,
    }


async def start_workflow_once(
    name: str,
    workflow_id: str,
    payload: dict[str, Any],
    *,
    relancer_si_echoue: bool = False,  # lang: fr-ok (the keyword test_reconciliation pins)
) -> bool:
    """Start a workflow unless one already exists under this id.

    Returns `True` if this start created the workflow, `False` when one is already there, running or
    ended. A deterministic id makes the gesture replayable: neither the periodic catch-up nor a replayed
    webhook can run the same ticket twice.
    """
    settings = get_settings()
    if settings.fakes:
        if workflow_id in _FAKE_STARTS:
            return False
        _FAKE_STARTS[workflow_id] = payload
        return True
    from temporalio.common import WorkflowIDConflictPolicy, WorkflowIDReusePolicy
    from temporalio.exceptions import WorkflowAlreadyStartedError

    client = await _connect()
    if await _holds_its_id(client, workflow_id, failed_runs_again=relancer_si_echoue):  # lang: fr-ok
        return False
    try:
        await client.start_workflow(
            name,
            payload,
            id=workflow_id,
            task_queue="orchestrator",
            memo=_memo(),
            # Two callers may both have found the id free. Already finished for this ticket: it is not
            # started again. Already running: the later caller is told so (`FAIL`); joining the run
            # (`USE_EXISTING`) answered it "started" for a run it had not created.
            # A loop (a project's catch-up) that died in failure restarts; a ticket never does.
            id_reuse_policy=WorkflowIDReusePolicy.ALLOW_DUPLICATE_FAILED_ONLY
            if relancer_si_echoue  # lang: fr-ok (the keyword test_reconciliation pins)
            else WorkflowIDReusePolicy.REJECT_DUPLICATE,
            id_conflict_policy=WorkflowIDConflictPolicy.FAIL,
        )
    except WorkflowAlreadyStartedError:
        return False
    return True


async def restart_interpreter(workflow_id: str, payload: dict[str, Any]) -> None:
    """A new pass of an ENDED work item (C1): the next run of its interpreter id, even after a completed
    one (`ALLOW_DUPLICATE`). Called only once `services.recurrence.reopen_work_item` claimed the pass,
    so a second caller never gets here. A run still finishing is past its close-out: terminated."""
    settings = get_settings()
    if settings.fakes:
        _FAKE_STARTS[workflow_id] = payload
        _FAKE_RESTARTS.append(workflow_id)
        return
    from temporalio.common import WorkflowIDConflictPolicy, WorkflowIDReusePolicy

    client = await _connect()
    await client.start_workflow(
        "WorkflowInterpreter",
        payload,
        id=workflow_id,
        task_queue="orchestrator",
        memo=_memo(),
        id_reuse_policy=WorkflowIDReusePolicy.ALLOW_DUPLICATE,
        id_conflict_policy=WorkflowIDConflictPolicy.TERMINATE_EXISTING,
    )


async def start_reconciliation_loop(project_slug: str, org_id: str = "") -> bool:
    """Start a project's tracker catch-up loop (`reconcile-<org id>-<slug>`); `False` if one already runs.

    The loop carries its organisation (#3222): a slug alone may name a project in two organisations,
    which `load_project` refuses. Without `org_id`, the id and input before that fix.

    Called when the worker starts, for every active project, and when a project becomes active:
    before, a project activated after the worker had started was never polled until its restart.
    """
    settings = get_settings()
    if settings.reconcile_interval_seconds <= 0:
        return False
    return await start_workflow_once(
        "TrackerReconciliation",
        reconciliation_loop_id(project_slug, org_id),
        {
            "project_slug": project_slug,
            **({"project_org_id": org_id} if org_id else {}),
            "interval_seconds": settings.reconcile_interval_seconds,
        },
        # A loop that died in failure restarts when the worker starts (S22-06).
        relancer_si_echoue=True,  # lang: fr-ok (the keyword test_reconciliation pins)
    )


async def start_memory_loop(project_slug: str, org_id: str = "") -> bool:
    """Start a project's memory loop (`mem-<org id>-<slug>`, `MemoryIngestion`); `False` if one already runs.

    Nothing started it before S51-02: the memory was never fed, and the API's `reimport` and alert
    signals went to a workflow that did not exist. Called when the worker starts, for every active
    project whose policy keeps memory, and when a project becomes active. The payload names no `org`:
    the weekly A/B report is the organisation's, and one loop per project would post it once per project.
    """
    return await start_workflow_once(
        "MemoryIngestion",
        memory_loop_id(project_slug, org_id),
        {"project_slug": project_slug, **({"project_org_id": org_id} if org_id else {})},
        # A loop that died in failure restarts when the worker starts, like the tracker catch-up.
        relancer_si_echoue=True,  # lang: fr-ok (the keyword test_reconciliation pins)
    )


async def stop_loop(workflow_id: str) -> bool:
    """Send `stop` to a loop that has nothing to do (S105-19, #3843); `True` if a running loop received it.

    A loop that does not run (never started, already stopped, ended by itself) is the expected case:
    `False`. Any other failure is raised, for the caller to log. The caller opens the loop's organisation
    scope."""
    if get_settings().fakes:
        _FAKE_SIGNALS[workflow_id].append(("stop", {}))
        return True
    from temporalio.service import RPCError, RPCStatusCode

    try:
        await signal_workflow(workflow_id, "stop", {})
    except RPCError as error:
        if error.status is not RPCStatusCode.NOT_FOUND:
            raise
        return False
    return True


async def signal_workflow(
    workflow_id: str, name: str, payload: dict[str, Any], *, start: str | None = None
) -> None:
    """Signal a workflow; start it if `start` gives its type and it does not exist."""
    settings = get_settings()
    if settings.fakes:
        _FAKE_SIGNALS[workflow_id].append((name, payload))
        return
    from tranibor_core.temporal_connection import (
        current_organisation,
        organisation_of_workflow,
        organisation_scope,
    )

    client = await _connect()
    if start:
        # Signal-with-start: the caller's organisation scope seals both, and the memo names it (ADR 0225).
        await client.start_workflow(
            start,
            payload.get("start_payload", payload),
            id=workflow_id,
            task_queue="orchestrator",
            start_signal=name,
            start_signal_args=[payload],
            memo=_memo(),
        )
        return
    # A signal: under the caller's organisation, else the one the workflow's memo names (ADR 0225).
    org_id = current_organisation() or await organisation_of_workflow(client, workflow_id)
    with organisation_scope(org_id):
        await client.get_workflow_handle(workflow_id).signal(name, payload)


async def signal_findings(project: Any, org_slug: str, name: str, payload: dict[str, Any]) -> None:
    """Signal the triage of a project, starting it when none runs (`findings-<org>/<slug>`, or the former
    name while the project's own triage still runs under it)."""
    from tranibor_api.temporal import findings_id, former_findings_id, workflow_of_project
    from tranibor_core.temporal_connection import organisation_scope

    workflow_id = await workflow_of_project(
        findings_id(org_slug, project.slug), former_findings_id(project.slug), project
    )
    with organisation_scope(project.org_id):
        await signal_workflow(
            workflow_id,
            name,
            {**payload, "start_payload": {"project_slug": project.slug}},
            start="FindingsTriage",
        )


async def _retire(legacy: str, org_id: str) -> bool:
    """Stop the loop `legacy`, unless its memo names another organisation than `org_id`; `True` if a stop was
    sent.

    A loop started before the memo existed names none, and so does every loop of a deployment without a
    payload codec. Nobody else would ever stop it, and it is redundant: this pass starts a loop of its own for
    every active project, in each organisation that has one of that slug.

    `organisation_of_workflow` also answers `None` when the memo could not be read. Stopping is still safe:
    the caller starts the new loop first, and a start that fails stops nothing."""
    if get_settings().fakes:
        return False
    from tranibor_core.temporal_connection import organisation_of_workflow

    client = await _connect()
    if await organisation_of_workflow(client, legacy) not in (None, org_id):
        return False
    try:
        await client.get_workflow_handle(legacy).signal("stop", {})
    except Exception:  # not running (any more): nothing to retire
        return False
    return True


async def retire_legacy_memory_loop(project_slug: str, org_id: str) -> bool:
    """Stop the loop a project had under its old id (`mem-<slug>`, before the id carried the organisation).

    The slug may name another organisation's project: a loop whose memo says so is left alone (`_retire`)."""
    return await _retire(memory_loop_id(project_slug), org_id)


async def retire_legacy_reconciliation_loop(project_slug: str, org_id: str) -> bool:
    """Stop the loop a project had under its old id (`reconcile-<slug>`, before it carried the organisation).

    It resolves its project by slug alone, so it fails on a slug held by two organisations and would poll
    beside the new loop on any other. The slug may name another organisation's project: a loop whose memo
    says so is left alone (`_retire`)."""
    return await _retire(reconciliation_loop_id(project_slug), org_id)
