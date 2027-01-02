# SPDX-License-Identifier: Apache-2.0
"""Projections of work items, runs, human requests and releases; the key of an internal work
item; the storing of a stage's outputs."""

from __future__ import annotations

import hashlib
from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING, Any

import httpx
import structlog
from pydantic import ValidationError
from sqlalchemy import func, literal, select, text, union_all
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_adapters.errors import AdapterError
from tranibor_contracts import CHANGE_REQUEST, EventType, HumanRequestKind, Workflow, wire
from tranibor_contracts.open_lists import STORED
from tranibor_core.domain import PARENT, TRACKER_FIELD, NewItem
from tranibor_core.errors import ValidationError as DocumentInvalid
from tranibor_core.plugins import app_cards
from tranibor_core.restricted import RESTRICTED_TITLE, WITHHELD, mark
from tranibor_core.secrets import SecretNotFound
from tranibor_core.temporal_connection import organisation_scope

from ..audit import record
from ..db.models import (
    AuditLog,
    ChangeRequest,
    Connector,
    CostLedger,
    Event,
    Finding,
    HumanRequest,
    Project,
    Run,
    User,
    WorkflowDef,
    WorkItem,
)
from ..db.session import after_commit
from ..errors import unprocessable, upstream
from ..keyset import keyset_page
from ..rbac import Principal
from ..schemas import (
    CostEstimate,
    DecisionDraft,
    HumanRequestAssignee,
    HumanRequestDto,
    ResponsibleDto,
    RunDto,
    RunSummary,
    TimelineEntry,
    TimelinePage,
    ToolConnector,
    Totals,
    TrackerWrite,
    WorkflowFailure,
    WorkItemCreate,
    WorkItemDto,
)
from ..schemas.tickets import (
    ChangeSetMemberDto,
    LinkDto,
    PendingMigrationDto,
    PlatformWait,
    WorkItemBlocker,
    WorkItemPause,
)
from ..schemas.work_item_handoff import HandoffHeldBy
from ..secret_store import SecretStoreUnavailable, resolved_configuration
from ..temporal import (
    get_temporal,
    in_former_format,
    interpreter_id,
    may_use,
    new_interpreter_id,
    organisation_slug_of,
)
from .capabilities import asks_for_exact_host
from .change_requests import change_set_state, change_sets
from .code_session_holds import held_by_items
from .costs import estimate_costs
from .default_responsible import give_by_default
from .definitions import work_item_workflow, work_item_workflows, workflow_model
from .events import persist_event
from .handed_files import refuse_start_without_files
from .human_assignee import StepAssignee, actor_of_the_step, assignee_from_actor, assignee_of_row
from .initiator import of_principal
from .pending_requests import abandon_payloads, by_default, step_display
from .responsibility import Birth, birth_holder, record_birth
from .routing import WorkItemBirth, new_work_item, verify_birth
from .run_phases import phases_dto
from .standing_acceptances import given_at
from .usage_activity import record_started_work
from .work_failure import died, waiting
from .work_item_dependencies import (
    START,
    blockers_of,
    record_forced,
    remember_start,
    resolve_blockers,
    set_blockers,
)
from .work_item_repository import RepositoryView, repository_views

if TYPE_CHECKING:  # `deps` imports the services
    from ..deps import Page


def _decision_detail(decision: dict[str, Any]) -> str:
    """What a decision says of itself; a task, its proof: the attested sentence and the values."""
    parts = []
    if decision.get("attestation"):
        parts.append(f"attested: “{decision['attestation']}”")
    values = dict(decision.get("values") or {})
    if values:
        parts.append(", ".join(f"{name} = {value}" for name, value in sorted(values.items())))
    if decision.get("reason"):
        parts.append(str(decision["reason"]))
    return " — ".join(parts)


def totals_from(raw: dict[str, Any] | None) -> Totals:
    """The totals the DTO declares, from a JSON column several writers add to (#1348).

    A run's `tokens` also carry the suspension's bookkeeping (`resumed`, `resumed_for`), and an
    orchestrator newer than this API may write a figure `Totals` does not declare yet: neither may
    make the run unreadable. Known fields are still validated.
    """
    declared = {key: value for key, value in (raw or {}).items() if key in Totals.model_fields}
    return Totals.model_validate(declared)


def run_summary(run: Run) -> RunSummary:
    return RunSummary(
        id=run.id,
        status=run.status,
        stage_role=run.stage_role,
        attempt=run.attempt,
        backend=run.backend,
        model=run.model,
        cost_usd=run.cost_usd,
        started_at=run.started_at,
        imported=run.imported,
        queued_reason=run.queued_reason if run.status == "queued" else None,
    )


def run_dto(run: Run, project_slug: str, tool_connectors: list[ToolConnector] | None = None) -> RunDto:
    """A run as the API serves it; `tool_connectors` is filled by the routes that resolve them
    (`tool_connectors_of`), which a list of runs does not do for each one."""
    from tranibor_contracts import StageResult

    result = None
    if run.result:
        try:
            result = StageResult.model_validate(run.result, context={STORED: True})
        except ValidationError as error:
            # One run whose stored result no longer matches its schema must not make the whole page of
            # runs unreadable: it is served without its result, and the row says why in the log.
            structlog.get_logger().warning(
                "run_result_unreadable", run_id=run.id, work_item=run.work_item_id, error=str(error)
            )
    return RunDto(
        id=run.id,
        status=run.status,
        stage_role=run.stage_role,
        attempt=run.attempt,
        backend=run.backend,
        model=run.model,
        cost_usd=run.cost_usd,
        started_at=run.started_at,
        queued_reason=run.queued_reason if run.status == "queued" else None,
        work_item_id=run.work_item_id,
        project_slug=project_slug,
        transition_id=run.transition_id,
        actor=run.actor,
        executor_kind=run.executor_kind,
        executor_ref=run.executor_ref,
        queued_at=run.started_at,
        admitted_at=run.admitted_at,
        ready_at=run.ready_at,
        ended_at=run.ended_at,
        settled_at=run.settled_at,
        phases=phases_dto(run),
        tokens=totals_from(run.tokens),
        gateway_key_id=run.gateway_key_id,
        result=result,
        transcript_url=run.transcript_url,
        context_pack_url=run.context_pack_url,
        playbook_checksum=run.playbook_checksum,
        allowed_paths=list(run.allowed_paths or []),
        agent_slug=run.agent_slug,
        agent_version=run.agent_version,
        effort=run.effort,
        initiated_by=run.initiated_by,
        executed_at=run.executed_at,
        credential=run.credential,
        tool_connectors=list(tool_connectors or []),
        imported=run.imported,
    )


async def tool_connectors_of(session: AsyncSession, run: Run, project: Project) -> list[ToolConnector]:
    """The organisation connectors this run's agent may call through the broker, and the account each
    one calls as (ADR 0107): the broker's own selection, resolved here so that a project member who
    cannot read the organisation's connectors still sees them. Never a secret."""
    from tranibor_adapters import account_of

    from .broker import broker_tools

    seen: dict[str, ToolConnector] = {}
    for tool in (await broker_tools(session, run, project)).values():
        connector = tool.connector
        if connector.name in seen:
            continue
        config = dict(connector.config or {})
        # An MCP connector sends its token as a Bearer unless it says `basic` (S39-10e), or signs in with
        # a token the platform fetches (`oauth_client_credentials`, whose account is the client id).
        scheme = (config.get("auth_scheme") or "bearer") if connector.kind == "mcp" else None
        seen[connector.name] = ToolConnector(
            name=connector.name,
            type=connector.type,
            auth_scheme=str(scheme) if scheme else None,
            account=account_of(connector.kind, connector.type, config),
        )
    return sorted(seen.values(), key=lambda c: c.name)


