# SPDX-License-Identifier: Apache-2.0
"""Work items: list, detail, timeline, human decisions, control actions."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Annotated, Any, Literal, cast

from fastapi import APIRouter, Header, Query, Request, Response, status
from sqlalchemy import or_, select
from starlette.datastructures import UploadFile
from tranibor_contracts import Artifact, Control, EventType, Role
from tranibor_core import WorkflowEngine, utcnow
from tranibor_core.dsl.groups import group_for
from tranibor_core.temporal_connection import organisation_scope

from ..audit import record
from ..db.models import ArtifactRecord, HumanRequest, Project, Run, WorkflowDef, WorkItem
from ..decision_session import POST_DECISION, holds_a_person_session, refusal, require_person_session
from ..deps import Config, Db, Me, Pagination, SpaceCapableProjectCtx, resolve_project
from ..errors import ApiError, conflict, forbidden, not_found, unprocessable
from ..keyset import keyset_page
from ..knowledge.marked import listed_only, readable_ids
from ..logging import get_logger
from ..object_store import object_store
from ..origin_guard import console_of
from ..rbac import Permission
from ..schemas import (
    AssigneeChange,
    DecisionRequest,
    HandOffPage,
    HumanRequestDto,
    TimelinePage,
    WorkItemAction,
    WorkItemCreate,
    WorkItemDto,
    WorkItemJourney,
    WorkItemPage,
    WorkItemUpdate,
)
from ..schemas.person_artifacts import MyArtifactShare, PageAddress, WorkItemArtifactPage
from ..schemas.tickets import AppReceivedMessage, WorkItemComment, WorkItemCommentCreate
from ..services import (
    active_workflow_named,
    artifact_exports,
    artifact_pages,
    human_decisions,
    human_request_dto,
    persist_event,
    personal_notices,
    record_reroute,
    work_item_dto,
    work_item_dtos,
    work_item_messages,
    work_item_workflow,
    workflow_model,
)
from ..services import (
    create_work_item as file_work_item,
)
from ..services import (
    journey as journey_of,
)
from ..services import (
    timeline_page as timeline_of,
)
from ..services.artifacts import content_headers, content_or_conflict, revision, to_contract
from ..services.decision_drafts import may_answer
from ..services.handed_files import (
    ENVELOPE,
    HandedFile,
    attachments_of,
    file_limit,
    hand_files,
    refuse_start_below_min,
)
from ..services.human_assignee import (
    StepAssignee,
    assignee_of_the_request,
    users_known_in,
)
from ..services.human_decisions import interpreter_not_running
from ..services.offered_by_default import ONLY_BY_DEFAULT
from ..services.pending_requests import (
    supersede_parking_requests,
)
from ..services.receipts import work_item_handoffs
from ..services.routing import refuse_reserved_fields, validate_fields
from ..services.sensitive_reads import output_exported
from ..services.shared_outputs import shares_of
from ..services.tickets import record_withhold_in_public
from ..services.usage_activity import record_activity
from ..services.work_item_access import load as _load
from ..services.work_item_access import readable_item as _readable
from ..services.work_item_comments import post_comment
from ..services.work_item_controls import (
    ControlAction,
    apply_control,
    grant_top_up,
    stop_before_start,
    stop_orphaned,
)
from ..services.work_item_dependencies import (
    RESUME,
    START,
    blocked_detail,
    open_blockers,
    record_forced,
    remember_start,
    set_blockers,
)
from ..services.work_item_repository import apply_repository_change
from ..temporal import (
    InterpreterNotRunningError,
    deliver_control,
    get_temporal,
    interpreter_of,
)

router = APIRouter(tags=["work-items"])
logger = get_logger("choregos.work_items")


@router.get(
    "/work-items/{id}/events/stream",
    operation_id="streamWorkItemEvents",
    responses={200: {"content": {"text/event-stream": {}}}},
)
async def stream_work_item_events(id: str, session: Db, principal: Me) -> Any:
    """What happens to the work item from now on, as unnamed SSE messages (`type`, `subject`, `run_id`):
    its page refetches on each one instead of waiting for a reload (S59-08)."""
    from ..events import live_signals

    item, _ = await _load(session, id, principal)
    return live_signals(f"work-item:{item.id}")


@router.get("/projects/{id}/work-items", response_model=WorkItemPage, operation_id="listWorkItems")
async def list_work_items(
    ctx: SpaceCapableProjectCtx,
    session: Db,
    page: Pagination,
    state: Annotated[str | None, Query()] = None,
    size: Annotated[str | None, Query()] = None,
    q: Annotated[str | None, Query()] = None,
    responsible: Annotated[str | None, Query(min_length=1, max_length=64)] = None,
) -> WorkItemPage:
    # A trial's work item (S32-03) belongs to no workflow: the board and the inbox do not list it,
    # unless it is asked for by its state.
    query = select(WorkItem).where(WorkItem.project_id == ctx.id)
    if state != "trial":
        query = query.where(WorkItem.state != "trial")
    if state:
        query = query.where(WorkItem.state == state)
    if size:
        query = query.where(WorkItem.size == size)
    if q:
        query = query.where(
            or_(
                WorkItem.title.icontains(q, autoescape=True),
                WorkItem.tracker_key.icontains(q, autoescape=True),
            )
        )
    keep: Callable[[list[WorkItem]], Awaitable[list[WorkItem]]] | None = None
    if responsible == "none":
        # Free to take: nobody holds it, or the project's rule offered it and nobody accepted (ADR 0403).
        query = query.where(or_(WorkItem.responsible_user_id.is_(None), ONLY_BY_DEFAULT))
    elif responsible is not None:
        # `me`: what the caller holds or is offered; else a user's id. Who holds a work item is personal data
        # a caller who may not read it is not told (ADR 0114 point B): such an item is not listed under a
        # holder, as the list shows it without one.
        query = query.where(
            WorkItem.responsible_user_id == (ctx.principal.user_id if responsible == "me" else responsible)
        )

        async def only_readable(items: list[WorkItem]) -> list[WorkItem]:
            seen = await readable_ids(session, ctx.principal, items, ctx.project.org_id)
            return [item for item in items if item.id in seen]

        keep = only_readable

    window, meta = await keyset_page(
        session, query, sort=WorkItem.created_at, tiebreak=WorkItem.id, page=page, keep=keep
    )
    # The page's facts are read once for all its work items, never once per work item (#2285).
    dtos = await work_item_dtos(session, window, ctx.project)
    seen = await readable_ids(session, ctx.principal, window, ctx.project.org_id)
    return WorkItemPage(
        items=[dto if item.id in seen else listed_only(dto) for item, dto in zip(window, dtos, strict=True)],
        meta=meta,
    )


@router.post(
    "/projects/{id}/work-items",
    response_model=WorkItemDto,
    status_code=status.HTTP_201_CREATED,
    operation_id="createWorkItem",
)
async def create_work_item(ctx: SpaceCapableProjectCtx, body: WorkItemCreate, session: Db) -> WorkItemDto:
    """Files a work item, whatever the project's tracker (ADR 0059).

    Internal tracker: the platform mints the key. External tracker: the issue is created there
    first (labelled `source:tranibor`, never `agent-ready`), and the work
    item is recorded under its key; a tracker that refuses gives a 502 and nothing is created.
    """
    ctx.require(Permission.ITEM_CONTROL)
    item = await file_work_item(session, ctx.principal, ctx.project, body)
    return await work_item_dto(session, item, ctx.project)


@router.get("/work-items/{id}", response_model=WorkItemDto, operation_id="getWorkItem")
async def get_work_item(id: str, session: Db, principal: Me) -> WorkItemDto:
    item, project = await _load(session, id, principal)
    _, org_slug = await resolve_project(session, project.id)
    if not principal.can(Permission.PROJECT_READ, org_slug, project.slug):
        raise forbidden()
    return await _read_alone(session, item, project)


async def _read_alone(session: Db, item: WorkItem, project: Project) -> WorkItemDto:
    """One work item read alone: with what arrived on it since it was opened (S112-64), which no list
    carries."""
    dto = await work_item_dto(session, item, project, with_temporal=True)
    rows = await work_item_messages.of_item(session, item)
    if not rows:
        return dto
    received = [
        AppReceivedMessage(at=row.at, text=row.text, via=row.via, sender=row.sender or None) for row in rows
    ]
    return dto.model_copy(update={"received_messages": received})


@router.patch("/work-items/{id}", response_model=WorkItemDto, operation_id="updateWorkItem")
async def update_work_item(id: str, body: WorkItemUpdate, session: Db, principal: Me) -> WorkItemDto:
    """The fields of a ticket change (ADR 0031, S20-05): validated by ITS workflow, the one it is
    pinned to, and the interpreter learns of it — a moved arrival date re-arms the action waiting on it.
    `blocked_by` replaces the work items it waits for (ADR 0308 §1). `size` changes the size the platform
    judges it by: the next step reads it, so a stage parked on `diff_size_max` is replayed under the new
    bound (ADR 0337)."""
    item, project = await _load(session, id, principal)
    _, org_slug = await resolve_project(session, project.id)
    if not principal.can(Permission.ITEM_CONTROL, org_slug, project.slug):
        raise forbidden("changing the fields of a work item needs at least the developer role")
    if body.blocked_by is not None:
        waits_for = await set_blockers(session, project, item, body.blocked_by, principal=principal)
        await record(
            session,
            principal,
            "workitem.blocked_by",
            org_id=project.org_id,
            target_type="work_item",
            target_id=item.id,
            blocked_by=[blocker.tracker_key for blocker in waits_for],
        )
        if item.start_when_unblocked and not await open_blockers(session, item):
            # Nothing it waits for is open any more: no blocker will close to make the start asked, and the
            # board offers to start it by hand (ADR 0308 §2-3).
            item.start_when_unblocked = None
    if body.size is not None and body.size != item.size:
        await record(
            session,
            principal,
            "workitem.size",
            org_id=project.org_id,
            target_type="work_item",
            target_id=item.id,
            before=item.size,
            after=body.size,
        )
        item.size = body.size
    if body.withhold_in_public is not None and body.withhold_in_public != item.withhold_in_public:
        if not body.withhold_in_public and not holds_a_person_session(principal):
            # A mark that keeps a reason unpublished is taken off by a person's own session, never by a
            # token, an agent or a run (ADR 0402).
            raise refusal("Taking a work item's `withhold_in_public` mark off")
        before = bool(item.withhold_in_public)
        item.withhold_in_public = body.withhold_in_public
        await record_withhold_in_public(session, principal, project, item, before=before)
    if body.fields is not None:
        await _change_fields(session, principal, project, item, body.fields)
    return await _read_alone(session, item, project)


async def _change_fields(
    session: Db, principal: Me, project: Project, item: WorkItem, fields: dict[str, Any]
) -> None:
    """The fields that change, validated by the work item's workflow, then told to its interpreter."""
    # What the tracker says about the ticket stays the tracker's (S51-04): kept, never written here.
    refuse_reserved_fields(fields)
    # The repositories it works on (ADR 0124, ADR 0275): ones the project holds, and a fixed scope widens
    # or drops only what it has not changed.
    await apply_repository_change(session, project, item, fields)
    workflow = workflow_model(await work_item_workflow(session, item))
    field_values = {k: v for k, v in {**(item.fields or {}), **fields}.items() if v is not None}
    validate_fields(workflow.metadata.inputs, field_values, workflow.metadata.name)
    item.fields = field_values
    await record(
        session,
        principal,
        "workitem.fields",
        org_id=project.org_id,
        target_type="work_item",
        target_id=item.id,
        fields=sorted(fields),
    )
    if item.temporal_wf_id:
        try:
            await get_temporal().signal(
                await interpreter_of(item, project), "fields_changed", {"fields": field_values}
            )
        except Exception as error:  # a finished ticket has no interpreter any more: the fields stay
            logger.warning("fields not sent to the interpreter", work_item=item.id, error=str(error))


