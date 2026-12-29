# SPDX-License-Identifier: Apache-2.0
"""Temporal client on the API side: starting workflows and routing signals.

The API knows only four gestures of Temporal: start a `WorkflowInterpreter`, send it a signal,
query it, and signal one. In fakes mode, an in-memory client records the calls so that the
tests and the demo work without a server.
"""

from __future__ import annotations

import asyncio
import re
from collections.abc import Awaitable
from dataclasses import dataclass, field
from typing import Any, Protocol

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_contracts import Control, HumanDecision, InboundEvent
from tranibor_core.temporal_connection import (
    ORG_MEMO,
    current_organisation,
    organisation_of_workflow,
    organisation_scope,
)

from .config import get_settings
from .db.models import Organization, Project, WorkItem
from .db.org_aliases import aliases_of
from .db.session import ALL_ORGS, session_scope
from .logging import get_logger

logger = get_logger("choregos.temporal")


def _key_part(tracker_key: str) -> str:
    return tracker_key.replace("/", "_").replace("#", "-")


def interpreter_id(org_slug: str, project_slug: str, tracker_key: str) -> str:
    """Deterministic ID: one ticket cannot have two workflows (S1-10).

    The organisation is in it because a project slug is unique only within one (a personal space held in
    two organisations has the same slug in each). The separator is `/`, which no slug holds: with a
    hyphen, project `c` of organisation `a-b` and project `b-c` of `a` would meet. Code that starts,
    signals, queries or cancels the workflow of a work item that EXISTS calls `interpreter_of`, which
    keeps the name the item already has."""
    return f"wi-{org_slug}/{project_slug}/{_key_part(tracker_key)}"


def former_interpreter_id(project_slug: str, tracker_key: str) -> str:
    """The name before the organisation was in it (S112-03). Read, never given to a new workflow."""
    return f"wi-{project_slug}-{_key_part(tracker_key)}"


def findings_id(org_slug: str, project_slug: str) -> str:
    return f"findings-{org_slug}/{project_slug}"


def former_findings_id(project_slug: str) -> str:
    return f"findings-{project_slug}"


def action_id(action: str) -> str:
    """The Temporal identifier of a governed action: a single workflow per action (ADR 0035)."""
    return f"action-{action}"


def trial_workflow_id(work_item_id: str) -> str:
    """The `AgentTrial` of a trial work item (S32-03): one per trial."""
    return f"trial-{work_item_id}"


def trial_run_id(work_item_id: str) -> str:
    """The run of a trial: `prepare_stage` names it `<work item>-<transition>-<attempt>`."""
    return f"{work_item_id}-trial-1"


def knowledge_sync_id(source_id: str) -> str:
    """One sync loop per knowledge source (S33-04)."""
    return f"knowledge-sync-{source_id}"


def knowledge_distill_id(base_id: str, started_at: str) -> str:
    """One distillation run per request (S42-10c): a finished workflow's id cannot be reused."""
    return f"knowledge-distill-{base_id}-{re.sub(r'[^0-9]', '', started_at)}"


def knowledge_audit_id(base_id: str, started_at: str) -> str:
    """One audit run per request (S88-09): a finished workflow's id cannot be reused."""
    return f"knowledge-audit-{base_id}-{re.sub(r'[^0-9]', '', started_at)}"


def hosted_build_id(org_id: str, key: str, attempt: int) -> str:
    """One build per organisation, build key and attempt (S41-08): a second version with the same
    zip starts nothing, a failed build published again is the next attempt."""
    return f"hosted-build-{org_id}-{key.removeprefix('sha256:')}-{attempt}"


def session_pod_id(session_id: str) -> str:
    """One pod workflow per hosted session (S41-11): a second response starts nothing."""
    return f"agent-session-{session_id}"


def account_check_id(check_id: str) -> str:
    """One workflow per check a person asks of their AI account (ADR 0306)."""
    return f"account-check-{check_id}"


def render_check_id(check_id: str) -> str:
    """One workflow per revision opened before delivery (ADR 0309 §6): a second write of the same content
    starts nothing."""
    return f"render-check-{check_id}"


def lent_turn_id(conversation_id: str, number: int) -> str:
    """One workflow per turn a person's lent AI account answers (ADR 0307)."""
    return f"lent-turn-{conversation_id}-{number}"


def provisioning_id(org_slug: str, project_slug: str) -> str:
    return f"prov-{org_slug}/{project_slug}"


def former_provisioning_id(project_slug: str) -> str:
    return f"prov-{project_slug}"


def run_cancellation_id(run_id: str) -> str:
    """One cancellation per run (ADR 0142 §2): a second stop of the same run starts nothing."""
    return f"run-cancel-{run_id}"


#: How long a read waits for a workflow query before answering "unknown" (S26-01). A workflow whose
#: history is long to replay can hold a query for tens of seconds, then fail with "query task not
#: found, or already expired"; a status page must not wait for that.
QUERY_TIMEOUT_S = 3.0