#: The key of a task's payload that holds what its form starts from (ADR 0308 §7).
TASK_DEFAULTS = "defaults"


def task_defaults(row: HumanRequest, fields: dict[str, Any] | None) -> dict[str, Any]:
    """What an open task's form starts from (ADR 0308 §7): the work item's fields that bear the name of one of
    its form's properties. A task's values are written to the fields of the same name when it is done, so this
    is the value the form would write back: a proof an executor already wrote on the work item is in the form,
    and the person reads it and approves instead of typing it again. Empty for any other request, a decided
    one, a form without properties, or a field without a value."""
    if row.kind != HumanRequestKind.TASK.value or row.decided_at is not None or not fields:
        return {}
    form = (row.payload or {}).get("form")
    properties = form.get("properties") if isinstance(form, dict) else None
    if not isinstance(properties, dict):
        return {}
    return {name: fields[name] for name in properties if fields.get(name) is not None}


#: How much of an agent's reason a screen carries.
REASON_CHARS = 500


def _request_dto(
    row: HumanRequest,
    item: WorkItem,
    project: Project,
    workflow: Workflow,
    responsible: ResponsibleDto | None,
    payloads: dict[str, dict[str, Any]],
) -> HumanRequestDto:
    """One open request as the work item shows it. An agent's request for an exact host carries what a
    person decides on: the step that waits, and what approving opens, a sentence the SERVER builds (the
    agent writes only `reason`, cut and shown as data)."""
    payload = payloads.get(row.id)
    if row.kind == HumanRequestKind.CAPABILITY.value and asks_for_exact_host(row.payload or {}):
        host = str((row.payload or {})["name"])
        payload = {
            **(row.payload or {}),
            "reason": str((row.payload or {}).get("reason") or "")[:REASON_CHARS],
            "step": step_display(workflow, row.transition_id),
            "opens": (
                f"Adds `{host}` to the network allowlist of project {project.slug}: "
                "every run of the project, not only this step"
            ),
        }
    return human_request_dto(
        row,
        assignee_from_actor(
            actor_of_the_step(workflow, row.transition_id),
            project.slug,
            holder=responsible.email if responsible and responsible.state == "accepted" else None,
        ),
        fields=item.fields,
        payload=payload,
    )


def human_request_dto(
    row: HumanRequest,
    assignee: StepAssignee | None = None,
    *,
    fields: dict[str, Any] | None = None,
    payload: dict[str, Any] | None = None,
) -> HumanRequestDto:
    """The request as the API shows it; `assignee` is who the workflow addresses it to, replaced by an
    administrator's reassignment when the row carries one (ADR 0153). Given the work item's `fields`, an
    open task's payload carries what its form starts from (`defaults`, `task_defaults`), read now: a field
    written after the task was asked is in it too. The stored payload is not changed; `payload` stands in
    for it when the caller read more than the row holds (the hosts waiting, `abandon_payloads`)."""
    who = assignee_of_row(row) or assignee
    defaults = task_defaults(row, fields)
    payload = row.payload if payload is None else payload
    return HumanRequestDto(
        id=row.id,
        work_item_id=row.work_item_id,
        transition_id=row.transition_id,
        kind=row.kind,
        payload={**payload, TASK_DEFAULTS: defaults} if defaults else payload,
        requested_at=row.requested_at,
        due_at=row.due_at,
        decided_by=row.decided_by,
        decided_at=row.decided_at,
        decision=row.decision,
        assignee=HumanRequestAssignee(**who.as_dict()) if who else None,
        draft=DecisionDraft.model_validate(row.draft) if row.draft else None,
    )


async def work_item_dto(
    session: AsyncSession, item: WorkItem, project: Project, *, with_temporal: bool = False
) -> WorkItemDto:
    """The work item as the API serves it: `work_item_dtos` of a page of one, so that a work item reads
    the same alone and in a list (#2285)."""
    (dto,) = await work_item_dtos(session, [item], project)
    if with_temporal:
        dto = dto.model_copy(update={"workflow_status": await _temporal_status(item, project)})
    return dto


async def work_item_dtos(
    session: AsyncSession, items: Sequence[WorkItem], project: Project
) -> list[WorkItemDto]:
    """The DTOs of a page of the project's work items, in their order.

    Each fact a DTO reads beyond its row (its workflow, its current run, its waiting request, its ledger,
    its repository, its estimate, its responsible person) is read for the whole page in one query of its
    kind, never one per work item: the board read 84 statements for 21 work items before (#2285)."""
    if not items:
        return []
    ids = [item.id for item in items]
    # The workflow OF THE WORK ITEM: its pinned version, otherwise the project's default, and no
    # longer the `default-simple` template, which showed a workflow the project never had.
    definitions = await work_item_workflows(session, items)
    models: dict[str | None, Workflow] = {}
    for row in definitions.values():
        key = row.id if row is not None else None
        if key not in models:
            models[key] = workflow_model(row)
    # The latest queued or running run of each work item: its first here, newest first.
    current: dict[str, Run] = {}
    for run in (
        await session.execute(
            select(Run)
            .where(Run.work_item_id.in_(ids), Run.status.in_(["queued", "running"]))
            .order_by(Run.created_at.desc(), Run.id.desc())
        )
    ).scalars():
        current.setdefault(str(run.work_item_id), run)
    # The request shown is the one a decision answers by default: the abandon step last (FON-319).
    waiting: dict[str, list[HumanRequest]] = {}
    for request in (
        await session.execute(
            select(HumanRequest)
            .where(HumanRequest.work_item_id.in_(ids), HumanRequest.decided_at.is_(None))
            .order_by(HumanRequest.requested_at.desc(), HumanRequest.id.desc())
        )
    ).scalars():
        waiting.setdefault(str(request.work_item_id), []).append(request)
    # What the ticket has cost is the ledger's sum — models AND tools (S27-03): the counter kept on
    # the row adds model spend only. A ticket with no ledger line keeps its counter.
    booked: dict[str, tuple[Any, Any]] = {
        str(work_item_id): (usd, eur)
        for work_item_id, usd, eur in await session.execute(
            select(CostLedger.work_item_id, func.sum(CostLedger.cost_usd), func.sum(CostLedger.cost_eur))
            .where(CostLedger.work_item_id.in_(ids))
            .group_by(CostLedger.work_item_id)
        )
    }
    repositories = await repository_views(session, project, items)
    estimates = await estimate_costs(session, project.id, items)
    holders = await _responsible_people(session, items)
    agreed = await given_at(session, items)
    proposed = await change_sets(session, ids)
    waits = await blockers_of(session, items)
    pauses = await _pauses(session, items)
    holds = await held_by_items(session, ids)
    dtos = []
    for item in items:
        row = definitions[item.id]
        workflow = models[row.id if row is not None else None]
        said = await abandon_payloads(session, item, workflow, waiting.get(item.id, []))
        dtos.append(
            _work_item_dto(
                item,
                project,
                row,
                workflow,
                current=current.get(item.id),
                pending=by_default(workflow, waiting.get(item.id, [])),
                pending_payloads=said,
                open_rows=waiting.get(item.id, []),
                booked=booked.get(item.id, (None, None)),
                repository=repositories[item.id],
                estimate=estimates[item.id],
                responsible=_responsible(item, holders, agreed),
                change_set=proposed.get(item.id, []),
                blocked_by=waits.get(item.id, []),
                pause=pauses.get(item.id),
                held_by=holds.get(item.id),
            )
        )
    return dtos