@router.get("/work-items/{id}/timeline", response_model=TimelinePage, operation_id="getWorkItemTimeline")
async def timeline(id: str, session: Db, principal: Me, page: Pagination) -> TimelinePage:
    """States, runs, decisions, findings: the history of a ticket, oldest first, paged (ADR 0206)."""
    item, project = await _load(session, id, principal)
    _, org_slug = await resolve_project(session, project.id)
    if not principal.can(Permission.PROJECT_READ, org_slug, project.slug):
        raise forbidden()

    return await timeline_of(session, item, page)


@router.get("/work-items/{id}/hand-offs", response_model=HandOffPage, operation_id="getWorkItemHandOffs")
async def hand_offs(id: str, session: Db, principal: Me, page: Pagination) -> HandOffPage:
    """The ticket's hand-off receipts, output by output (S25-04): who produced it, who read it, under
    which digest, and what it is worth today. A page is a number of outputs (ADR 0206)."""
    item, project = await _load(session, id, principal)
    _, org_slug = await resolve_project(session, project.id)
    if not principal.can(Permission.PROJECT_READ, org_slug, project.slug):
        raise forbidden()
    return await work_item_handoffs(session, item, page)


@router.get(
    "/work-items/{id}/artifacts", response_model=WorkItemArtifactPage, operation_id="listWorkItemArtifacts"
)
async def list_artifacts(id: str, session: Db, principal: Me, page: Pagination) -> WorkItemArtifactPage:
    """The revisions of the work item's artifacts, by name then version (ADR 0049), one page at a time
    (ADR 0206): the cursor is the `(name, version)` of the last one, so a revision written meanwhile
    shifts nothing. `my_shares` says which outputs of the page the CALLER shares (S95-11), never that someone
    else does."""
    item = await _readable(session, principal, id)
    rows, meta = await keyset_page(
        session,
        select(ArtifactRecord).where(ArtifactRecord.work_item_id == item.id),
        sort=ArtifactRecord.name,
        then=(ArtifactRecord.version,),
        tiebreak=ArtifactRecord.id,
        page=page,
        descending=False,
    )
    mine = await shares_of(session, principal, item.id)
    _, organisation = await resolve_project(session, item.project_id)
    return WorkItemArtifactPage(
        items=[to_contract(row) for row in rows],
        my_shares=[
            MyArtifactShare(
                output=name,
                artifact_id=held.artifact_id,
                published_version=held.published_version,
                suspended=held.suspended,
            )
            for name, held in mine.items()
            if name in {row.name for row in rows}
        ],
        org=organisation,
        meta=meta,
    )