class TemporalGateway(Protocol):
    async def start_interpreter(self, workflow_id: str, payload: dict[str, Any]) -> str: ...
    async def restart_interpreter(self, workflow_id: str, payload: dict[str, Any]) -> str:
        """A new pass of an ENDED work item (C1): the next run of the same id, even after a completed
        one. Only `services.recurrence` calls it, once it claimed the pass."""
        ...

    async def signal(self, workflow_id: str, name: str, payload: Any) -> None: ...
    async def query(self, workflow_id: str, name: str) -> Any:
        """The query's answer, or None when the workflow does not exist or does not answer in time."""
        ...

    async def start_provisioning(self, workflow_id: str, payload: dict[str, Any]) -> str: ...
    async def start_action(self, workflow_id: str, payload: dict[str, Any]) -> str: ...
    async def restart_action(self, workflow_id: str, payload: dict[str, Any]) -> str:
        """`action-<id>` again after a run that completed: an action a person settled (S65-26)."""
        ...

    async def start_trial(self, workflow_id: str, payload: dict[str, Any]) -> str: ...
    async def start_knowledge_sync(self, workflow_id: str, payload: dict[str, Any]) -> str: ...
    async def start_reconciliation(self, workflow_id: str, payload: dict[str, Any]) -> str: ...
    async def start_memory_ingestion(self, workflow_id: str, payload: dict[str, Any]) -> str: ...
    async def ensure_reconciliation(self, workflow_id: str, payload: dict[str, Any]) -> str:
        """A space's catch-up loop when a work item is born in it (S105-19): a running loop is joined and
        woken (`reconcile_now`), never doubled; one that ENDED (stopped, or idle) starts again."""
        ...

    async def ensure_memory_ingestion(self, workflow_id: str, payload: dict[str, Any]) -> str:
        """A space's memory loop when a work item is born in it (S105-19): a running loop is joined, never
        doubled; one that ENDED starts again."""
        ...

    async def start_hosted_build(self, workflow_id: str, payload: dict[str, Any]) -> str: ...
    async def start_session_pod(self, workflow_id: str, payload: dict[str, Any]) -> str: ...
    async def start_account_check(self, workflow_id: str, payload: dict[str, Any]) -> str: ...
    async def start_lent_turn(self, workflow_id: str, payload: dict[str, Any]) -> str: ...
    async def start_render_check(self, workflow_id: str, payload: dict[str, Any]) -> str: ...
    async def start_knowledge_distill(self, workflow_id: str, payload: dict[str, Any]) -> str: ...
    async def start_knowledge_audit(self, workflow_id: str, payload: dict[str, Any]) -> str:
        """A base's audit (S88-09, ADR 0346 §9): `KnowledgeAudit` in the orchestrator."""
        ...

    async def start_app_rollout(self, workflow_id: str, payload: dict[str, Any]) -> str:
        """The pass that moves an app's customers (S112-43): `AppRollout`. A running one is joined, one that
        ended (or was never started) is started: the rows say what is left to do."""
        ...

    async def signal_app_rollout(self, workflow_id: str, payload: dict[str, Any]) -> str:
        """`wake` the pass so that it reads its rows again, starting it first when it does not run."""
        ...

    async def start_run_cancellation(self, workflow_id: str, payload: dict[str, Any]) -> str:
        """Stop a run on its executor, archive its logs, close its key and book its spend once:
        `RunCancellation` in the orchestrator, the `cancel_run` activity (ADR 0142 §2)."""
        ...

    async def cancel(self, workflow_id: str) -> None: ...
    async def describe(self, workflow_id: str) -> WorkflowState | None: ...
    async def owner(self, workflow_id: str) -> WorkflowOwner | None:
        """Whose workflow this is, by its memo, and whether it runs; `None` when Temporal has none of that
        name. Unlike `describe`, a failure to ask is raised: the caller must not guess."""
        ...

    async def signal_or_start(
        self, workflow: str, workflow_id: str, name: str, payload: Any, start_payload: dict[str, Any]
    ) -> None:
        """Signal a workflow, starting it first when it does not run."""
        ...


@dataclass
class WorkflowOwner:
    """What a workflow says of itself: the organisation its memo names (`None`: it has no memo)."""

    org_id: str | None
    running: bool


@dataclass
class WorkflowState:
    """What Temporal knows of a workflow: its status, and why if it is dead."""

    status: str  # RUNNING, COMPLETED, FAILED, CANCELED, TERMINATED, TIMED_OUT, CONTINUED_AS_NEW
    failure: str | None = None

    @property
    def dead(self) -> bool:
        return self.status in {"FAILED", "TERMINATED", "TIMED_OUT"}