async def _pauses(session: AsyncSession, items: Sequence[WorkItem]) -> dict[str, WorkItemPause]:
    """Why, by whom and when each paused work item of a page was paused (ADR 0308 §3): the latest
    `workitem.pause` of its audit log, in one query for the page, none when none is paused. A pause the
    log no longer holds (pruned, ADR 0221) gives nothing: the card says "Paused" as before."""
    paused = [item.id for item in items if item.paused]
    if not paused:
        return {}
    rows = await session.execute(
        select(AuditLog.target_id, AuditLog.payload, AuditLog.ts, User.email, User.display_name)
        .outerjoin(User, User.id == AuditLog.actor_id)
        .where(
            AuditLog.action == "workitem.pause",
            AuditLog.target_type == "work_item",
            AuditLog.target_id.in_(paused),
        )
        .order_by(AuditLog.ts.desc(), AuditLog.id.desc())
    )
    pauses: dict[str, WorkItemPause] = {}
    for target_id, payload, at, email, name in rows:
        if target_id in pauses:
            continue
        reason = (payload or {}).get("reason")
        pauses[str(target_id)] = WorkItemPause(
            reason=str(reason) if reason else None, by=email, by_name=name or None, at=at
        )
    return pauses


async def _responsible_people(session: AsyncSession, items: Sequence[WorkItem]) -> dict[str, tuple[str, str]]:
    """The e-mail and display name of each person a page's work items are held by (ADR 0247 §1), in one
    query for the whole page, none when nobody holds any of them. A person the session does not see (under
    the row-level security of `users`) is left out."""
    ids = {item.responsible_user_id for item in items if item.responsible_user_id}
    if not ids:
        return {}
    rows = await session.execute(select(User.id, User.email, User.display_name).where(User.id.in_(ids)))
    return {str(user_id): (email, name) for user_id, email, name in rows}


def _responsible(
    item: WorkItem, people: dict[str, tuple[str, str]], agreed: dict[str, Any] | None = None
) -> ResponsibleDto | None:
    """Who holds the work item, or `None`. A holder the caller does not see keeps their id, and nothing
    else: never an address or a name the caller could not read."""
    if not item.responsible_user_id:
        return None
    email, name = people.get(item.responsible_user_id, (None, None))
    return ResponsibleDto.model_validate(
        {
            "user_id": item.responsible_user_id,
            "email": email,
            "display_name": name,
            "state": item.responsible_state,
            "since": item.responsible_since,
            "source": item.responsible_source,
            "agreed_in_advance_at": (agreed or {}).get(item.responsible_agreement_id or ""),
            "accepted_by_token": True if item.responsible_by_token else None,
        }
    )


STOPPED_DISPLAY = app_cards.STOPPED_DISPLAY


def state_read(item: WorkItem, state: Any) -> tuple[str, str | None]:
    """How a work item's state reads (`app_cards.state_read`, which `tranibor app preview` shares)."""
    closed = item.closed_at is not None
    return app_cards.state_read(item.state, state, closed=closed, imported=item.imported)


async def workflow_states(session: AsyncSession, rows: Sequence[WorkItem]) -> dict[str, dict[str, Any]]:
    """Each work item's states, as the workflow it was born in declares them. The workflows of the whole
    page are read at once (`work_item_workflows`, #2285) and each distinct definition is parsed once: not
    one read per work item."""
    workflows = await work_item_workflows(session, rows)
    by_definition: dict[str | None, dict[str, Any]] = {}
    states: dict[str, dict[str, Any]] = {}
    for item in rows:
        row = workflows.get(item.id)
        key = row.id if row is not None else None
        if key not in by_definition:
            try:
                workflow = workflow_model(row)
            except (ValidationError, DocumentInvalid):
                # A stored definition that no longer parses names nothing: each state is said as it is,
                # and the read still answers (S63-94, after the adversarial review).
                by_definition[key] = {}
            else:
                by_definition[key] = dict(workflow.states)
        states[item.id] = by_definition[key]
    return states


async def states_read(session: AsyncSession, rows: Sequence[WorkItem]) -> dict[str, str]:
    """Each work item's state in words, read as the console reads it (`state_read`): one stopped outside a
    terminal state reads `Stopped`, not as the step it waited in."""
    states = await workflow_states(session, rows)
    return {item.id: state_read(item, states[item.id].get(item.state))[0] or item.state for item in rows}


def _platform_wait(item: WorkItem) -> PlatformWait | None:
    failure = item.failure
    if failure is None or not waiting(failure):
        return None
    return PlatformWait(
        service=str(failure.get("service")),
        activity=failure.get("activity"),
        since=failure.get("at"),
        until=failure.get("until"),
    )


def _pending_migration(item: WorkItem) -> PendingMigrationDto | None:
    """The change of workflow a paused work item applies at its resume (ADR 0308 §6); the definition's id
    stays in the database, the answer names the workflow and its version."""
    said = item.pending_migration
    if not said:
        return None
    return PendingMigrationDto.model_validate(
        {key: said.get(key) for key in PendingMigrationDto.model_fields}
    )