@router.post(
    "/work-items/{id}/files",
    response_model=list[Artifact],
    status_code=status.HTTP_201_CREATED,
    operation_id="attachWorkItemFiles",
)
async def attach_files(id: str, request: Request, session: Db, principal: Me) -> list[Artifact]:
    """A person hands files to the work item, multipart (`files`, repeated): each becomes an input
    artifact the workflow's steps may read as `attachments` (ADR 0201)."""
    item, project = await _load(session, id, principal)
    _, org_slug = await resolve_project(session, project.id)
    if not principal.can(Permission.PROJECT_READ, org_slug, project.slug):
        raise not_found("Work item", id)  # a work item of an organisation the caller is not in does not exist
    if not principal.can(Permission.ITEM_CONTROL, org_slug, project.slug):
        raise forbidden("handing files to a work item needs at least the contributor role")
    workflow = workflow_model(await work_item_workflow(session, item))
    declared = attachments_of(workflow)
    limit = file_limit(project)
    length = request.headers.get("content-length")
    if declared is not None and length and length.isdigit() and int(length) > declared.max * limit + ENVELOPE:
        raise ApiError(413, "Payload too large", f"at most {declared.max} files of {limit} bytes each")
    sent: list[HandedFile] = []
    async with request.form(max_files=50, max_fields=2) as form:
        for upload in form.getlist("files"):
            if not isinstance(upload, UploadFile):
                raise unprocessable("`files` holds files, not text fields")
            # One byte past the limit is enough to refuse it, without reading a whole oversized body.
            sent.append(HandedFile(upload.filename or "", await upload.read(limit + 1)))
    rows = await hand_files(session, object_store(), principal, project, item, workflow, sent)
    return [to_contract(row) for row in rows]