@dataclass
class FakeTemporal:
    """In-memory client: records starts and signals, without a Temporal server."""

    started: dict[str, dict[str, Any]] = field(default_factory=dict)
    signals: list[tuple[str, str, Any]] = field(default_factory=list)
    queries: dict[str, Any] = field(default_factory=dict)
    cancelled: list[str] = field(default_factory=list)
    described: dict[str, WorkflowState] = field(default_factory=dict)
    #: the organisation each started workflow's memo names, as the real start writes it
    memos: dict[str, str | None] = field(default_factory=dict)
    #: workflows that no longer run: a signal to one is NOT_FOUND, as the real server answers (#679)
    gone: set[str] = field(default_factory=set)
    #: every `start_session_pod` call, a repeated id included
    start_calls: list[str] = field(default_factory=list)
    #: every new pass of an ended work item (`restart_interpreter`, C1), in order
    restarted: list[str] = field(default_factory=list)
    #: every `restart_action` call, in order: an action settled after a doubt runs its workflow again
    action_restarts: list[str] = field(default_factory=list)
    #: every NEW run of a catch-up or memory loop, in order (S105-19): a start that joined a running loop, or
    #: that a COMPLETED one refused, adds nothing
    loop_runs: list[str] = field(default_factory=list)

    async def start_interpreter(self, workflow_id: str, payload: dict[str, Any]) -> str:
        self.started.setdefault(workflow_id, payload)  # deterministic ID => idempotent start
        self.memos.setdefault(workflow_id, organisation_of_payload(payload) or current_organisation())
        state = self.described.get(workflow_id)
        if state is None or state.status != "COMPLETED":  # ALLOW_DUPLICATE_FAILED_ONLY, as the real one
            self.gone.discard(workflow_id)
        return workflow_id

    async def restart_interpreter(self, workflow_id: str, payload: dict[str, Any]) -> str:
        """`ALLOW_DUPLICATE`, as the real one: the id's next run, whatever the last one did."""
        self.started[workflow_id] = payload
        self.memos[workflow_id] = organisation_of_payload(payload) or current_organisation()
        self.restarted.append(workflow_id)
        self.described.pop(workflow_id, None)
        self.gone.discard(workflow_id)
        return workflow_id

    async def describe(self, workflow_id: str) -> WorkflowState | None:
        return self.described.get(workflow_id)

    async def signal(self, workflow_id: str, name: str, payload: Any) -> None:
        if workflow_id in self.gone:
            from temporalio.service import RPCError, RPCStatusCode

            raise RPCError("workflow execution already completed", RPCStatusCode.NOT_FOUND, b"")
        self.signals.append((workflow_id, name, payload))

    async def query(self, workflow_id: str, name: str) -> Any:
        return await answer_or_none(workflow_id, name, self._query(workflow_id, name))

    async def _query(self, workflow_id: str, name: str) -> Any:
        """Like the real client: a workflow nobody started is NOT_FOUND, not an empty answer."""
        from temporalio.service import RPCError, RPCStatusCode

        known = workflow_id in self.started or any(
            key.rsplit(":", 1)[0] == workflow_id for key in self.queries
        )
        if not known:
            raise RPCError(f"workflow not found for ID: {workflow_id}", RPCStatusCode.NOT_FOUND, b"")
        return self.queries.get(f"{workflow_id}:{name}")

    async def owner(self, workflow_id: str) -> WorkflowOwner | None:
        if workflow_id not in self.started and workflow_id not in self.described:
            return None
        state = self.described.get(workflow_id)
        running = workflow_id not in self.gone and (state is None or state.status == "RUNNING")
        return WorkflowOwner(self.memos.get(workflow_id), running)

    async def signal_or_start(
        self, workflow: str, workflow_id: str, name: str, payload: Any, start_payload: dict[str, Any]
    ) -> None:
        if not self._running(workflow_id):
            self.started[workflow_id] = start_payload
            self.memos[workflow_id] = current_organisation()
            self.gone.discard(workflow_id)
        self.signals.append((workflow_id, name, payload))

    async def start_app_rollout(self, workflow_id: str, payload: dict[str, Any]) -> str:
        self.started.setdefault(workflow_id, payload)
        self.memos.setdefault(workflow_id, organisation_of_payload(payload) or current_organisation())
        self.gone.discard(workflow_id)
        return workflow_id

    async def signal_app_rollout(self, workflow_id: str, payload: dict[str, Any]) -> str:
        await self.start_app_rollout(workflow_id, payload)
        self.signals.append((workflow_id, "wake", {}))
        return workflow_id

    async def start_provisioning(self, workflow_id: str, payload: dict[str, Any]) -> str:
        self.started[workflow_id] = payload
        self.memos[workflow_id] = organisation_of_payload(payload) or current_organisation()
        return workflow_id

    async def start_action(self, workflow_id: str, payload: dict[str, Any]) -> str:
        self.started.setdefault(workflow_id, payload)  # `action-<id>`: a single start
        return workflow_id

    async def restart_action(self, workflow_id: str, payload: dict[str, Any]) -> str:
        """`ALLOW_DUPLICATE`, as the real one: the id's next run, after a settlement (S65-26)."""
        self.started[workflow_id] = payload
        self.action_restarts.append(workflow_id)
        return workflow_id

    async def start_trial(self, workflow_id: str, payload: dict[str, Any]) -> str:
        self.started.setdefault(workflow_id, payload)  # `trial-<work item>`: a single start
        return workflow_id

    async def start_knowledge_sync(self, workflow_id: str, payload: dict[str, Any]) -> str:
        self.started.setdefault(workflow_id, payload)  # one loop per source
        return workflow_id

    def end(self, workflow_id: str, status: str = "COMPLETED") -> None:
        """The workflow ended (a loop that was stopped, or that ended by itself): a signal to it is NOT_FOUND,
        and a start under it obeys the policy of the start (S105-19)."""
        self.described[workflow_id] = WorkflowState(status=status)
        self.gone.add(workflow_id)

    def _running(self, workflow_id: str) -> bool:
        return workflow_id in self.started and workflow_id not in self.gone

    def _start_loop_once(self, workflow_id: str, payload: dict[str, Any]) -> None:
        """`ALLOW_DUPLICATE_FAILED_ONLY`, as the real `_start`: a running loop is left as it is, and so is a
        COMPLETED one (stopped, or ended idle); only a loop that never ran or that died in failure starts."""
        state = self.described.get(workflow_id)
        if (state is not None and state.status == "COMPLETED") or self._running(workflow_id):
            return
        self.started[workflow_id] = payload
        self.described.pop(workflow_id, None)
        self.gone.discard(workflow_id)
        self.loop_runs.append(workflow_id)

    def _ensure_loop(self, workflow_id: str, payload: dict[str, Any]) -> None:
        """`ALLOW_DUPLICATE` with `USE_EXISTING`, as the real `_ensure`: a running loop is joined, any ended
        one starts again."""
        if self._running(workflow_id):
            return
        self.started[workflow_id] = payload
        self.described.pop(workflow_id, None)
        self.gone.discard(workflow_id)
        self.loop_runs.append(workflow_id)

    async def start_reconciliation(self, workflow_id: str, payload: dict[str, Any]) -> str:
        self._start_loop_once(workflow_id, payload)  # one catch-up loop per project
        return workflow_id

    async def start_memory_ingestion(self, workflow_id: str, payload: dict[str, Any]) -> str:
        self._start_loop_once(workflow_id, payload)  # one memory loop per project
        return workflow_id

    async def ensure_reconciliation(self, workflow_id: str, payload: dict[str, Any]) -> str:
        self._ensure_loop(workflow_id, payload)
        # Signal-with-start: the loop, joined or new, receives `reconcile_now`.
        self.signals.append((workflow_id, "reconcile_now", {}))
        return workflow_id

    async def ensure_memory_ingestion(self, workflow_id: str, payload: dict[str, Any]) -> str:
        self._ensure_loop(workflow_id, payload)
        return workflow_id

    async def start_knowledge_distill(self, workflow_id: str, payload: dict[str, Any]) -> str:
        """Records the start and, as no worker exists here, runs the same steps in this process."""
        from functools import partial

        from .knowledge.conversion import conversions
        from .knowledge.distill import distill

        if workflow_id not in self.started:
            self.started[workflow_id] = payload
            conversions.spawn(
                "distill",
                partial(
                    distill,
                    payload["org"],
                    payload["base_id"],
                    payload["requested_by"],
                    exclude=payload.get("exclude") or [],
                    max_usd=payload.get("max_usd"),
                ),
            )
        return workflow_id

    async def start_knowledge_audit(self, workflow_id: str, payload: dict[str, Any]) -> str:
        """Records the start and, as no worker exists here, runs the audit's steps in this process."""
        from functools import partial

        from .knowledge.audit import run_audit
        from .knowledge.conversion import conversions

        if workflow_id not in self.started:
            self.started[workflow_id] = payload
            conversions.spawn(
                "audit",
                partial(
                    run_audit,
                    payload["org"],
                    payload["base_id"],
                    payload["requested_by"],
                    max_usd=payload.get("max_usd"),
                ),
            )
        return workflow_id

    async def start_hosted_build(self, workflow_id: str, payload: dict[str, Any]) -> str:
        self.started.setdefault(workflow_id, payload)  # one build per key and attempt
        return workflow_id

    async def start_session_pod(self, workflow_id: str, payload: dict[str, Any]) -> str:
        self.start_calls.append(workflow_id)  # every call, for a test to count them
        self.started.setdefault(workflow_id, payload)  # one pod per session
        return workflow_id

    async def start_account_check(self, workflow_id: str, payload: dict[str, Any]) -> str:
        self.started.setdefault(workflow_id, payload)  # one workflow per check
        return workflow_id

    async def start_lent_turn(self, workflow_id: str, payload: dict[str, Any]) -> str:
        self.started.setdefault(workflow_id, payload)  # one workflow per turn
        return workflow_id

    async def start_render_check(self, workflow_id: str, payload: dict[str, Any]) -> str:
        self.started.setdefault(workflow_id, payload)  # one workflow per revision
        return workflow_id

    async def start_run_cancellation(self, workflow_id: str, payload: dict[str, Any]) -> str:
        self.started.setdefault(workflow_id, payload)  # `run-cancel-<run>`: a single start
        return workflow_id

    async def cancel(self, workflow_id: str) -> None:
        self.cancelled.append(workflow_id)