def _work_item_dto(  # noqa: PLR0913 - the facts of one work item, read for its whole page
    item: WorkItem,
    project: Project,
    workflow_row: WorkflowDef | None,
    workflow: Workflow,
    *,
    current: Run | None,
    pending: HumanRequest | None,
    pending_payloads: dict[str, dict[str, Any]],
    open_rows: Sequence[HumanRequest],
    booked: tuple[Any, Any],
    repository: RepositoryView,
    estimate: CostEstimate | None,
    responsible: ResponsibleDto | None,
    change_set: Sequence[ChangeRequest] = (),
    blocked_by: Sequence[WorkItemBlocker] = (),
    pause: WorkItemPause | None = None,
    held_by: HandoffHeldBy | None = None,
) -> WorkItemDto:
    state = workflow.states.get(item.state)
    display, outcome = state_read(item, state)
    totals = totals_from(item.totals)
    if booked[0] is not None:
        totals = totals.model_copy(update={"cost_usd": float(booked[0]), "cost_eur": float(booked[1] or 0.0)})
    return WorkItemDto(
        id=item.id,
        fields=dict(item.fields or {}),
        project_slug=project.slug,
        tracker_key=item.tracker_key,
        title=item.title,
        body_snapshot=item.body_snapshot,
        url=item.url,
        size=item.size,
        risk=item.risk,
        state=item.state,
        state_display=display,
        state_outcome=outcome,
        workflow_name=workflow_row.name if workflow_row else workflow.metadata.name,
        workflow_version=workflow_row.version if workflow_row else workflow.metadata.version,
        temporal_wf_id=item.temporal_wf_id,
        workflow_status=None,
        failure=WorkflowFailure(**(item.failure or {})) if died(item.failure) else None,
        platform_wait=_platform_wait(item),
        paused=item.paused,
        pause=pause if item.paused else None,
        pending_migration=_pending_migration(item),
        current_run=run_summary(current) if current else None,
        pending_request=_request_dto(pending, item, project, workflow, responsible, pending_payloads)
        if pending
        else None,
        # Every open request, oldest first, the agent's requests for a host among them (TRANIBOR-48).
        open_requests=[
            _request_dto(row, item, project, workflow, responsible, pending_payloads)
            for row in reversed(open_rows)
        ],
        # One link per pull request of the change set (ADR 0275 §5), the lead's first; as before without one.
        links=[
            LinkDto(rel=CHANGE_REQUEST, url=url)
            for url in dict.fromkeys(
                [*([item.pr_url] if item.pr_url else []), *(row.pr_url for row in change_set if row.pr_url)]
            )
        ],
        workspace=repository.workspace,
        workspace_fixed=repository.fixed,
        workspaces=repository.workspaces,
        # Left out of the answer until a pull request opens (ADR 0275 §5): an answer without one is as before.
        change_set=[
            ChangeSetMemberDto(
                workspace=row.repository, url=row.pr_url or "", ref=row.branch, state=row.state
            )
            for row in change_set
        ]
        or None,
        change_set_state=change_set_state([row.state for row in change_set]),
        held_by=held_by,
        totals=totals,
        budget_usd=item.budget_usd,
        estimate=estimate,
        initiated_by=item.initiated_by,
        reporter=item.reporter,
        responsible=responsible,
        restricted_knowledge=list(item.restricted_knowledge or []),
        created_at=item.created_at,
        closed_at=item.closed_at,
        imported=item.imported,
        comments_stay_here=comments_stay_here(item),
        blocked_by=list(blocked_by),
        blocked=any(not blocker.closed for blocker in blocked_by),
        start_when_unblocked=bool(item.start_when_unblocked),
    )


def comments_stay_here(item: WorkItem) -> bool:
    """The platform holds this work item whatever the project's tracker: a fan-out's child (ADR 0199) or an
    imported work item (ADR 0216) has no issue outside, so a comment on it stays on its timeline (S63-83)."""
    return item.imported or bool((item.documents or {}).get(PARENT))


async def _temporal_status(item: WorkItem, project: Project) -> str | None:
    """The status of the work item's workflow, if Temporal knows it.

    Never an error: a work item must be readable without Temporal.
    """
    if not item.temporal_wf_id:
        return None
    try:
        if in_former_format(item.temporal_wf_id) and not await may_use(item.temporal_wf_id, project):
            return None  # another organisation's workflow: its state is not this work item's
        state = await get_temporal().describe(item.temporal_wf_id)
    except Exception:
        return None
    return state.status if state else None


async def internal_work_item_key(session: AsyncSession, project: Project, *, numerotee: bool = True) -> str:
    """Assigns `<PREFIX>-<n>` when the platform keeps the work items itself (`tracker: internal`).

    Counting in the database rather than keeping a counter avoids a second place where the state
    lives. It serves the API (`POST /projects/{id}/work-items`, the MCP and A2A doors, triggers,
    actions) and the orchestrator (findings, through `internal_ticket_key`), each in its own session.

    Two creations in flight on one project used to read the same `max + 1`, and the uniqueness
    constraint `(project_id, tracker_key)` turned the second into an HTTP 500: 84 of 100 on a real
    PostgreSQL with 10 at a time (#2284). The number is now minted under `lock_key_minting`, held
    until the caller's transaction ends, so the next creation reads it once it is committed.

    `numerotee=False` returns the prefix alone: a schedule or a trigger builds its own key on it
    (S38-11), so nothing is minted and nothing is locked.
    """
    connector = (
        await session.execute(
            select(Connector).where(Connector.project_id == project.id, Connector.kind == "tracker")
        )
    ).scalar_one_or_none()
    configured = (connector.config or {}).get("key_prefix") if connector else None
    prefix = str(configured or project.slug).upper()
    if not numerotee:
        return prefix
    await lock_key_minting(session, project.id)
    existing = (
        (
            await session.execute(
                select(WorkItem.tracker_key).where(
                    WorkItem.project_id == project.id, WorkItem.tracker_key.like(f"{prefix}-%")
                )
            )
        )
        .scalars()
        .all()
    )
    numbers = [
        int(suffix) for tracker_key in existing if (suffix := tracker_key.rsplit("-", 1)[-1]).isdigit()
    ]
    return f"{prefix}-{max(numbers, default=0) + 1}"


def key_minting_lock_number(project_id: str) -> int:
    """The project's `pg_advisory_xact_lock` number: a stable signed 64-bit hash, its own namespace."""
    digest = hashlib.sha256(f"work-item-key:{project_id}".encode()).digest()
    return int.from_bytes(digest[:8], "big", signed=True)


async def lock_key_minting(session: AsyncSession, project_id: str) -> None:
    """Serialises the minting of the project's keys until this transaction ends (#2284).

    PostgreSQL: `pg_advisory_xact_lock`, taken BEFORE the keys are read and released only by the
    commit or the rollback, never before: the next creation waits, then reads (under READ COMMITTED,
    each statement takes a new snapshot) the number this one inserted. It is re-entrant within a
    transaction, so a caller minting several keys of one project in one transaction does not wait on
    itself. What a creation locks afterwards (its rows; the audit chain's head, when its audit row is
    flushed) comes after this lock for every creation path: the route, the MCP and A2A doors,
    triggers, actions and findings write their audit rows after they mint, so no two of them wait on
    each other. The local install's seeding (`local_demo`, once at start) publishes a workflow, which
    is audited, before it mints: were a creation on the same demo project to race it, PostgreSQL
    would detect the deadlock (`deadlock_timeout`) and roll one of the two back whole.

    SQLite (development, the unit tests): nothing. It writes one transaction at a time, and an
    in-process lock would not be re-entrant.
    """
    if session.get_bind().dialect.name != "postgresql":
        return
    number = key_minting_lock_number(project_id)
    await session.execute(text("SELECT pg_advisory_xact_lock(:n)"), {"n": number})


async def tracker_is_internal(session: AsyncSession, project: Project) -> bool:
    connector = (
        await session.execute(
            select(Connector).where(Connector.project_id == project.id, Connector.kind == "tracker")
        )
    ).scalar_one_or_none()
    return connector is None or connector.type in {"internal", "fake"}


async def project_tracker(session: AsyncSession, project: Project) -> tuple[Connector | None, Any]:
    """The project's tracker connector and, when the tracker is external, its adapter.

    Returns `(row, None)` for an internal tracker (no row, `internal`, `fake`): the platform mints
    the keys itself. Kept apart so a test can replace it with a `FakeTracker`.
    """
    row = (
        await session.execute(
            select(Connector).where(Connector.project_id == project.id, Connector.kind == "tracker")
        )
    ).scalar_one_or_none()
    if row is None or row.type in {"internal", "fake"}:
        return row, None
    from tranibor_adapters import build

    try:
        from tranibor_adapters.project_repository import with_project_repository

        from .tracker_runtime import pin_tracker

        used = with_project_repository("tracker", row.type, row.config, project.config)
        pinned = await pin_tracker(session, project.org_id, "tracker", row.type, used)
        # Through the platform's resolver: a token typed in the console is a sealed `store:` value.
        config = await resolved_configuration(
            session, project.org_id, "tracker", row.type, pinned, row.secret_refs, row.secret_ref
        )
        return row, build("tracker", row.type, config)
    except (AdapterError, SecretNotFound, SecretStoreUnavailable, ValueError, KeyError) as error:
        raise upstream(row.type, f"the tracker connector cannot be built: {error}") from error