@router.get("/work-items/{id}/artifacts/{ref}", response_model=Artifact, operation_id="getWorkItemArtifact")
async def get_artifact(id: str, ref: str, session: Db, principal: Me) -> Artifact:
    """One revision: `name` for the latest, `name@version` for a given one."""
    item = await _readable(session, principal, id)
    return to_contract(await revision(session, item.id, ref))


@router.get("/work-items/{id}/artifacts/{ref}/content", operation_id="getWorkItemArtifactContent")
async def get_artifact_content(
    id: str,
    ref: str,
    session: Db,
    principal: Me,
    download: Annotated[bool, Query(description="attachment rather than inline")] = False,
) -> Response:
    """The bytes of a revision, served with its media type once their digest is checked again:
    content altered behind the platform is refused (409), never served."""
    item = await _readable(session, principal, id)
    row = await revision(session, item.id, ref)
    data = await content_or_conflict(object_store(), row)
    if download:
        await output_exported(session, principal, row, format_="content")
    return Response(content=data, media_type=row.media_type, headers=content_headers(row, download=download))


@router.get(
    "/work-items/{id}/artifacts/{ref}/export",
    operation_id="exportWorkItemArtifact",
    response_class=Response,
    responses={200: {"content": {"application/octet-stream": {}, "text/markdown": {}}}},
)
async def export_artifact(
    id: str,
    ref: str,
    session: Db,
    principal: Me,
    format: Annotated[
        Literal["pptx", "docx", "xlsx", "md"],
        Query(description="the file to lay out; a work item's output has no layout: a docx by default"),
    ] = "docx",
) -> Response:
    """A Markdown revision of the work item as a file (S95-13, ADR 0295 §4): a docx, a pptx or an xlsx laid
    out from it, or `md`, the source itself. Read under the rights of the revision's content (the project,
    and the mark of a restricted work item), decided here before the export is rendered or taken from
    memory; the rest is a person's export (`artifact_exports.download`): the same check of the digest, the
    same cache, nothing stored."""
    item = await _readable(session, principal, id)
    row = await revision(session, item.id, ref)
    served = await artifact_exports.download(
        session, object_store(), row, format, title=artifact_exports.title_of(row)
    )
    await output_exported(session, principal, row, format_=format)
    return Response(content=served.data, media_type=served.media_type, headers=served.headers)


@router.post(
    "/work-items/{id}/artifacts/{ref}/page",
    response_model=PageAddress,
    operation_id="openWorkItemArtifactPage",
)
async def open_artifact_page(
    id: str, ref: str, request: Request, session: Db, principal: Me, settings: Config
) -> PageAddress:
    """The address the console frames this output at, for five minutes and this browser session (ADR 0301
    point 6), or why it does not run (`code`)."""
    item = await _readable(session, principal, id)
    project = await session.get_one(Project, item.project_id)
    address = await artifact_pages.ask(
        session,
        principal,
        await revision(session, item.id, ref),
        org_id=project.org_id,
        holder_id=item.id,
        console=await console_of(request, settings),
        item=item,
    )
    return PageAddress(url=address.url, expires_at=address.expires_at, inert=address.inert)


