# SPDX-License-Identifier: Apache-2.0
"""What a discussion may propose on the platform itself (S63-62, ADR 0158 amended, ADR 0235): the tools
`propose_item_action`, `save_to_ticket`, `propose_work_item_comment` (S63-83) and `propose_work_item`
(S63-61, in `conversation_work_items`). Proposals only.

Calling one executes NOTHING: it stores a `ConversationAction` of kind `write` with the reserved need
`tranibor` (no new kind: ADR 0168), `proposed`, the arguments as the agent gave them, a plain-language
`summary` built here (never by the model: "Pause REC-12 at step Screening") and the `target` it was proposed
for. The conversation's owner confirms it in a person session, with one gesture per card
(`POST /me/conversations/{id}/actions/{action}/confirm`, which an API token cannot reach), or refuses it.

Both the proposal and the confirmation read THE PERSON'S rights on that work item, from their own request at
confirmation: they must read it (a marked work item does not exist for a person who does not read its bases,
ADR 0114) and hold `item:control` in its project, else nothing is proposed, or 403 `item_forbidden` and
nothing happens. The state is read again at confirmation, because it moves between the proposal and the
gesture: a work item that ended, a pause that is no longer one, a step the work item has left answer 409
`item_state_changed` and nothing happens.

- `propose_item_action(work_item, action: pause | resume | rerun_stage, stage?)`: confirming calls the
  console's own services (`work_item_controls`), the same signal, budget rule and audit rows as
  `POST /work-items/{id}/actions`. `stage` is a check, not a target: a replay is of the current step.
- `save_to_ticket(work_item, title, markdown)`: confirming saves the markdown as a file handed to the work
  item (ADR 0201, `handed_files.hand_files`, the person's identity) when its workflow declares
  `metadata.attachments` taking markdown, has room and the item is open; otherwise as a markdown artefact of
  the work item, produced by the assistant (`artifacts.record_note`). The file lives under the work item, so
  the work item's restricted mark governs who reads it: the person must read the work item to save to it.

- `propose_work_item_comment(work_item, markdown)`: confirming posts the comment through
  `work_item_comments.post_comment`, the path of `POST /work-items/{id}/comments`, open or ended. After a
  restricted read none is proposed for a tracker outside the platform (ADR 0253).

A discussion opened through the MCP door keeps the restriction of its token (`conversation_origin`, S63-48):
`person_of` narrows the person to the token's project, and a read-only token proposes nothing.

Every call of both tools writes a line of the reads journal (ADR 0133 point 6) and the proposal a
`action.proposed` event, as launches do. The ledger booking through `conversation_booking.book_call` is
ADR 0235's S63-41, not on main yet: these calls are not booked there (ledger and tool-call count) until it is.
"""

from __future__ import annotations

from typing import Any, Final

from fastapi import status as http
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_contracts import Workflow
from tranibor_core import utcnow
from tranibor_core.prompt_loop import LoopTool
from tranibor_core.restricted import is_marked

from ..audit import record as audit
from ..db.models import (
    AgentSessionRecord,
    AssistantRead,
    ConversationAction,
    Organization,
    Project,
    WorkItem,
)
from ..errors import ApiError, conflict
from ..knowledge.marked import readable
from ..object_store import object_store
from ..rbac import Permission, Principal
from ..schemas.conversation_actions import ConversationActionConfirmation
from ..temporal import InterpreterNotRunningError
from ..tenant_host import org_base_url_of_id
from .agent_sessions import journal
from .artifacts import handed_artifacts, record_note
from .conversation_launches import person_of
from .conversation_web import carry_mark, is_tainted
from .definitions import work_item_workflow, workflow_model
from .handed_files import HandedFile, attachments_of, hand_files, is_terminal, slug
from .work_item_comments import (
    COMMENT_MAX,
    outside_tracker,
    post_comment,
    refusal_of_text,
    restricted_refusal,
)
from .work_item_controls import apply_control, rerun_stage