ORIGIN_MARKER = wire.marker("origin")
#: The label of an issue the platform files: `source:tranibor` (ADR 0226, R9c; the former twin is not
#: written since 0.34.0).
FILED_LABEL = f"source:{wire.NAME}"


SOFTWARE_DOCUMENTS = ("spec_markdown", "plan_markdown", "review_markdown", "release_notes_markdown")


def declared_by_the_run(stage_input: Mapping[str, Any] | None) -> list[str]:
    """The outputs a run's stored stage input declares: its `outputs`, then its `optional_outputs` (ADR
    0331, amendment of 2026-12-21). An optional output the step wrote is stored like a declared one, so a
    later `when` and the next step read it; one it left out stores nothing."""
    transition = (stage_input or {}).get("transition") or {}
    names = [str(name) for name in transition.get("outputs") or []]
    return [*names, *(str(name) for name in transition.get("optional_outputs") or [] if name not in names)]


def outputs_to_store(outputs: Any, declared: list[str] | None = None) -> dict[str, Any]:
    """The outputs of a stage that are stored in `item.documents`: the four software documents
    present, and each output the transition declares. They are the ones that get a receipt (S25-04)."""
    values = (
        outputs.model_dump(mode="json", exclude_none=True)
        if hasattr(outputs, "model_dump")
        else dict(outputs)
    )
    stored = {field: values[field] for field in SOFTWARE_DOCUMENTS if values.get(field)}
    for name in declared or []:
        if name in values and values[name] not in (None, "", [], {}):
            stored[name] = values[name]
    return stored


def store_outputs(item: WorkItem, outputs: Any, declared: list[str] | None = None) -> dict[str, Any]:
    """Stores a stage's outputs in `item.documents`, so that the NEXT stage reads them.

    The four software documents were stored; the outputs named by the trade (`profiles`,
    `evaluation`) never were: `outputs_present` saw them in the result, then they disappeared. On
    the 2026-09-24 bench, the HR qualification looked for "the profiles proposed at the previous
    stage" in an empty workspace. An output declared by the transition (`outputs: [profiles]`) is
    stored under its name, except under `PARENT`: the platform alone says which work item opened this one.
    """
    stored = outputs_to_store(outputs, declared)
    if stored.pop(PARENT, None) is not None:
        structlog.get_logger().warning(
            "output under a reserved name not stored", work_item=item.tracker_key, name=PARENT
        )
    documents = {**(item.documents or {}), **stored}
    item.documents = documents
    return documents


async def create_work_item(  # noqa: PLR0913 - one creation path, the birth facts keyword-only
    session: AsyncSession,
    principal: Principal,
    project: Project,
    request: WorkItemCreate,
    *,
    canal: str = "api",
    key: str | None = None,
    initiated_by: str | None = None,
    item_id: str | None = None,
    restricted_knowledge: list[str] | None = None,
    in_platform: bool = False,
    birth: Birth | None = None,
    outside: bool = False,
) -> WorkItem:
    """Files a work item in Tranibor, whatever the project's tracker (ADR 0059).

    The only creation path of a person's request: the REST route and the MCP door (ADR 0030) both
    use it, so a work item created from Claude differs in nothing from one created in the console.
    With an internal tracker the platform mints the key (`<PREFIX>-<n>`). With an external one
    (GitHub, Jira, GitLab) it first creates the issue there, labelled `source:tranibor` and NOT
    `agent-ready` (the webhook must not race this transaction), and records the
    work item under the issue's key. The initial state is the chosen workflow's, and the interpreter starts at
    once unless `start=False`. `item_id` is a caller-derived id (ADR 0008), the A2A door's (ADR 0078).

    `initiated_by` names who started it when the principal does not (a schedule, a parent work
    item); otherwise it is the principal through `canal` (ADR 0077 §2).

    `restricted_knowledge` marks it at birth (ADR 0114): a fan-out child of a marked parent. An
    external tracker then receives a neutral title and no body; the work item keeps its own.

    `in_platform` (a fan-out's child, ADR 0199): the work item is born in the platform under the `key`
    the caller gives, whatever the project's tracker — nothing is filed there.

    `outside`: the text was copied from a work item that came from outside (S112-06), and is marked so.

    The responsible person is named at birth (ADR 0247 §7): `birth` is the holder a door already decided
    (a confirmed launch or event proposal, a trigger's pointer); otherwise `request.responsible` (`me` or a
    member's e-mail) is resolved here, before anything is filed, and an address that names nobody who may
    hold the item is 422 with nothing created. When nobody is named, the project's rule names someone
    (`give_by_default`, ADR 0403). In a personal space the owner's own person session holds
    what it creates.
    """
    if birth is None:
        birth = await birth_holder(session, principal, project, request.responsible)
    # What it waits for is checked before anything is filed: a refused reference leaves no issue behind.
    await resolve_blockers(session, project, request.blocked_by, reader=principal)
    row, adapter = await project_tracker(session, project)
    if in_platform:
        if not key:
            raise unprocessable("a work item held in the platform is born under the key its caller gives")
        adapter = None
    url: str | None = None
    said: dict[str, Any] | None = None
    if adapter is None:
        # A schedule gives its own key, one per window, so that a second firing finds the first (S38-11).
        key = key or await internal_work_item_key(session, project)
    else:
        # Validate first: a refused field or budget must not leave an issue behind.
        await verify_birth(
            session,
            project,
            WorkItemBirth(
                tracker_key="-",
                title=request.title,
                size=request.size,
                workflow=request.workflow,
                labels=tuple(request.labels),
                fields=dict(request.fields),
                budget_usd=request.budget_usd,
            ),
            start=request.start,
        )
        assert row is not None
        # A schedule gives its own key, one per window (S38-11); an external tracker mints its own.
        outward = (
            request.model_copy(update={"title": RESTRICTED_TITLE, "body": WITHHELD})
            if restricted_knowledge
            else request
        )
        by = _filed_by(principal, initiated_by)
        key, url, said = await _file_in_tracker(row.type, adapter, by, outward)
    item = await new_work_item(
        session,
        project,
        WorkItemBirth(
            tracker_key=key,
            title=request.title,
            body=request.body,
            url=url,
            size=request.size,
            risk=request.risk,
            created_by=principal.email,
            # The person who filed it here, even when the issue lands in an external tracker under
            # the platform's own account (#1179).
            reporter=principal.email,
            initiated_by=initiated_by or of_principal(principal, canal),
            workflow=request.workflow,
            labels=tuple(request.labels),
            fields=dict(request.fields),
            budget_usd=request.budget_usd,
            item_id=item_id,
            outside=outside,
            # Its first step may start before any webhook: it is born with what the tracker says about it.
            tracker=said,
        ),
    )
    # Said on the row: without it, the catch-up cannot tell a ticket held on purpose from one nobody saw.
    item.start_held = not request.start
    if request.start and adapter is None:
        # An external tracker was checked by `verify_birth`, before its issue was created.
        refuse_start_without_files(workflow_model(await work_item_workflow(session, item)))
    mark(item, restricted_knowledge or [])
    if birth is not None:
        await record_birth(session, principal, project, item, birth)
    else:
        await give_by_default(session, project, item)
    waits_for = (
        await set_blockers(session, project, item, request.blocked_by, principal=principal)
        if request.blocked_by
        else []
    )
    await persist_event(
        session,
        EventType.WORKITEM_CREATED,
        project_id=project.id,
        work_item_id=item.id,
        project_slug=project.slug,
        subject=key,
        key=key,
        title=request.title,
    )
    # A blocked work item does not start (ADR 0308 §2): it is filed held, and starts once its blockers are
    # done, unless the caller goes past them.
    still_open = [blocker for blocker in waits_for if blocker.closed_at is None]
    starts = request.start
    if request.start and still_open:
        if request.force:
            await record_forced(session, principal, project, item, START, still_open)
        else:
            await remember_start(session, principal, project, item, START, still_open)
            starts = False
    if starts:
        await start_work_item(project, item, session)
    await record(
        session,
        principal,
        "workitem.create",
        org_id=project.org_id,
        target_type="work_item",
        target_id=item.id,
        key=key,
        canal=canal,
        tracker=row.type if row is not None else "internal",
        **({"blocked_by": [blocker.tracker_key for blocker in waits_for]} if waits_for else {}),
    )
    await record_started_work(session, project.org_id, principal.user_id, item.initiated_by)
    return item