@router.get("/work-items/{id}/journey", response_model=WorkItemJourney, operation_id="getWorkItemJourney")
async def journey(id: str, session: Db, principal: Me) -> WorkItemJourney:
    """The ticket's journey through ITS workflow, in one read: what the console animates (S22-01)."""
    item, project = await _load(session, id, principal)
    _, org_slug = await resolve_project(session, project.id)
    if not principal.can(Permission.PROJECT_READ, org_slug, project.slug):
        raise forbidden()
    return await journey_of(session, item)


@router.post(
    "/work-items/{id}/decisions",
    response_model=HumanRequestDto,
    status_code=status.HTTP_202_ACCEPTED,
    operation_id="postDecision",
)
async def post_decision(
    id: str, body: DecisionRequest, session: Db, principal: Me, settings: Config
) -> HumanRequestDto:
    """Record the decision, pass it to the workflow, and close the human request. The person's own session
    decides (ADR 0154 §7): an API token does not, unless the deployment keeps `post_decision` open."""
    require_person_session(principal, "deciding", settings=settings, legacy=POST_DECISION)
    item, project = await _load(session, id, principal)
    _, org_slug = await resolve_project(session, project.id)
    if not principal.can(Permission.ITEM_DECIDE, org_slug, project.slug):
        raise forbidden("deciding needs at least the developer role")

    request_row = await human_decisions.decide(
        session, principal, item, project, org_slug, body, settings=settings
    )
    return human_request_dto(request_row)


@router.delete(
    "/work-items/{id}/human-requests/{request_id}/draft",
    status_code=status.HTTP_204_NO_CONTENT,
    operation_id="discardDecisionDraft",
)
async def discard_decision_draft(id: str, request_id: str, session: Db, principal: Me) -> Response:
    """Discard the draft a person's client deposited through the MCP door (ADR 0163 point 7). Whoever may
    answer the request may discard it: the decision route's rank and addressee rules, an organisation
    administrator included. Audited; a decided request is a 409, a request without a draft a 404."""
    item, project = await _load(session, id, principal)
    _, org_slug = await resolve_project(session, project.id)
    row = (
        await session.execute(
            select(HumanRequest).where(HumanRequest.id == request_id, HumanRequest.work_item_id == item.id)
        )
    ).scalar_one_or_none()
    if row is None:
        raise not_found("Human request", request_id)
    if await may_answer(session, principal, item, project, org_slug, row) == "refused":
        raise forbidden("discarding a draft needs the right to answer this request")
    if row.decided_at is not None:
        raise conflict("this request has already been decided")
    if not row.draft:
        raise not_found("Draft", request_id)
    draft = dict(row.draft)
    row.draft = None
    await record(
        session,
        principal,
        "workitem.decision.draft.discard",
        org_id=project.org_id,
        target_type="work_item",
        target_id=item.id,
        request_id=row.id,
        kind=draft.get("kind"),
        drafted_by=draft.get("by"),
        via=draft.get("via"),
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/work-items/{id}/human-requests/{request_id}/assignee",
    response_model=HumanRequestDto,
    operation_id="reassignHumanRequest",
)
async def reassign_human_request(
    id: str, request_id: str, body: AssigneeChange, session: Db, principal: Me
) -> HumanRequestDto:
    """An organisation administrator readdresses a waiting request (ADR 0153): to a person, a group, or
    both (the person first, the group once the SLA has passed). The override is kept on the request and
    replaces the workflow's actor for this request only; the workflow does not change. Audited, with
    who it was addressed to before and after, and why."""
    item, project = await _load(session, id, principal)
    _, org_slug = await resolve_project(session, project.id)
    if principal.org_roles.get(org_slug) != Role.ORG_ADMIN:
        raise forbidden("reassigning a waiting request is an organisation administrator's gesture")
    user = body.user.strip().lower() if body.user else None
    group = group_for(body.group, project.slug) if body.group and body.group.strip() else None
    if user is None and group is None:
        raise unprocessable("a request is reassigned to a person (`user`), a group (`group`), or both")
    if not body.reason.strip():
        raise unprocessable("a reassignment says why (`reason`): it is kept in the audit log")
    row = (
        await session.execute(
            select(HumanRequest).where(HumanRequest.id == request_id, HumanRequest.work_item_id == item.id)
        )
    ).scalar_one_or_none()
    if row is None:
        raise not_found("Human request", request_id)
    if row.decided_at is not None:
        raise conflict("this request has already been decided")
    if user is not None and user not in await users_known_in(session, project.org_id):
        raise unprocessable(f"`{user}` is not a member of this organisation")
    before = await assignee_of_the_request(session, item, row)
    after = StepAssignee(user=user, group=group, reassigned=True)
    row.assignee = {"user": user, "group": group}
    await record(
        session,
        principal,
        "workitem.request.reassign",
        org_id=project.org_id,
        target_type="work_item",
        target_id=item.id,
        request_id=row.id,
        transition=row.transition_id,
        before=before.as_dict() if before else None,
        after=after.as_dict(),
        reason=body.reason.strip(),
    )
    # The new assignee is told in person, beside the audit row; a failure of the notice never fails the act.
    await personal_notices.tell_the_step(session, item=item, row=row, assignee=after)
    return human_request_dto(row, fields=item.fields)