#: The reserved need of the platform's own proposals: a manifest's need cannot take this name.
NEED: Final = "tranibor"
ITEM_ACTION: Final = "item_action"
SAVE: Final = "save_to_ticket"
PROPOSE_ITEM_ACTION: Final = "propose_item_action"
PROPOSE_WORK_ITEM: Final = "propose_work_item"
PROPOSE_COMMENT: Final = "propose_work_item_comment"
#: The operation a confirmed comment is stored under.
COMMENT: Final = "comment_work_item"
#: S63-64: `conversation_decision_drafts`, served from `call` like the others.
DRAFT_DECISION: Final = "draft_decision"
#: The operation a work item's proposal stores (`conversation_work_items.OPERATION`).
WORK_ITEM_OPERATION: Final = "create_work_item"
TOOLS: Final = frozenset({PROPOSE_ITEM_ACTION, SAVE, PROPOSE_COMMENT, PROPOSE_WORK_ITEM, DRAFT_DECISION})
ACTIONS: Final = ("pause", "resume", "rerun_stage")
TITLE_MAX = 120
MARKDOWN_MAX = 100_000
_REFERENCE = {"type": "string", "minLength": 1, "maxLength": 255}
_BY_ITSELF = "the work item's key (REC-12) or its id"


def offered(record: AgentSessionRecord) -> dict[str, LoopTool]:
    """These tools, to a person's conversation with an installation: the work item is an argument, so a
    ticket in focus or named in the message is all it takes. The rights are read when it is called."""
    if record.kind != "conversation" or not record.installation_id or not record.user_id:
        return {}
    return {
        PROPOSE_ITEM_ACTION: LoopTool(
            PROPOSE_ITEM_ACTION,
            "Propose to pause, resume or replay the current step of a work item. Calling it does NOT do "
            "anything: the person confirms or refuses it in the console. Use it only when the person asked "
            f"for it about a ticket in focus or named; `work_item` is {_BY_ITSELF}.",
            {
                "type": "object",
                "properties": {
                    "work_item": _REFERENCE,
                    "action": {"type": "string", "enum": list(ACTIONS)},
                    "stage": {"type": "string", "maxLength": 100},
                },
                "required": ["work_item", "action"],
                "additionalProperties": False,
            },
        ),
        PROPOSE_COMMENT: LoopTool(
            PROPOSE_COMMENT,
            "Propose to post a comment on a work item, open or ended, through its project's tracker: to "
            "leave evidence on a ticket (the commit, the pull request, the test) without reopening it. "
            "Calling it does NOT post anything: the person reads the whole text and confirms or refuses it "
            "in the console. The comment is public in the tracker and signed by the person. "
            f"`work_item` is {_BY_ITSELF}.",
            {
                "type": "object",
                "properties": {
                    "work_item": _REFERENCE,
                    "markdown": {"type": "string", "minLength": 1, "maxLength": COMMENT_MAX},
                },
                "required": ["work_item", "markdown"],
                "additionalProperties": False,
            },
        ),
        SAVE: LoopTool(
            SAVE,
            "Propose to save a text of this discussion (an answer, a summary) to a work item as a markdown "
            "file. Calling it does NOT save anything: the person confirms or refuses it in the console. "
            f"`work_item` is {_BY_ITSELF}; `markdown` is the whole text to keep.",
            {
                "type": "object",
                "properties": {
                    "work_item": _REFERENCE,
                    "title": {"type": "string", "minLength": 1, "maxLength": TITLE_MAX},
                    "markdown": {"type": "string", "minLength": 1, "maxLength": MARKDOWN_MAX},
                },
                "required": ["work_item", "title", "markdown"],
                "additionalProperties": False,
            },
        ),
    }


def _read(record: AgentSessionRecord, operation: str, key: str | None = None) -> AssistantRead:
    return AssistantRead(
        org_id=record.org_id,
        installation_id=record.installation_id or "",
        user_id=record.user_id or "",
        conversation_id=record.id,
        work_item_key=key,
        need=NEED,
        operation=operation,
        at=utcnow(),
    )


def _step(workflow: Workflow, item: WorkItem) -> str:
    declared = workflow.states.get(item.state)
    return (declared.display if declared is not None and declared.display else None) or item.state