async def start_work_item(project: Project, item: WorkItem, session: AsyncSession | None = None) -> None:
    """Starts the work item's interpreter: what `create_work_item` does unless `start=False`.

    Given the session that writes the work item, the start waits for its COMMIT (ADR 0085, #2291): an
    interpreter started inside the transaction could read before its row was visible (the worker's
    "unknown work item", retried) or run on a row a failed commit rolled back. `temporal_wf_id` is
    written in the transaction (the id is deterministic); a start the commit's callback lost is made
    again by the relay (`services/work_item_relay.py`). Without a session the start is immediate: the
    caller has committed the row.

    The A2A door starts it itself, once the files a message carried are stored: the first step
    must find the inputs it declares (ADR 0078 §6).

    A trial's work item (`state = "trial"`) never gets one: `AgentTrial` runs on it (#1781)."""
    from .agent_lifecycle import TRIAL_STATE  # lazy: `agent_lifecycle` imports `deps`, which imports this

    if item.state == TRIAL_STATE:
        return
    if session is None:
        slug = await organisation_slug_of(project)
        workflow_id = interpreter_id(slug, project.slug, item.tracker_key)
    else:
        workflow_id = await new_interpreter_id(session, project, item.tracker_key)
    payload = interpreter_payload(project, item)
    org_id = project.org_id

    async def start() -> None:
        with organisation_scope(org_id):
            await get_temporal().start_interpreter(workflow_id, payload)

    item.temporal_wf_id = workflow_id
    if session is None:
        await start()
    else:
        after_commit(session, start)


def interpreter_payload(project: Project, item: WorkItem) -> dict[str, Any]:
    """What a work item's interpreter is started with."""
    return {
        "project_id": project.id,
        "project_slug": project.slug,
        "work_item_id": item.id,
        "tracker_key": item.tracker_key,
    }


def _filed_by(principal: Principal, initiated_by: str | None) -> str:
    """Who the issue says filed it: a schedule is named, not the platform's own account."""
    kind, _, name = (initiated_by or "").partition(":")
    return f"the schedule `{name}`" if kind == "schedule" and name else principal.email


async def _file_in_tracker(
    tracker_type: str, adapter: Any, by: str, request: WorkItemCreate
) -> tuple[str, str | None, dict[str, Any] | None]:
    """Creates the issue in the external tracker; returns its key and, best effort, its URL and what the
    tracker says about it (`fields.tracker`, S51-04): its labels, which a job of the first step reads."""
    body = f"{request.body or ''}\n\n{ORIGIN_MARKER}Filed from Tranibor by {by}".strip()
    labels = [*dict.fromkeys([*request.labels, FILED_LABEL])]
    try:
        key = str(await adapter.create_item(NewItem(title=request.title, body=body, labels=labels)))
    except (AdapterError, SecretNotFound, httpx.HTTPError) as error:
        raise upstream(
            tracker_type,
            f"the tracker {tracker_type} refused the issue: {error}. Nothing was created in Tranibor.",
        ) from error
    try:
        filed = await adapter.fetch_item(key)
        return key, filed.url, filed.fields.get(TRACKER_FIELD)
    except Exception as error:
        structlog.get_logger().warning("filed_issue_unread", key=key, error=str(error))
        return key, None, None


def _via(value: Any) -> TrackerWrite | None:
    """A recorded tracker write (`{"type", "account"}`), or nothing for an event from before S42-06g."""
    if not isinstance(value, dict) or not value.get("type"):
        return None
    account = value.get("account")
    return TrackerWrite(type=str(value["type"]), account=str(account) if account else None)


def _run_entry(run: Run) -> TimelineEntry:
    summary = (run.result or {}).get("summary", "")
    return TimelineEntry(
        ts=run.started_at or run.created_at,
        kind="run",
        title=f"{run.stage_role} — tentative {run.attempt}",
        detail=summary or run.status,
        actor=run.actor or run.backend,
        actor_kind="agent",
        ref_id=run.id,
        cost_usd=run.cost_usd,
        phases=phases_dto(run),
    )


def _request_entry(req: HumanRequest, via: Any) -> TimelineEntry:
    return TimelineEntry(
        ts=req.requested_at,
        kind="decision",
        title=f"human request: {req.kind}",
        detail=str(req.payload.get("question") or req.payload.get("summary") or ""),
        actor=req.decided_by,
        actor_kind="user",
        ref_id=req.id,
        via=_via(via),
    )


def _decision_entry(req: HumanRequest) -> TimelineEntry:
    assert req.decided_at is not None
    return TimelineEntry(
        ts=req.decided_at,
        kind="decision",
        title=f"decision: {(req.decision or {}).get('kind', 'answered')}",
        detail=_decision_detail(req.decision or {}),
        actor=req.decided_by,
        actor_kind="user",
        ref_id=req.id,
    )