def organisation_of_payload(payload: dict[str, Any]) -> str | None:
    """The organisation a start payload names (`org_id`), for the payload codec (ADR 0220). A payload that
    names none is the platform's, unless the caller opened an `organisation_scope` around the start."""
    value = payload.get("org_id")
    return value if isinstance(value, str) and value else None


def _memo(org_id: str | None) -> dict[str, str] | None:
    """The workflow's memo: its organisation, so that a process that signals it later finds the key."""
    return {ORG_MEMO: org_id} if org_id else None


class RealTemporal:
    """Real Temporal client, connected lazily."""

    def __init__(self, address: str, namespace: str, task_queue: str) -> None:
        self.address = address
        self.namespace = namespace
        self.task_queue = task_queue
        self._client: Any = None
        self._lock = asyncio.Lock()

    async def client(self) -> Any:
        if self._client is None:
            async with self._lock:
                if self._client is None:
                    # TLS and the payload codec, as the workers have them (ADR 0183).
                    from tranibor_core.temporal_connection import connect_temporal

                    self._client = await connect_temporal(self.address, self.namespace)
        return self._client

    async def _start(self, workflow: str, workflow_id: str, payload: dict[str, Any]) -> str:
        from temporalio.exceptions import WorkflowAlreadyStartedError
        from temporalio.service import RPCError

        client = await self.client()
        org_id = organisation_of_payload(payload) or current_organisation()
        try:
            with organisation_scope(org_id):
                handle = await client.start_workflow(
                    workflow,
                    payload,
                    id=workflow_id,
                    task_queue=self.task_queue,
                    id_reuse_policy=2,  # ALLOW_DUPLICATE_FAILED_ONLY: no duplicate on one ticket
                    memo=_memo(org_id),
                )
            return str(handle.id)
        except WorkflowAlreadyStartedError:
            # Already running under this id: the expected case (one loop per source, one interpreter
            # per ticket). The SDK raises this, not an RPCError: before S39-29 a second "sync now"
            # on a knowledge source answered 500 on the dev tenant.
            logger.info("workflow already started", workflow_id=workflow_id)
            return workflow_id
        except RPCError as exc:  # already started: the intended behaviour
            if "already" in str(exc).lower():
                logger.info("workflow already started", workflow_id=workflow_id)
                return workflow_id
            raise

    async def start_interpreter(self, workflow_id: str, payload: dict[str, Any]) -> str:
        return await self._start("WorkflowInterpreter", workflow_id, payload)

    async def restart_interpreter(self, workflow_id: str, payload: dict[str, Any]) -> str:
        """The id's next run even after a COMPLETED one (C1). A run still finishing — the work item is
        ended, so it is past its close-out — is terminated rather than left to swallow the new pass."""
        from temporalio.common import WorkflowIDConflictPolicy, WorkflowIDReusePolicy

        client = await self.client()
        org_id = organisation_of_payload(payload) or current_organisation()
        with organisation_scope(org_id):
            handle = await client.start_workflow(
                "WorkflowInterpreter",
                payload,
                id=workflow_id,
                task_queue=self.task_queue,
                id_reuse_policy=WorkflowIDReusePolicy.ALLOW_DUPLICATE,
                id_conflict_policy=WorkflowIDConflictPolicy.TERMINATE_EXISTING,
                memo=_memo(org_id),
            )
        return str(handle.id)

    async def start_action(self, workflow_id: str, payload: dict[str, Any]) -> str:
        return await self._start("ActionWorkflow", workflow_id, payload)

    async def restart_action(self, workflow_id: str, payload: dict[str, Any]) -> str:
        """`action-<id>` again after a run that COMPLETED (S65-26): an action in doubt closes its run
        normally, and a person who settles it makes it `approved` again for a new run of the same id.
        `start_action`'s policy (a new run only after a FAILED one, so that a replica's late start of a
        finished action starts nothing) refuses that start and reads the refusal as "already started".
        Here the id is reused, and a run still going is joined, never doubled. A late duplicate of this
        start after the new run ended starts a run that does nothing: `load_action` runs nothing for an
        action that is not approved (ADR 0085)."""
        from temporalio.common import WorkflowIDConflictPolicy, WorkflowIDReusePolicy

        client = await self.client()
        org_id = organisation_of_payload(payload) or current_organisation()
        with organisation_scope(org_id):
            handle = await client.start_workflow(
                "ActionWorkflow",
                payload,
                id=workflow_id,
                task_queue=self.task_queue,
                id_reuse_policy=WorkflowIDReusePolicy.ALLOW_DUPLICATE,
                id_conflict_policy=WorkflowIDConflictPolicy.USE_EXISTING,
                memo=_memo(org_id),
            )
        return str(handle.id)

    async def start_trial(self, workflow_id: str, payload: dict[str, Any]) -> str:
        """A draft agent version, tried once (S32-03): `AgentTrial` in the orchestrator."""
        return await self._start("AgentTrial", workflow_id, payload)

    async def start_provisioning(self, workflow_id: str, payload: dict[str, Any]) -> str:
        """A project's provisioning, again after a run that ended. `prov-<slug>` is one id per project:
        under `_start`'s policy (a new run only after a FAILED one) a second "provision" on a project
        whose first run succeeded was refused by Temporal, read as "already started", and the request
        still wrote `provisioning` / `running` — the project stayed there for good (production,
        `a2a-smoke`, 2026-11-12). A run still going is joined, not restarted."""
        from temporalio.common import WorkflowIDConflictPolicy, WorkflowIDReusePolicy

        client = await self.client()
        org_id = organisation_of_payload(payload) or current_organisation()
        with organisation_scope(org_id):
            handle = await client.start_workflow(
                "ProjectProvisioning",
                payload,
                id=workflow_id,
                task_queue=self.task_queue,
                id_reuse_policy=WorkflowIDReusePolicy.ALLOW_DUPLICATE,
                id_conflict_policy=WorkflowIDConflictPolicy.USE_EXISTING,
                memo=_memo(org_id),
            )
        return str(handle.id)

    async def start_knowledge_sync(self, workflow_id: str, payload: dict[str, Any]) -> str:
        return await self._start("KnowledgeSync", workflow_id, payload)

    async def start_reconciliation(self, workflow_id: str, payload: dict[str, Any]) -> str:
        """A project's tracker catch-up loop: `TrackerReconciliation` in the orchestrator."""
        return await self._start("TrackerReconciliation", workflow_id, payload)

    async def start_knowledge_distill(self, workflow_id: str, payload: dict[str, Any]) -> str:
        return await self._start("KnowledgeDistill", workflow_id, payload)

    async def start_knowledge_audit(self, workflow_id: str, payload: dict[str, Any]) -> str:
        return await self._start("KnowledgeAudit", workflow_id, payload)

    async def start_memory_ingestion(self, workflow_id: str, payload: dict[str, Any]) -> str:
        """A project's memory loop (S51-02): `MemoryIngestion` in the orchestrator."""
        return await self._start("MemoryIngestion", workflow_id, payload)

    async def ensure_reconciliation(self, workflow_id: str, payload: dict[str, Any]) -> str:
        """A space's catch-up loop on demand (S105-19), as a signal-with-start of `reconcile_now`.

        `_start`'s policy (a new run only after a FAILED one) refuses a loop that COMPLETED, and a space's
        loop completes: on `stop`, and by itself once idle. Here the id is reused (`ALLOW_DUPLICATE`), and a
        loop still running is joined (`USE_EXISTING`) and woken, never doubled. The signal also resets the
        loop's count of idle passes, so a loop about to end on an idle pass reads the new work item first."""
        return await self._ensure("TrackerReconciliation", workflow_id, payload, signal="reconcile_now")

    async def ensure_memory_ingestion(self, workflow_id: str, payload: dict[str, Any]) -> str:
        """A space's memory loop on demand (S105-19): the id reused after a run that ended, a running one
        joined."""
        return await self._ensure("MemoryIngestion", workflow_id, payload)

    async def _ensure(
        self, workflow: str, workflow_id: str, payload: dict[str, Any], *, signal: str | None = None
    ) -> str:
        from temporalio.common import WorkflowIDConflictPolicy, WorkflowIDReusePolicy

        client = await self.client()
        org_id = organisation_of_payload(payload) or current_organisation()
        with organisation_scope(org_id):
            handle = await client.start_workflow(
                workflow,
                payload,
                id=workflow_id,
                task_queue=self.task_queue,
                id_reuse_policy=WorkflowIDReusePolicy.ALLOW_DUPLICATE,
                id_conflict_policy=WorkflowIDConflictPolicy.USE_EXISTING,
                memo=_memo(org_id),
                **({"start_signal": signal, "start_signal_args": [{}]} if signal else {}),
            )
        return str(handle.id)

    async def start_app_rollout(self, workflow_id: str, payload: dict[str, Any]) -> str:
        """`AppRollout` in the orchestrator (S112-43): a running pass is joined, never doubled."""
        return await self._ensure("AppRollout", workflow_id, payload)

    async def signal_app_rollout(self, workflow_id: str, payload: dict[str, Any]) -> str:
        return await self._ensure("AppRollout", workflow_id, payload, signal="wake")

    async def start_hosted_build(self, workflow_id: str, payload: dict[str, Any]) -> str:
        """A zip version's image (S41-08): `HostedImageBuild` in the orchestrator."""
        return await self._start("HostedImageBuild", workflow_id, payload)

    async def start_session_pod(self, workflow_id: str, payload: dict[str, Any]) -> str:
        """A hosted session's pod (S41-11): `AgentSessionPod` in the orchestrator."""
        return await self._start("AgentSessionPod", workflow_id, payload)

    async def start_account_check(self, workflow_id: str, payload: dict[str, Any]) -> str:
        """Whether a person's AI account answers (ADR 0306): `AccountCheck` in the orchestrator."""
        return await self._start("AccountCheck", workflow_id, payload)

    async def start_lent_turn(self, workflow_id: str, payload: dict[str, Any]) -> str:
        """A discussion's turn on its person's AI account (ADR 0307): `LentTurn` in the orchestrator."""
        return await self._start("LentTurn", workflow_id, payload)

    async def start_render_check(self, workflow_id: str, payload: dict[str, Any]) -> str:
        """A revision opened before delivery (ADR 0309 §6): `RenderCheck` in the orchestrator."""
        return await self._start("RenderCheck", workflow_id, payload)

    async def start_run_cancellation(self, workflow_id: str, payload: dict[str, Any]) -> str:
        """A run a person stopped (ADR 0142 §2): `RunCancellation` in the orchestrator."""
        return await self._start("RunCancellation", workflow_id, payload)

    async def signal(self, workflow_id: str, name: str, payload: Any) -> None:
        client = await self.client()
        handle = client.get_workflow_handle(workflow_id)
        with organisation_scope(await organisation_of_workflow(client, workflow_id)):
            await handle.signal(name, payload)

    async def query(self, workflow_id: str, name: str) -> Any:
        return await answer_or_none(workflow_id, name, self._query(workflow_id, name))

    async def _query(self, workflow_id: str, name: str) -> Any:
        client = await self.client()
        with organisation_scope(await organisation_of_workflow(client, workflow_id)):
            return await client.get_workflow_handle(workflow_id).query(name)

    async def cancel(self, workflow_id: str) -> None:
        client = await self.client()
        await client.get_workflow_handle(workflow_id).cancel()

    async def owner(self, workflow_id: str) -> WorkflowOwner | None:
        """Read from the memo itself: `organisation_of_workflow` answers `None` alike for no memo, no
        workflow, no payload codec and a failed read, which is too little to decide whose it is."""
        from temporalio.service import RPCError, RPCStatusCode

        client = await self.client()
        try:
            description = await asyncio.wait_for(client.get_workflow_handle(workflow_id).describe(), 5.0)
        except RPCError as exc:
            if exc.status != RPCStatusCode.NOT_FOUND:
                raise
            return None
        org_id = (await description.memo()).get(ORG_MEMO)
        status = description.status.name if description.status is not None else "RUNNING"
        return WorkflowOwner(
            org_id if isinstance(org_id, str) and org_id else None,
            status in {"RUNNING", "CONTINUED_AS_NEW"},
        )

    async def signal_or_start(
        self, workflow: str, workflow_id: str, name: str, payload: Any, start_payload: dict[str, Any]
    ) -> None:
        client = await self.client()
        org_id = current_organisation()
        with organisation_scope(org_id):
            await client.start_workflow(
                workflow,
                start_payload,
                id=workflow_id,
                task_queue=self.task_queue,
                start_signal=name,
                start_signal_args=[payload],
                memo=_memo(org_id),
            )

    async def describe(self, workflow_id: str) -> WorkflowState | None:
        """The state of the workflow as Temporal sees it, or nothing if Temporal no longer knows it.

        Reading a ticket must not fail because Temporal is slow or absent: two seconds, then we
        answer "unknown", and the mark persisted on the ticket (`failure`) takes over.
        """
        from temporalio.service import RPCError

        try:
            client = await asyncio.wait_for(self.client(), timeout=2.0)
            description = await asyncio.wait_for(client.get_workflow_handle(workflow_id).describe(), 2.0)
        except (RPCError, TimeoutError, OSError):
            return None
        status = description.status.name if description.status is not None else "RUNNING"
        failure = None
        if status in {"FAILED", "TIMED_OUT", "TERMINATED"}:
            try:
                await client.get_workflow_handle(workflow_id).result()
            except Exception as exc:  # the message is what we want, not the exception
                failure = _readable_cause(exc)
        return WorkflowState(status=status, failure=failure)