def _inapplicable(workflow: Workflow, item: WorkItem, action: str, stage: str | None) -> str | None:
    """Why the action does not apply to the work item as it is now; `None` when it does."""
    key = item.tracker_key
    if item.imported:
        return f"{key} was imported from a demonstration history: no workflow runs it"
    if item.closed_at is not None or is_terminal(workflow, item):
        return f"{key} is {_step(workflow, item)}: it takes no action"
    if action == "pause" and item.paused:
        return f"{key} is already paused"
    if action == "resume" and not item.paused:
        return f"{key} is not paused"
    if stage is not None and stage.strip().lower() not in {item.state.lower(), _step(workflow, item).lower()}:
        return f"{key} is at step {_step(workflow, item)}, not {stage}"
    return None


def _wording(workflow: Workflow, item: WorkItem, action: str) -> str:
    step, key = _step(workflow, item), item.tracker_key
    return {
        "pause": f"Pause {key} at step {step}",
        "resume": f"Resume {key}, paused at step {step}",
        "rerun_stage": f"Run step {step} of {key} again",
    }[action]


async def _find(session: AsyncSession, record: AgentSessionRecord, reference: str) -> list[WorkItem]:
    """The work items of the conversation's organisation the reference names: by id, else by key."""
    for column in (WorkItem.id, WorkItem.tracker_key):
        rows = await session.execute(
            select(WorkItem)
            .join(Project, Project.id == WorkItem.project_id)
            .where(Project.org_id == record.org_id, column == reference)
            .limit(2)
        )
        found = list(rows.scalars())
        if found:
            return found
    return []


async def _person_may(
    session: AsyncSession, person: Principal | None, record: AgentSessionRecord, item: WorkItem
) -> tuple[Project | None, str]:
    """The item's project and the organisation's slug when `person` reads the work item and holds
    `item:control` in its project; `None` otherwise (the work item does not exist for them, or they may not
    control it: the same words, so that a work item they cannot read is not confirmed to exist)."""
    project = await session.get(Project, item.project_id)
    organisation = await session.get(Organization, record.org_id)
    if person is None or project is None or organisation is None:
        return None, ""
    if (
        not person.can(Permission.PROJECT_READ, organisation.slug, project.slug)
        or not await readable(session, person, item, record.org_id)
        or not person.can(Permission.ITEM_CONTROL, organisation.slug, project.slug)
    ):
        return None, organisation.slug
    return project, organisation.slug


def _handed(workflow: Workflow, item: WorkItem, known: int, name: str, names: set[str]) -> bool:
    """Whether a file handed to the work item is what this save should be: its workflow declares
    attachments that take markdown, the work item is open and has room for one more name."""
    declared = attachments_of(workflow)
    if declared is None or "markdown" not in declared.accept or is_terminal(workflow, item):
        return False
    return item.closed_at is None and (name in names or known + 1 <= declared.max)


def _file_name(title: str) -> str:
    base = slug(title)
    stem = base[:-3] if base.lower().endswith(".md") else base
    return f"{stem or 'note'}.md"[:128]


async def _how_to_save(
    session: AsyncSession, workflow: Workflow, item: WorkItem, title: str
) -> tuple[str, str]:
    """`(path, file name)`: `handed_file` or `artefact`, read from the work item as it is now."""
    name = _file_name(title)
    names = {row.name for row in await handed_artifacts(session, item.id)}
    if _handed(workflow, item, len(names), name, names):
        return "handed_file", name
    return "artefact", f"note-{name}"[:128]