#: Why a workflow did not publish an output, by the event's `reason` (S95-12): what a person may do about it
#: comes with it. The codes are those of `workflow_publications` and of a by-hand share.
NOT_PUBLISHED: dict[str, str] = {
    "nobody": "nobody to act for: no responsible person accepted this ticket, and nobody who started it is a "
    "member of the organisation who reads it now. Take charge of the ticket, or share the output by hand",
    "withdrawn": "its owner stopped sharing it, and the workflow does not go back on that. They may share it "
    "again by hand",
    "no_output": "this ticket had no such output when the step was accepted",
    "version_gone": "the version that was accepted is no longer on the ticket, and no other is published in "
    "its place",
    "chosen_by_hand": "its readers have a version its owner chose by hand, which no step of the workflow "
    "published: the workflow neither replaces it nor gives it to anybody else. The owner may publish the "
    "accepted version by hand",
    "restricted_confirmation_required": "its content is restricted, and a workflow never confirms that for "
    "a person: somebody who reads the ticket must share it by hand",
    "restricted_not_shared": "its content is restricted, and the organisation does not let a restricted "
    "artifact be shared",
    "sharing_off": "the organisation does not let artifacts be shared",
    "unknown_subject": "this audience does not exist any more, or the person the workflow acts for may not "
    "share with it",
    "type": "an output of this type is read on its ticket, and not shared",
    "handed": "it was handed to the ticket: it is an input, not an output",
    "too_large": "it is too large to be shared",
    "too_many_grants": "its owner already shares it with the maximum number of people and groups",
    "too_many": "its owner already holds the maximum number of copies from this ticket",
    "failed": "publishing failed. The ticket went on; share the output by hand",
}
#: Why a workflow acts for this person.
_BASIS: dict[str, str] = {
    "owner": "through whom it already publishes this output",
    "responsible": "who is responsible for the ticket",
    "initiator": "who started the ticket",
}


def _audiences(to: Any) -> str:
    """`[{"type": "project"}, {"type": "group", "group": "readers"}]`, as a person reads it."""
    named = {"project": "the project", "org": "the organisation"}
    said = [
        named.get(str(each.get("type")), f"the group {each.get('group')}")
        for each in to or []
        if isinstance(each, dict)
    ]
    return " and ".join([", ".join(said[:-1]), said[-1]] if len(said) > 1 else said) or "nobody"


def _publication_entry(event: Event) -> TimelineEntry:
    """An output a workflow published, or did not, and why (S95-12, ADR 0295 §14)."""
    said = event.payload
    name, to = said.get("name"), _audiences(said.get("to"))
    by = str(said.get("workflow") or "workflow")
    if event.type == EventType.WORKITEM_OUTPUT_PUBLISHED:
        owner = f"{said.get('acted_for_name') or 'a member'}, {_BASIS.get(str(said.get('basis')), '')}"
        return TimelineEntry(
            ts=event.ts,
            kind="publication",
            title=f"version {said.get('version')} of {name} was published to {to}",
            detail=f"for {owner.rstrip(', ')}: the artifact is theirs, and they may stop sharing it",
            actor=by,
            actor_kind="system",
        )
    reason = str(said.get("reason"))
    return TimelineEntry(
        ts=event.ts,
        kind="error" if reason == "failed" else "publication",
        title=f"{name} was not published to {to}",
        detail=NOT_PUBLISHED.get(reason, f"refused: {reason}"),
        actor=by,
        actor_kind="system",
    )


#: A code session's opening and end on a work item (ADR 0344 §9, S104-02); `services.code_sessions` writes it.
CODE_SESSION_EVENT = EventType.WORKITEM_CODE_SESSION.value


def _code_session_entry(event: Event) -> TimelineEntry:
    said = event.payload
    gesture = str(said.get("gesture") or "")
    who = str(said.get("by") or "")
    tool = str(said.get("tool") or "")
    if gesture == "opened":
        title, detail = f"held by a code session ({tool})", "the work item is paused while it lasts"
    elif gesture == "closed":
        cost = said.get("cost_usd")
        spent = f"{cost:.2f} $" if isinstance(cost, int | float) else "spend unknown"
        title = f"handed back from a code session: {said.get('then') or 'kept'}"
        detail = f"{said.get('commits', 0)} commits, {said.get('duration_s', 0) // 60} min, {spent}"
    else:
        title = f"code session {gesture}"
        detail = f"{said.get('reason') or ''}; the work item stays paused"
    return TimelineEntry(
        ts=event.ts,
        kind="comment",
        title=title,
        detail=detail,
        actor=who,
        actor_kind="user" if who else "system",
    )


def _event_entry(event: Event) -> TimelineEntry | None:
    if event.type == CODE_SESSION_EVENT:
        return _code_session_entry(event)
    if event.type in _PUBLICATIONS:
        return _publication_entry(event)
    if event.type == EventType.WORKITEM_COMMENTED:
        return _comment_entry(event)
    if event.type == EventType.WORKITEM_STATE_CHANGED:
        return TimelineEntry(
            ts=event.ts,
            kind="state_change",
            title=f"{event.payload.get('from', '?')} → {event.payload.get('to', '?')}",
            detail=str(event.payload.get("reason") or ""),
            actor=str(event.payload.get("by") or "orchestrateur"),
            actor_kind="system",
            via=_via(event.payload.get("via")),
        )
    if event.type == EventType.WORKITEM_START_WHEN_UNBLOCKED:
        return _wait_entry(event)
    if event.type == EventType.WORKITEM_MIGRATED:
        # A change of workflow, applied (ADR 0031, ADR 0308 §6): the state may not change, the workflow does.
        said = event.payload
        return TimelineEntry(
            ts=event.ts,
            kind="state_change",
            title=f"moved to the workflow {said.get('workflow') or '?'}",
            detail=f"{said.get('from_state') or '?'} → {said.get('to_state') or '?'}",
            actor="orchestrator",
            actor_kind="system",
        )
    if event.type == EventType.WORKITEM_MIGRATION_REFUSED:
        return TimelineEntry(
            ts=event.ts,
            kind="error",
            title="the change of workflow was refused: the work item stays on its workflow",
            detail=str(event.payload.get("reason") or ""),
            actor="orchestrator",
            actor_kind="system",
        )
    if event.type == EventType.WORKITEM_STATUS_COMMENT_MISSED:
        # The work item went on (S62-17): the board may lag until the next state rewrites it (S62-20).
        return TimelineEntry(
            ts=event.ts,
            kind="error",
            title="the tracker did not take the status comment; the next state rewrites it",
            detail=str(event.payload.get("error") or ""),
            actor="orchestrator",
            actor_kind="system",
        )
    return None


def _comment_entry(event: Event) -> TimelineEntry:
    """A person's comment (S63-83), with where it went."""
    said = event.payload
    kind, ref = str(said.get("tracker") or "internal"), str(said.get("ref") or "")
    return TimelineEntry(
        ts=event.ts,
        kind="comment",
        title=f"comment by {said.get('by') or '?'}",
        detail=str(said.get("markdown") or ""),
        actor=str(said.get("by") or "") or None,
        actor_kind="user",
        ref_id=ref or event.id,
        via=TrackerWrite(type=kind, account=None) if kind != "internal" else None,
    )