async def answer_or_none(workflow_id: str, name: str, call: Awaitable[Any]) -> Any:
    """A workflow query's answer, or None when there is nothing to ask or no answer in time (S26-01).

    None covers: a workflow never started, one whose
    query fails, and one that does not answer within `QUERY_TIMEOUT_S`. The caller then answers from
    the database. Any other failure (Temporal unreachable, a bad request) still raises.
    """
    from temporalio.client import WorkflowQueryFailedError
    from temporalio.service import RPCError, RPCStatusCode

    try:
        return await asyncio.wait_for(call, QUERY_TIMEOUT_S)
    except TimeoutError:
        logger.warning("workflow query timed out", workflow_id=workflow_id, query=name)
        return None
    except WorkflowQueryFailedError as exc:
        logger.warning("workflow query failed", workflow_id=workflow_id, query=name, error=str(exc))
        return None
    except RPCError as exc:
        if exc.status not in {RPCStatusCode.NOT_FOUND, RPCStatusCode.DEADLINE_EXCEEDED}:
            raise
        logger.info("workflow query unanswered", workflow_id=workflow_id, query=name, error=str(exc))
        return None


def _readable_cause(exc: BaseException) -> str:
    """The message of the deepest cause.

    "the project has no repository", not "Activity task failed".
    """
    cause: BaseException = exc
    while cause.__cause__ is not None:
        cause = cause.__cause__
    message = getattr(cause, "message", None) or str(cause)
    return str(message)[:500]