async def call(
    session: AsyncSession, record: AgentSessionRecord, name: str, arguments: dict[str, Any]
) -> str:
    """The agent called one of the two tools; what it reads back. Nothing is executed."""
    from .conversation_origin import writes_allowed

    if not writes_allowed(record):  # S63-48: opened with a read-only token, never offered, never served
        return "not proposed: this discussion was opened with a read-only token. Nothing was proposed."
    if name == DRAFT_DECISION:  # S63-64: a draft on the person's own request, never a decision
        from .conversation_decision_drafts import call as draft_decision

        return await draft_decision(session, record, arguments)
    from .conversation_project_proposals import TOOLS as PROJECT_TOOLS

    if name in PROJECT_TOOLS:  # a new project, the copy of a workflow: proposals with no work item
        from .conversation_project_proposals import call as propose_project

        return await propose_project(session, record, name, arguments)
    from .conversation_skill_proposals import TOOLS as SKILL_TOOLS

    if name in SKILL_TOOLS:  # S109-11: a skill to keep
        from .conversation_skill_proposals import call as propose_skill

        return await propose_skill(session, record, arguments)
    from .conversation_applications import TOOLS as APPLICATION_TOOLS

    if name in APPLICATION_TOOLS:  # S97-10: an application instead of an artifact, in a project
        from .conversation_applications import call as propose_application

        return await propose_application(session, record, arguments)
    if name == PROPOSE_WORK_ITEM:  # S63-61: no work item yet, a project and a workflow
        from .conversation_work_items import call as propose_work_item

        return await propose_work_item(session, record, arguments)
    reference = arguments.get("work_item")
    session.add(_read(record, name))
    if not isinstance(reference, str) or not reference.strip():
        return f"not proposed: `work_item` is {_BY_ITSELF}"
    found = await _find(session, record, reference.strip())
    if len(found) > 1:
        return f"not proposed: `{reference}` names several work items; give the work item's id"
    person = await person_of(session, record)
    project, _ = await _person_may(session, person, record, found[0]) if found else (None, "")
    if project is None:
        return (
            f"not proposed: no work item `{reference}` that the person may control (it needs the developer "
            "role in its project, or above). Tell them so; nothing was proposed."
        )
    item = found[0]
    workflow = workflow_model(await work_item_workflow(session, item))
    session.add(_read(record, name, item.tracker_key))
    if name == PROPOSE_ITEM_ACTION:
        proposed = await _item_action(session, record, project, item, workflow, arguments)
    elif name == PROPOSE_COMMENT:
        proposed = await _comment(session, record, project, item, arguments)
    else:
        proposed = await _save(session, record, project, item, workflow, arguments)
    if isinstance(proposed, str):
        return proposed
    marked = carry_mark(record, proposed)
    session.add(proposed)
    await session.flush()
    await journal(
        session,
        record,
        "action.proposed",
        {
            "action_id": proposed.id,
            "need": NEED,
            "operation": proposed.operation,
            "summary": proposed.summary,
            **marked,
        },
    )
    return (
        f"Action `{proposed.id}` is proposed and awaits the person's confirmation: {proposed.summary}. "
        "NOTHING was done. Tell the person what you propose and that they confirm or refuse it in the "
        "console; do not call the tool again for the same request."
    )


def _action(
    record: AgentSessionRecord,
    project: Project,
    item: WorkItem,
    operation: str,
    arguments: dict[str, Any],
    summary: str,
    **target: Any,
) -> ConversationAction:
    return ConversationAction(
        org_id=record.org_id,
        conversation_id=record.id,
        user_id=record.user_id or "",
        need=NEED,
        operation=operation,
        arguments=arguments,
        summary=summary if len(summary) <= 300 else summary[:299] + "...",
        target={
            "project_id": project.id,
            "project": project.slug,
            "work_item_id": item.id,
            "work_item_key": item.tracker_key,
            **target,
        },
    )


async def _item_action(
    session: AsyncSession,
    record: AgentSessionRecord,
    project: Project,
    item: WorkItem,
    workflow: Workflow,
    arguments: dict[str, Any],
) -> ConversationAction | str:
    action, stage = arguments.get("action"), arguments.get("stage")
    if action not in ACTIONS:
        return f"not proposed: `action` is one of {', '.join(ACTIONS)}"
    if stage is not None and not isinstance(stage, str):
        return "not proposed: `stage` is a step's name"
    if (why := _inapplicable(workflow, item, action, stage)) is not None:
        return f"not proposed: {why}. Nothing was proposed."
    shown = {"work_item": item.tracker_key, "action": action, **({"stage": stage} if stage else {})}
    return _action(
        record, project, item, ITEM_ACTION, shown, _wording(workflow, item, action), state=item.state
    )