def _wait_entry(event: Event) -> TimelineEntry:
    """A start that waited for the work item's blockers (ADR 0308 §2): asked, then made or dropped."""
    said = event.payload
    step, by = str(said.get("step") or ""), str(said.get("by") or "")
    verb = "resume" if said.get("action") == "resume" else "start"
    blocker, outcome = said.get("blocker"), said.get("outcome")
    titles = {
        "asked": f"{verb} asked while it waits for {', '.join(said.get('blocked_by') or [])}",
        "started": f"started: {blocker} is done",
        "resumed": f"resumed: {blocker} is done",
        "dropped": f"the {verb} asked will not be made: "
        + (
            f"{blocker} can no longer be waited for from this project"
            if said.get("reason") == "out_of_reach"
            else f"{blocker} ended {outcome}"
        ),
    }
    details = {
        "asked": f"it will {verb} by itself, as {by}, once they are done",
        "started": f"by the platform, as {by}, who asked for it",
        "resumed": f"by the platform, as {by}, who asked for it",
        "dropped": (
            f"{by} may no longer control it"
            if said.get("reason") == "no_longer_allowed"
            else "its responsible person was told; start it by hand or change what it waits for"
        ),
    }
    if by == "platform":
        # A finding's work item held by the platform until the work item it was found in ends (ADR 0308 §8).
        titles["started"] = f"started: {blocker} ended" if outcome != "success" else titles["started"]
        details = {
            "asked": "a finding waits for the work item it was found in, and starts by itself once it ends",
            "started": "by the platform: the finding waited for the work item it was found in",
        }
    return TimelineEntry(
        ts=event.ts,
        kind="state_change",
        title=titles.get(step, step),
        detail=details.get(step, ""),
        actor=by or "the platform",
        actor_kind="user" if step == "asked" and by != "platform" else "system",
    )


def _finding_entry(finding: Finding) -> TimelineEntry:
    return TimelineEntry(
        ts=finding.created_at,
        kind="finding",
        title=f"finding {finding.severity} : {finding.title}",
        detail=finding.evidence[:300],
        actor_kind="agent",
        ref_id=finding.id,
    )


_PUBLICATIONS = (EventType.WORKITEM_OUTPUT_PUBLISHED, EventType.WORKITEM_OUTPUT_NOT_PUBLISHED)
#: The events a timeline shows (the others are the platform's own bookkeeping).
_TIMELINE_EVENTS = (
    EventType.WORKITEM_STATE_CHANGED,
    EventType.WORKITEM_STATUS_COMMENT_MISSED,
    EventType.WORKITEM_START_WHEN_UNBLOCKED,
    EventType.WORKITEM_MIGRATED,
    EventType.WORKITEM_MIGRATION_REFUSED,
    *_PUBLICATIONS,
    CODE_SESSION_EVENT,
    EventType.WORKITEM_COMMENTED,
)


async def timeline(session: AsyncSession, item: WorkItem) -> list[TimelineEntry]:
    """States, runs, decisions, findings: the complete story of a work item, in order.

    The whole of it, in memory: for a caller that wants the tail (the MCP door). A list route reads
    `timeline_page`, one page of it in SQL (ADR 0206).
    """
    entries: list[TimelineEntry] = []
    runs = (
        (await session.execute(select(Run).where(Run.work_item_id == item.id).order_by(Run.created_at)))
        .scalars()
        .all()
    )
    entries.extend(_run_entry(run) for run in runs)
    requests = (
        (
            await session.execute(
                select(HumanRequest)
                .where(HumanRequest.work_item_id == item.id)
                .order_by(HumanRequest.requested_at)
            )
        )
        .scalars()
        .all()
    )
    events = (
        (await session.execute(select(Event).where(Event.work_item_id == item.id).order_by(Event.ts)))
        .scalars()
        .all()
    )
    # The tracker write behind a request (ADR 0107 point 4): its question went out as a comment.
    via_of_request = {
        str(e.payload.get("request_id")): e.payload.get("via")
        for e in events
        if e.type == EventType.WORKITEM_HUMAN_REQUESTED and e.payload.get("via")
    }
    for req in requests:
        entries.append(_request_entry(req, via_of_request.get(req.id)))
        if req.decided_at:
            entries.append(_decision_entry(req))
    entries.extend(entry for event in events if (entry := _event_entry(event)) is not None)
    findings = (
        (await session.execute(select(Finding).where(Finding.origin_work_item_id == item.id))).scalars().all()
    )
    entries.extend(_finding_entry(finding) for finding in findings)
    return sorted(entries, key=lambda e: e.ts)


async def timeline_page(session: AsyncSession, item: WorkItem, page: Page) -> TimelinePage:
    """One page of the timeline, oldest first (ADR 0206).

    The five sources (runs, requests, decisions, events, findings) are lined up in ONE query, a `UNION ALL`
    of `(ts, key)` where `key` is `<source>:<row id>`, which breaks a tie between two entries of the same
    instant; the page is cut over it in SQL, and only the rows of the page are then read in full.
    """
    stamps = [
        select(
            func.coalesce(Run.started_at, Run.created_at).label("ts"),
            literal("run:").concat(Run.id).label("key"),
        ).where(Run.work_item_id == item.id),
        select(
            HumanRequest.requested_at.label("ts"), literal("request:").concat(HumanRequest.id).label("key")
        ).where(HumanRequest.work_item_id == item.id),
        select(
            HumanRequest.decided_at.label("ts"), literal("decision:").concat(HumanRequest.id).label("key")
        ).where(HumanRequest.work_item_id == item.id, HumanRequest.decided_at.is_not(None)),
        select(Event.ts.label("ts"), literal("event:").concat(Event.id).label("key")).where(
            Event.work_item_id == item.id, Event.type.in_(_TIMELINE_EVENTS)
        ),
        select(Finding.created_at.label("ts"), literal("finding:").concat(Finding.id).label("key")).where(
            Finding.origin_work_item_id == item.id
        ),
    ]
    lined_up = union_all(*stamps).subquery()
    heads, meta = await keyset_page(
        session,
        select(lined_up.c.ts, lined_up.c.key),
        sort=lined_up.c.ts,
        tiebreak=lined_up.c.key,
        page=page,
        descending=False,
        rows=True,
    )
    wanted: dict[str, list[str]] = {}
    for head in heads:
        source, _, row_id = head.key.partition(":")
        wanted.setdefault(source, []).append(row_id)

    runs = await _by_id(session, Run, wanted.get("run", []))
    requests = await _by_id(session, HumanRequest, [*wanted.get("request", []), *wanted.get("decision", [])])
    events = await _by_id(session, Event, wanted.get("event", []))
    findings = await _by_id(session, Finding, wanted.get("finding", []))
    via_of_request: dict[str, Any] = {}
    if wanted.get("request"):
        asked = (
            await session.execute(
                select(Event).where(
                    Event.work_item_id == item.id,
                    Event.type == EventType.WORKITEM_HUMAN_REQUESTED,
                    Event.payload["request_id"].as_string().in_(wanted["request"]),
                )
            )
        ).scalars()
        via_of_request = {
            str(e.payload.get("request_id")): e.payload.get("via") for e in asked if e.payload.get("via")
        }

    entries: list[TimelineEntry] = []
    for head in heads:
        source, _, row_id = head.key.partition(":")
        entry: TimelineEntry | None = None
        if source == "run":
            entry = _run_entry(runs[row_id])
        elif source == "request":
            entry = _request_entry(requests[row_id], via_of_request.get(row_id))
        elif source == "decision":
            entry = _decision_entry(requests[row_id])
        elif source == "event":
            entry = _event_entry(events[row_id])
        elif source == "finding":
            entry = _finding_entry(findings[row_id])
        if entry is not None:
            entries.append(entry)
    return TimelinePage(items=entries, meta=meta)


async def _by_id(session: AsyncSession, model: Any, ids: list[str]) -> dict[str, Any]:
    if not ids:
        return {}
    rows = (await session.execute(select(model).where(model.id.in_(ids)))).scalars().all()
    return {row.id: row for row in rows}