_gateway: TemporalGateway | None = None


def get_temporal() -> TemporalGateway:
    global _gateway
    if _gateway is None:
        settings = get_settings()
        if settings.fakes:
            _gateway = FakeTemporal()
        else:
            _gateway = RealTemporal(
                settings.temporal_address, settings.temporal_namespace, settings.temporal_task_queue
            )
    return _gateway


def set_temporal(gateway: TemporalGateway | None) -> None:
    """Injection point for the tests."""
    global _gateway
    _gateway = gateway


def reconciliation_id(project_slug: str, org_id: str | None = "") -> str:
    """The id of a project's tracker catch-up loop, the one the orchestrator's worker starts."""
    from tranibor_core.reconciliation_scope import reconciliation_loop_id

    return reconciliation_loop_id(project_slug, org_id or "")


async def start_tracker_reconciliation(project_slug: str, org_id: str = "") -> None:
    """Start the tracker catch-up loop of a project that just became active.

    The orchestrator's worker starts one loop per ACTIVE project when it starts: a project activated
    later was never polled until the next restart, so `candidates_jql` took nothing on (2026-11-02).
    Idempotent (deterministic id), and best effort: the activation stands if Temporal does not
    answer, and the next worker start catches the loop up.
    """
    interval = get_settings().reconcile_interval_seconds
    if interval <= 0:
        return
    try:
        await get_temporal().start_reconciliation(
            reconciliation_id(project_slug, org_id),
            {
                "project_slug": project_slug,
                **({"project_org_id": org_id} if org_id else {}),
                "interval_seconds": interval,
            },
        )
    except Exception as exc:  # the activation is saved; the worker start catches up
        logger.warning("tracker catch-up not started", project=project_slug, reason=str(exc))