async def _comment(
    session: AsyncSession,
    record: AgentSessionRecord,
    project: Project,
    item: WorkItem,
    arguments: dict[str, Any],
) -> ConversationAction | str:
    markdown = arguments.get("markdown")
    if not isinstance(markdown, str):
        return f"not proposed: give the `markdown` to post, {COMMENT_MAX} characters at most"
    try:
        kind, adapter = await outside_tracker(session, project, item)
    except ApiError as refused:
        return f"not proposed: {refused.detail}. Nothing was proposed."
    outside = adapter is not None
    if (why := refusal_of_text(markdown, outside=outside)) is not None:
        return f"not proposed: {why}. Nothing was proposed."
    if outside and is_marked(item):
        return f"not proposed: {restricted_refusal(item)}. Nothing was proposed."
    if outside and is_tainted(record):
        return (
            "not proposed: this comment would leave the platform and the discussion already read "
            "restricted content (ADR 0253). Nothing was proposed."
        )
    return _action(
        record,
        project,
        item,
        COMMENT,
        {"work_item": item.tracker_key, "markdown": markdown},
        f"Comment on {item.tracker_key}",
        tracker=kind,
    )


async def _save(
    session: AsyncSession,
    record: AgentSessionRecord,
    project: Project,
    item: WorkItem,
    workflow: Workflow,
    arguments: dict[str, Any],
) -> ConversationAction | str:
    title, markdown = arguments.get("title"), arguments.get("markdown")
    if not isinstance(title, str) or not title.strip() or len(title) > TITLE_MAX:
        return f"not proposed: give a `title` of 1 to {TITLE_MAX} characters"
    if not isinstance(markdown, str) or not markdown.strip() or len(markdown) > MARKDOWN_MAX:
        return f"not proposed: give the `markdown` to save, {MARKDOWN_MAX} characters at most"
    path, _ = await _how_to_save(session, workflow, item, title)
    where = "as a file its workflow can read" if path == "handed_file" else "as a note"
    return _action(
        record,
        project,
        item,
        SAVE,
        {"work_item": item.tracker_key, "title": title.strip(), "markdown": markdown},
        f"Save “{title.strip()}” to {item.tracker_key} {where}",
        path=path,
    )


def _changed(detail: str) -> ApiError:
    return conflict(
        f"{detail}: nothing was done, the assistant must propose it again",
        extra={"code": "item_state_changed"},
    )