async def _migration_target(
    session: Any, item: WorkItem, project: Project, body: WorkItemAction
) -> tuple[WorkflowDef, str, dict[str, Any]]:
    """The target definition of a `migrate`, the state the work item takes in it, and what the
    interpreter receives, read and checked HERE (ADR 0031).

    The interpreter does no I/O: it receives the definition itself, not its
    identifier. The ticket's current state must exist in the target, or be mapped to it — otherwise 422,
    and nothing is sent. A run in progress would change the state before the migration, and the mapping
    checked here would no longer hold: 409. A person asked does not hold it (ADR 0308 §6), as for `reroute`:
    the interpreter closes the request as superseded and migrates from the state checked here.
    """
    if not body.workflow_def_id:
        raise unprocessable("migrate needs workflow_def_id: the version to migrate the work item to")
    definition_row = await session.get(WorkflowDef, body.workflow_def_id)
    if definition_row is None or definition_row.project_id != project.id:
        raise not_found("Workflow definition", body.workflow_def_id)
    running = select(Run.id).where(Run.work_item_id == item.id, Run.status.in_(("queued", "running")))
    if (await session.execute(running.limit(1))).first() is not None:
        raise conflict(
            "a run of this work item is in progress: pause the work item, let the run finish, then migrate"
        )
    target = workflow_model(definition_row)
    try:
        state = WorkflowEngine(target).can_migrate_to(target, item.state, body.state_mapping)
    except ValueError as error:
        raise unprocessable(str(error)) from error
    return definition_row, state, target.model_dump(mode="json", by_alias=True, exclude_none=True)


async def _migrate_before_start(
    session: Any, project: Project, item: WorkItem, target: WorkflowDef, state: str
) -> None:
    """A work item nobody started has no interpreter to receive the migration: the pin and the state
    change here, as `_reroute` does, and its timeline says it as `record_migration` writes it. Nothing is
    started: the interpreter reads the pin when a person, or the tracker, starts the work item."""
    from_state, item.workflow_def_id, item.state = item.state, target.id, state
    await persist_event(
        session,
        EventType.WORKITEM_MIGRATED,
        project_id=project.id,
        work_item_id=item.id,
        project_slug=project.slug,
        subject=item.tracker_key,
        from_state=from_state,
        to_state=state,
        workflow_def_id=target.id,
        workflow=f"{target.name}@{target.version}",
    )


def _note_pending_migration(item: WorkItem, target: WorkflowDef, action: str, by: str) -> None:
    """A change of workflow sent to a paused work item waits for the resume (ADR 0308 §6): its interpreter
    applies it then. Until it does — `record_migration` clears it, applied or refused — the work item says
    so. A work item that is not paused migrates at once, and nothing is written."""
    if not item.paused:
        return
    item.pending_migration = {
        "workflow": target.name,
        "version": target.version,
        "workflow_def_id": target.id,
        "action": action,
        "by": by,
        "at": utcnow().isoformat(),
    }


async def _reroute(
    session: Any, principal: Any, project: Project, item: WorkItem, body: WorkItemAction
) -> None:
    """The work item moves to another workflow of its project, at that workflow's initial state
    (ADR 0123 §1): ADR 0031's `migrate`, with the mapping computed here. Accepted while a person is
    asked — the interpreter closes the request as superseded — and before the interpreter started (the
    pin and the state change here); refused while a run is in progress and once the work item ended.
    The first re-route judges the routing that chose the workflow (`record_reroute`)."""
    if not body.workflow:
        raise unprocessable("reroute needs workflow: the name of the workflow to move the work item to")
    if item.closed_at is not None:
        raise conflict("the work item has ended: it can no longer change workflow")
    target_row = await active_workflow_named(session, project.id, body.workflow)
    if target_row is None:
        raise unprocessable(f"workflow `{body.workflow}` is unknown or inactive in this project")
    current = workflow_model(await work_item_workflow(session, item)).metadata.name
    if current == target_row.name:
        raise conflict(f"the work item already follows `{current}`")
    running = select(Run.id).where(Run.work_item_id == item.id, Run.status.in_(("queued", "running")))
    if (await session.execute(running.limit(1))).first() is not None:
        raise conflict(
            "a run of this work item is in progress: stop the work item or let the run finish, "
            "then change its workflow"
        )
    target = workflow_model(target_row)
    initial = WorkflowEngine(target).initial_state
    if item.temporal_wf_id is None:
        item.workflow_def_id, item.state = target_row.id, initial
    else:
        control = Control(
            action="migrate",
            workflow_def_id=target_row.id,
            workflow=target.model_dump(mode="json", by_alias=True, exclude_none=True),
            state_mapping={item.state: initial},
            reason=body.reason,
            by=principal.email,
        )
        try:
            await deliver_control(item, project, control)
        except InterpreterNotRunningError as gone:
            raise await _control_not_delivered(item, body.action, gone) from gone
        _note_pending_migration(item, target_row, "reroute", principal.email)
    await record_reroute(session, item.id, target_row.name)
    await record(
        session,
        principal,
        "workitem.reroute",
        org_id=project.org_id,
        target_type="work_item",
        target_id=item.id,
        reason=body.reason,
        from_workflow=current,
        to_workflow=target_row.name,
    )