async def stop_tracker_reconciliation(project_slug: str, org_id: str = "") -> None:
    """Stop an archived project's tracker catch-up loop. A loop that does not run is fine."""
    from temporalio.service import RPCError, RPCStatusCode

    try:
        await get_temporal().signal(reconciliation_id(project_slug, org_id), "stop", {})
    except RPCError as exc:
        if exc.status != RPCStatusCode.NOT_FOUND:
            logger.warning("tracker catch-up not stopped", project=project_slug, reason=str(exc))
    except Exception as exc:  # the archive is saved; a pass skips an archived project
        logger.warning("tracker catch-up not stopped", project=project_slug, reason=str(exc))


async def ensure_tracker_reconciliation(project_slug: str, org_id: str = "") -> None:
    """Start, or join and wake, the catch-up loop of a space in which a work item was just born (S105-19).

    A space gets no loop at the worker's start while it has nothing to catch up (#3843), and its loop ends by
    itself once idle: the birth of a work item is what brings it back, so that a work item whose own start
    was lost is still started. Best effort, like `start_tracker_reconciliation`: the birth stands if
    Temporal does not answer, and the next worker start catches the space up (it has an open work item)."""
    interval = get_settings().reconcile_interval_seconds
    if interval <= 0:
        return
    try:
        await get_temporal().ensure_reconciliation(
            reconciliation_id(project_slug, org_id),
            {**_loop_payload(project_slug, org_id), "interval_seconds": interval},
        )
    except Exception as exc:  # the birth is saved; the worker start catches up
        logger.warning("tracker catch-up not started", project=project_slug, reason=str(exc))


async def ensure_memory_ingestion(project_slug: str, org_id: str = "") -> None:
    """Start, or join, the memory loop of a space in which a work item was just born (S105-19): a space with
    no work item has none. Best effort; the caller checks the space's policy keeps memory."""
    try:
        await get_temporal().ensure_memory_ingestion(
            memory_loop_id(project_slug, org_id), _loop_payload(project_slug, org_id)
        )
    except Exception as exc:  # the birth is saved; the worker start catches up
        logger.warning("memory loop not started", project=project_slug, reason=str(exc))


def _loop_payload(project_slug: str, org_id: str | None) -> dict[str, Any]:
    """A memory loop's input: the project's organisation goes with its slug, which may name two projects."""
    return {"project_slug": project_slug, **({"project_org_id": org_id} if org_id else {})}


def memory_loop_id(project_slug: str, org_id: str | None = "") -> str:
    """The id of a project's memory loop (`MemoryIngestion`), the one the orchestrator's worker starts."""
    from tranibor_core.memory_scope import memory_loop_id as build

    return build(project_slug, org_id or "")


async def start_memory_ingestion(project_slug: str, org_id: str = "") -> None:
    """Start the memory loop of a project that just became active (S51-02).

    Nothing started `MemoryIngestion` before: the memory was never fed, and every signal to `mem-<slug>`
    went to a workflow that did not exist. Idempotent (deterministic id) and best effort, like the
    tracker catch-up: the activation stands if Temporal does not answer, the worker start catches up.
    The caller skips a project whose policy disables memory.
    """
    try:
        await get_temporal().start_memory_ingestion(
            memory_loop_id(project_slug, org_id), _loop_payload(project_slug, org_id)
        )
    except Exception as exc:  # the activation is saved; the worker start catches up
        logger.warning("memory loop not started", project=project_slug, reason=str(exc))


async def stop_memory_ingestion(project_slug: str, org_id: str = "") -> None:
    """Stop an archived project's memory loop. A loop that does not run is fine."""
    from temporalio.service import RPCError, RPCStatusCode

    try:
        await get_temporal().signal(memory_loop_id(project_slug, org_id), "stop", {})
    except RPCError as exc:
        if exc.status != RPCStatusCode.NOT_FOUND:
            logger.warning("memory loop not stopped", project=project_slug, reason=str(exc))
    except Exception as exc:  # the archive is saved; the loop only ingests
        logger.warning("memory loop not stopped", project=project_slug, reason=str(exc))


class MemoryLoopNotRunningError(Exception):
    """A project's memory loop does not run and could not be started: it was stopped (its project was
    archived) or Temporal refused the start. Nothing received the signal; the caller says so."""

    def __init__(self, workflow_id: str, cause: str) -> None:
        super().__init__(f"{workflow_id}: {cause}")
        self.workflow_id = workflow_id
        self.cause = cause


async def signal_memory_loop(
    project_slug: str, name: str, payload: Any, *, org_id: str | None = None
) -> None:
    """Signal a project's memory loop, starting it first when it does not run (S51-02).

    A signal to a missing workflow is NOT_FOUND, which answered 500 on `reimport` and on the Alertmanager
    webhook. The loop is started (idempotent) and signalled once more; if it still cannot be reached,
    `MemoryLoopNotRunningError`. The caller checks the project's policy first.
    """
    from temporalio.service import RPCError, RPCStatusCode

    workflow_id = memory_loop_id(project_slug, org_id)
    try:
        await get_temporal().signal(workflow_id, name, payload)
        return
    except RPCError as exc:
        if exc.status != RPCStatusCode.NOT_FOUND:
            raise
    with organisation_scope(org_id):  # the loop's payloads under its organisation's key (ADR 0225)
        await get_temporal().start_memory_ingestion(workflow_id, _loop_payload(project_slug, org_id))
    try:
        await get_temporal().signal(workflow_id, name, payload)
    except RPCError as exc:
        if exc.status != RPCStatusCode.NOT_FOUND:
            raise
        raise MemoryLoopNotRunningError(workflow_id, str(exc)) from exc