async def confirm(
    session: AsyncSession,
    record: AgentSessionRecord,
    action: ConversationAction,
    principal: Principal,
    edits: ConversationActionConfirmation | None = None,
) -> ConversationAction:
    """Does what was proposed, as `principal`: the conversation's owner confirming in their own request.
    The caller checked the owner, the person session and the audience; the state of the action. `edits` is
    what the person changed on a work item's form (S63-61) or a skill's owner (S109-11); the other
    proposals have no form."""
    if action.operation == WORK_ITEM_OPERATION:
        from .conversation_work_items import confirm as confirm_work_item

        return await confirm_work_item(
            session,
            record,
            action,
            principal,
            title=edits.title if edits else None,
            fields=edits.fields if edits else None,
        )
    from .conversation_project_proposals import OPERATIONS as PROJECT_OPERATIONS
    from .conversation_skill_proposals import OPERATIONS as SKILL_OPERATIONS

    if action.operation in SKILL_OPERATIONS:  # S109-11: its one edit is whose the skill is
        from .conversation_skill_proposals import confirm as confirm_skill

        return await confirm_skill(session, record, action, principal, edits)
    if edits is not None:
        raise conflict("this proposal has no form to edit: nothing was done", extra={"code": "no_form"})
    if action.operation in PROJECT_OPERATIONS:
        from .conversation_project_proposals import confirm as confirm_project

        return await confirm_project(session, record, action, principal)
    from .conversation_applications import OPERATIONS as APPLICATION_OPERATIONS

    if action.operation in APPLICATION_OPERATIONS:
        from .conversation_applications import confirm as confirm_application

        return await confirm_application(session, record, action, principal)
    target = action.target or {}
    item = await session.get(WorkItem, str(target.get("work_item_id") or ""))
    project, org_slug = (
        await _person_may(session, principal, record, item) if item is not None else (None, "")
    )
    if item is None or project is None or project.org_id != record.org_id:
        if item is not None and principal.can(Permission.PROJECT_READ, org_slug, str(target.get("project"))):
            raise ApiError(
                http.HTTP_403_FORBIDDEN,
                "Forbidden",
                f"you may not control {target.get('work_item_key')} (it needs the developer role in its "
                "project, or above): nothing was done",
                extra={"code": "item_forbidden"},
            )
        raise conflict(
            "the work item is no longer there for you: nothing was done", extra={"code": "item_not_found"}
        )
    workflow = workflow_model(await work_item_workflow(session, item))
    arguments = dict(action.arguments)
    reason = f"asked in the discussion {record.id}"
    if action.operation == ITEM_ACTION:
        kind = str(arguments["action"])
        if item.state != target.get("state"):
            raise _changed(f"{item.tracker_key} moved from step {target.get('state')} to {item.state}")
        if (why := _inapplicable(workflow, item, kind, arguments.get("stage"))) is not None:
            raise _changed(why)
        try:
            if kind == "rerun_stage":
                await rerun_stage(session, principal, project, item, reason)
            else:
                await apply_control(session, principal, project, item, org_slug, kind, reason, "assistant")  # type: ignore[arg-type]
        except InterpreterNotRunningError as gone:
            raise conflict(
                f"the interpreter of {item.tracker_key} is not running, so nothing received `{kind}`: "
                "nothing was done",
                extra={"code": "interpreter_not_running"},
            ) from gone
        result: dict[str, Any] = {
            "work_item": item.tracker_key,
            "action": kind,
            "step": _step(workflow, item),
        }
    elif action.operation == COMMENT:
        # The action's id: confirmed again after an answer in doubt, it posts once (S63-83c).
        posted = await post_comment(
            session, principal, project, item, str(arguments["markdown"]), key=action.id
        )
        result = {"work_item": item.tracker_key, "tracker": posted.tracker, "url": posted.url}
    else:
        result = await _save_now(session, record, principal, project, item, workflow, arguments)
    now = utcnow()
    action.confirmed_by, action.confirmed_at = principal.user_id, now
    action.status, action.executed_at, action.result = "executed", now, result
    session.add(_read(record, f"{action.operation}.confirm", item.tracker_key))
    await journal(
        session,
        record,
        "action.confirmed",
        {"action_id": action.id, "status": action.status, "need": NEED, "work_item": item.tracker_key},
    )
    await audit(
        session,
        principal,
        "assistant.platform.confirm",
        org_id=record.org_id,
        target_type="conversation_action",
        target_id=action.id,
        conversation=record.id,
        operation=action.operation,
        work_item=item.id,
    )
    record.messages = [
        *(record.messages or []),
        {
            "role": "system",
            "content": f"The person confirmed the action `{action.id}` ({action.summary}): it was done.",
        },
    ]
    await session.flush()
    return action


async def _save_now(
    session: AsyncSession,
    record: AgentSessionRecord,
    principal: Principal,
    project: Project,
    item: WorkItem,
    workflow: Workflow,
    arguments: dict[str, Any],
) -> dict[str, Any]:
    title, data = str(arguments["title"]), str(arguments["markdown"]).encode()
    path, name = await _how_to_save(session, workflow, item, title)
    if path == "handed_file":
        (row,) = await hand_files(
            session, object_store(), principal, project, item, workflow, [HandedFile(name, data)]
        )
    else:
        row = await record_note(
            session,
            object_store(),
            org_id=project.org_id,
            item=item,
            conversation_id=record.id,
            name=name,
            data=data,
        )
        await audit(
            session,
            principal,
            "work_item.note.saved",
            org_id=project.org_id,
            target_type="work_item",
            target_id=item.id,
            name=row.name,
            version=row.version,
            digest=row.digest,
            conversation=record.id,
        )
    base = await org_base_url_of_id(session, project.org_id)
    return {
        "work_item": item.tracker_key,
        "path": path,
        "artifact": row.name,
        "version": row.version,
        "url": f"{base.rstrip('/')}/p/{project.slug}/items/{item.id}",
    }