EVAL_ITEM_HAS_NO_INTERPRETER = (
    "this work item has no interpreter: it is driven by an eval matrix (`EvalMatrix`), which runs its "
    "stage itself; to stop it, cancel that `EvalMatrix` workflow in Temporal"
)


async def _control_not_delivered(item: WorkItem, action: str, gone: InterpreterNotRunningError) -> ApiError:
    if item.created_by == "eval":
        # An eval item is run by `EvalMatrix` itself and never gets an interpreter (#715).
        return ApiError(
            status.HTTP_409_CONFLICT,
            "Driven by an eval matrix",
            EVAL_ITEM_HAS_NO_INTERPRETER,
            errors=[{"code": "driven_by_eval_matrix", "msg": EVAL_ITEM_HAS_NO_INTERPRETER}],
        )
    return await interpreter_not_running(gone, f"the `{action}` action")


async def _control(
    session: Any, principal: Any, project: Project, item: WorkItem, org_slug: str, body: WorkItemAction
) -> None:
    """pause, resume or stop, signalled to the interpreter. A stop whose interpreter already ended without
    closing the work item closes it here, as one never started is (`stop_orphaned`): the only other way
    out was to start it again, agents and all. One that has ended is refused as such: the generic 409 told
    the person to send `mark_agent_ready` first, which starts a new pass of an ended work item."""
    if item.closed_at is not None:
        raise conflict(f"the work item has ended: there is nothing left to {body.action}")
    try:
        action = cast(ControlAction, body.action)
        await apply_control(session, principal, project, item, org_slug, action, body.reason, None)
    except InterpreterNotRunningError as gone:
        if body.action == "stop" and item.created_by != "eval" and item.closed_at is None:
            await stop_orphaned(session, principal, project, item, body.reason)
            return
        raise await _control_not_delivered(item, body.action, gone) from gone


async def _stopped_before_start(
    session: Any, principal: Any, project: Project, item: WorkItem, body: WorkItemAction
) -> bool:
    """A stop of a work item no interpreter ever ran: closed here, since there is nothing to signal (ADR 0308
    §6). An eval matrix's has none either, and is stopped by cancelling its matrix (#715): not this."""
    if item.temporal_wf_id is not None or item.created_by == "eval":
        return False
    if item.closed_at is not None:
        raise conflict("the work item has ended: there is nothing left to stop")
    await stop_before_start(session, principal, project, item, body.reason)
    return True


async def _start_interpreter(
    session: Any, principal: Any, project: Project, item: WorkItem, body: WorkItemAction
) -> None:
    """`mark_agent_ready`: the work item's interpreter, started once its workflow's required files are
    there (ADR 0201 §7); an ended work item's next pass (`_start_again`)."""
    if item.closed_at is not None:
        await _start_again(session, principal, project, item, body)
        return
    await refuse_start_below_min(session, workflow_model(await work_item_workflow(session, item)), item)
    payload = {
        "project_id": project.id,
        "project_slug": project.slug,
        "work_item_id": item.id,
        "tracker_key": item.tracker_key,
    }
    workflow_id = await interpreter_of(item, project)
    with organisation_scope(project.org_id):
        await get_temporal().start_interpreter(workflow_id, payload)
    item.temporal_wf_id = workflow_id


async def _start_again(
    session: Any, principal: Any, project: Project, item: WorkItem, body: WorkItemAction
) -> None:
    """A person starts an ended work item: a new pass of it (C1), where it stopped when a person had
    stopped it, at the start when it had reached its end.

    Before, the start went to `start_interpreter` under the id of the interpreter that had ended.
    Temporal refuses a second run of a COMPLETED id (`ALLOW_DUPLICATE_FAILED_ONLY`), the client reads
    the refusal as "already started", and the action answered 202 with nothing started: on 2026-12-18,
    twenty work items stopped to free runner slots showed "Start" and never started."""
    from ..services.recurrence import restart_work_item

    if item.created_by == "eval":
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "Driven by an eval matrix",
            EVAL_ITEM_HAS_NO_INTERPRETER,
            errors=[{"code": "driven_by_eval_matrix", "msg": EVAL_ITEM_HAS_NO_INTERPRETER}],
        )
    why = (body.reason or "").strip() or f"started again by {principal.email}"
    # `None`: another door claimed this pass first, and its interpreter is the one that runs.
    await restart_work_item(session, project, item, door="console", reason=why, where_it_stopped=True)