class InterpreterNotRunningError(Exception):
    """A work item's interpreter does not run any more: Temporal answered NOT_FOUND to a signal (#679).

    It ended (completed, stopped, failed, terminated) or never started. Nothing received the signal;
    the caller says so instead of answering 500.
    """

    def __init__(self, workflow_id: str, cause: str) -> None:
        super().__init__(f"{workflow_id}: {cause}")
        self.workflow_id = workflow_id
        self.cause = cause


# -- Whose workflow a name in the former format is (S112-03) ------------------------------------------
#
# On an instance where two organisations already had a project of one slug, the second's work item stores
# the first's workflow name: its start was swallowed and the name written all the same. So a name without
# the organisation is used only after the workflow said whose it is.


async def _slug_is_shared(project: Project) -> bool:
    """Another organisation has a project of this slug. Asked at the platform's scope: the caller's session
    cannot see that organisation."""
    async with session_scope(orgs=ALL_ORGS) as session:
        other = select(Project.id).where(Project.slug == project.slug, Project.org_id != project.org_id)
        return (await session.execute(other.limit(1))).first() is not None


async def organisation_slug_of(project: Project) -> str:
    async with session_scope(orgs=ALL_ORGS) as session:
        query = select(Organization.slug).where(Organization.id == project.org_id)
        return str((await session.execute(query)).scalar_one())


async def _is_ours(owner: WorkflowOwner, project: Project) -> bool:
    """The memo names the organisation; an old workflow has none, and is ours only when nobody else could
    have started it."""
    if owner.org_id:
        return owner.org_id == project.org_id
    return not await _slug_is_shared(project)


async def may_use(workflow_id: str, project: Project) -> bool:
    """Whether a name in the former format may be read, signalled or cancelled for this project: its
    workflow is ours, or there is none and no other organisation could mean the name."""
    owner = await get_temporal().owner(workflow_id)
    if owner is None:
        return not await _slug_is_shared(project)
    return await _is_ours(owner, project)


def in_former_format(workflow_id: str) -> bool:
    return workflow_id.startswith("wi-") and "/" not in workflow_id


async def interpreter_of(item: WorkItem, project: Project, org_slug: str = "") -> str:
    """The workflow of a work item: every start, signal, query and cancel of one goes through here.

    The stored name, unless it is in the former format and another organisation's: then it is cleared from
    the item, which is left for a person to start (the catch-up and the relay do not start a held item
    with no workflow). Without a stored name, the new one, or the former one when a workflow of ours
    still runs under it. The caller's transaction keeps what is cleared."""
    stored = item.temporal_wf_id
    if stored and not in_former_format(stored):
        return stored
    new = interpreter_id(org_slug or await organisation_slug_of(project), project.slug, str(item.tracker_key))
    if not stored:
        former = former_interpreter_id(project.slug, item.tracker_key)
        owner = await get_temporal().owner(former)
        return former if owner and owner.running and await _is_ours(owner, project) else new
    owner = await get_temporal().owner(stored)
    if owner is None:
        return new if await _slug_is_shared(project) else stored
    if await _is_ours(owner, project):
        return stored
    logger.warning("workitem.never_started", work_item=item.id, project=project.id, workflow_id=stored)
    item.temporal_wf_id = None
    item.start_held = True
    return new


async def new_interpreter_id(session: AsyncSession, project: Project, tracker_key: str) -> str:
    """The name of a work item just filed, read through the session that files it. No former name to look
    for: nothing was ever started for it, and filing must not wait for Temporal."""
    organisation = await session.get(Organization, project.org_id)
    slug = organisation.slug if organisation else await organisation_slug_of(project)
    return interpreter_id(slug, project.slug, tracker_key)


async def workflow_of_project(new: str, former: str, project: Project) -> str:
    """The one workflow of a project (`findings-`, `prov-`), whose name nothing stores: the new one; else,
    while one runs and is ours, the name under a former slug of the organisation, or the former format."""
    gateway = get_temporal()
    current = await gateway.owner(new)
    if current and current.running:
        return new
    for name in [*await names_under_former_slugs(new, project), former]:
        owner = await gateway.owner(name)
        if owner and owner.running and await _is_ours(owner, project):
            return name
    return new


async def names_under_former_slugs(name: str, project: Project) -> list[str]:
    """`name` (`<kind>-<org>/<project>`) as it was under each former slug of the organisation (ADR 0090)."""
    kind = name.split("-", 1)[0]
    async with session_scope(orgs=ALL_ORGS) as session:
        aliases = await aliases_of(session, project.org_id)
    return [f"{kind}-{alias}/{project.slug}" for alias in aliases]


async def _signal_interpreter(item: WorkItem, project: Project, name: str, payload: Any) -> None:
    from temporalio.service import RPCError, RPCStatusCode

    workflow_id = await interpreter_of(item, project)
    try:
        await get_temporal().signal(workflow_id, name, payload)
    except RPCError as exc:
        if exc.status != RPCStatusCode.NOT_FOUND:
            raise
        raise InterpreterNotRunningError(workflow_id, str(exc)) from exc


async def deliver_decision(item: WorkItem, project: Project, decision: HumanDecision) -> None:
    await _signal_interpreter(item, project, "human_decision", decision.model_dump(mode="json"))


async def deliver_inbound(item: WorkItem, project: Project, event: InboundEvent) -> None:
    await _signal_interpreter(item, project, "inbound", event.model_dump(mode="json"))


async def deliver_control(item: WorkItem, project: Project, control: Control) -> None:
    await _signal_interpreter(item, project, "control", control.model_dump(mode="json"))