@router.post(
    "/work-items/{id}/comments",
    response_model=WorkItemComment,
    status_code=status.HTTP_201_CREATED,
    operation_id="createWorkItemComment",
)
async def create_comment(
    id: str,
    body: WorkItemCommentCreate,
    session: Db,
    principal: Me,
    idempotency_key: Annotated[str, Header(max_length=200)] = "",
) -> WorkItemComment:
    """A person's comment through the project's tracker, on an open or an ended work item (S63-83). The
    right is the one to act on the work item; an item whose content the caller may not read is 404.
    With `Idempotency-Key`, the same request sent again answers the first comment and posts nothing (S63-83c);
    the same key with another text is 409."""
    item, project = await _load(session, id, principal)
    _, org_slug = await resolve_project(session, project.id)
    if not principal.can(Permission.ITEM_CONTROL, org_slug, project.slug):
        raise forbidden("commenting on a work item needs at least the developer role")
    return await post_comment(session, principal, project, item, body.markdown, key=idempotency_key)


@router.post(
    "/work-items/{id}/actions", status_code=status.HTTP_202_ACCEPTED, operation_id="postWorkItemAction"
)
async def post_action(id: str, body: WorkItemAction, session: Db, principal: Me) -> dict[str, str]:
    """pause, resume, stop, migrate, rerun_stage, mark_agent_ready, reroute (ADR 0123)."""
    item, project = await _load(session, id, principal)
    _, org_slug = await resolve_project(session, project.id)
    if not principal.can(Permission.ITEM_CONTROL, org_slug, project.slug):
        raise forbidden("controlling a work item needs at least the developer role")
    if item.imported:
        # Imported for a demonstration (ADR 0216): no workflow runs it, and none is started for it here —
        # `mark_agent_ready` would start an interpreter, and its agents, on a past nobody lived.
        raise conflict(
            f"`{item.tracker_key}` was imported from a demonstration history: no workflow runs it, so it "
            "takes no action; its waiting request, if any, is decided as any other"
        )

    if body.action == "reroute":
        await _reroute(session, principal, project, item, body)
        return {"status": "accepted", "action": body.action}
    if body.action in (START, RESUME):
        await _refuse_while_blocked(session, principal, project, item, body)
    if body.action == "mark_agent_ready":
        await _start_interpreter(session, principal, project, item, body)
    else:
        if body.action == "stop" and await _stopped_before_start(session, principal, project, item, body):
            return {"status": "accepted", "action": body.action}
        if body.action in {"pause", "resume", "stop"}:
            await _control(session, principal, project, item, org_slug, body)
            return {"status": "accepted", "action": body.action}
        if body.action == "rerun_stage":
            await grant_top_up(session, principal, project, item, body.top_up_usd)
            await supersede_parking_requests(session, item, principal.email)
        definition: dict[str, Any] | None = None
        target: WorkflowDef | None = None
        started = True
        if body.action == "migrate":
            target, state, definition = await _migration_target(session, item, project, body)
            # An eval item never has an interpreter, and an ended one no longer moves: both are refused below.
            ended, by_eval = item.closed_at is not None, item.created_by == "eval"
            started = item.temporal_wf_id is not None or ended or by_eval
            if not started:
                await _migrate_before_start(session, project, item, target, state)
        if started:
            control = Control(
                action=body.action,
                workflow_def_id=body.workflow_def_id,
                workflow=definition,
                state_mapping=body.state_mapping,
                run_id=body.run_id,
                reason=body.reason,
                by=principal.email,
            )
            try:
                await deliver_control(item, project, control)
            except InterpreterNotRunningError as gone:
                raise await _control_not_delivered(item, body.action, gone) from gone
            if body.action == "migrate" and target is not None:
                _note_pending_migration(item, target, "migrate", principal.email)

    await record(
        session,
        principal,
        f"workitem.{body.action}",
        org_id=project.org_id,
        target_type="work_item",
        target_id=item.id,
        reason=body.reason,
    )
    if body.action in ("mark_agent_ready", "rerun_stage"):  # work started or replayed by a person (ADR 0383)
        await record_activity(session, project.org_id, principal.user_id)
    return {"status": "accepted", "action": body.action}


async def _refuse_while_blocked(
    session: Any, principal: Any, project: Project, item: WorkItem, body: WorkItemAction
) -> None:
    """A blocked work item does not start or resume (ADR 0308 §2): 409 naming what it waits for, and the start
    is remembered (committed before the refusal) to be made once they are done. `force` goes past them,
    audited; a start made now drops one that waited."""
    still_open = await open_blockers(session, item)
    if not still_open:
        item.start_when_unblocked = None
        return
    if body.force:
        await record_forced(session, principal, project, item, body.action, still_open)
        return
    await remember_start(session, principal, project, item, body.action, still_open)
    # The refusal rolls the request back: what it remembers must stay.
    await session.commit()
    raise conflict(
        blocked_detail(item, still_open, body.action),
        extra={
            "blocked_by": [blocker.tracker_key for blocker in still_open],
            "start_when_unblocked": True,
        },
    )
