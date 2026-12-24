# SPDX-License-Identifier: Apache-2.0
"""A discussion proposes a work item in any project's workflow (S63-61, ADR 0158 amended, ADR 0235).

`propose_work_item(project, workflow, title, fields)` is a proposal, like every tool that acts. Calling it
executes NOTHING: it stores a `ConversationAction` of kind `launch` with the reserved need `tranibor` (no new
kind, ADR 0168), `proposed`, the arguments as the model gave them, a summary built here and, in `target`,
the project, the workflow and a `form`: the fields of the workflow's `metadata.inputs` (name, type, whether
required, its default, the value the model filled), which the person edits before the one gesture that
confirms it. The restricted knowledge bases given to the assistant and those the discussion READ go in
`target.restricted_knowledge`: not those its person could have read, which for an administrator is every one.

It is offered when ALL of these hold, read from the person's own rights at each turn:

- the organisation's switch `start_workflows` is `person` (`bound` keeps only the bound launches, ADR 0158);
- the person holds `item:control` on at least one project of the organisation (the right the console's
  "New work item" button needs);
- that project has an active workflow that has not hidden itself with `metadata.requestable: false`.

Confirming (`confirm`, person session only: `decision_session` refuses a token) reads all of it again from the
confirming person's own request, and any change answers 409 or 403 and creates nothing: the right on the
project (403 `item_forbidden`), the switch (409 `start_workflows_bound`), the workflow still active (409
`workflow_inactive`) and still requestable (409 `workflow_not_requestable`), and the fields against
`metadata.inputs` (422, with their paths). The work item is then filed through the one creation path
(`tickets.create_work_item`), the person its reporter and initiator, and marked with the discussion's
restricted bases (ADR 0114: what a discussion read in a restricted base stays restricted, so what it
starts is read only by those who read that base; a base it was offered and never read marks nothing). The
result records the work item's id and key, for the discussion to follow what it started.

Each call writes a line of the reads journal (ADR 0133 point 6): the need `tranibor`, the operation
`propose_work_item`.
"""

from __future__ import annotations

import json
from typing import Any, Final

import jsonschema
from fastapi import status as http
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_contracts import Workflow
from tranibor_core import parse_workflow, utcnow
from tranibor_core.domain import TRACKER_FIELD
from tranibor_core.prompt_loop import LoopTool
from tranibor_core.restricted import SOURCE_PREFIX
from tranibor_core.start_workflows import StartWorkflows

from ..audit import record as audit
from ..db.models import (
    AgentSessionRecord,
    ConversationAction,
    KnowledgeBase,
    Organization,
    Project,
    WorkflowDef,
    WorkItem,
)
from ..errors import ApiError, conflict
from ..rbac import Permission, Principal
from ..schemas.tickets import WorkItemCreate
from ..tenant_host import org_base_url_of_id
from .action_preview import humanise
from .agent_sessions import journal
from .conversation_follow import start_following
from .conversation_launches import person_of
from .conversation_web import carry_mark, restricted_bases_read
from .definitions import active_workflow_named, workflow_model
from .routing import refuse_reserved_fields, validate_fields, with_defaults
from .start_workflows import can_propose_generic, start_workflows_of_org

#: The reserved need of the platform's own proposals (the same as `conversation_platform.NEED`).
NEED: Final = "tranibor"
PROPOSE_WORK_ITEM: Final = "propose_work_item"
#: What the action stores as its operation.
OPERATION: Final = "create_work_item"
TITLE_MAX = 500
#: The (project, workflow) pairs the tool's description lists, so a long catalogue does not fill the prompt.
CATALOGUE_MAX = 30
_FIELDS_SHOWN = 12


async def _requestable(
    session: AsyncSession, person: Principal, org: Organization
) -> list[tuple[Project, Workflow]]:
    """The (project, active requestable workflow) pairs the person may start (`item:control`)."""
    projects = [
        p
        for p in (
            await session.execute(
                select(Project)
                .where(Project.org_id == org.id, Project.status != "archived")
                .order_by(Project.slug)
            )
        ).scalars()
        if person.can(Permission.ITEM_CONTROL, org.slug, p.slug)
    ]
    if not projects:
        return []
    by_project = {p.id: p for p in projects}
    rows = await session.execute(
        select(WorkflowDef)
        .where(WorkflowDef.project_id.in_(by_project), WorkflowDef.is_active.is_(True))
        .order_by(WorkflowDef.project_id, WorkflowDef.name)
    )
    found: list[tuple[Project, Workflow]] = []
    for row in rows.scalars():
        workflow = workflow_model(row)
        if workflow.metadata.is_requestable:
            found.append((by_project[row.project_id], workflow))
    return sorted(found, key=lambda pair: (pair[0].slug, pair[1].metadata.name))


def _inputs_line(schema: dict[str, Any] | None) -> str:
    properties = (schema or {}).get("properties") or {}
    if not properties:
        return "no field"
    required = set((schema or {}).get("required") or [])
    names = [f"{name}{'*' if name in required else ''}" for name in list(properties)[:_FIELDS_SHOWN]]
    more = len(properties) - len(names)
    return ", ".join(names) + (f", +{more} more" if more > 0 else "")


def _catalogue(pairs: list[tuple[Project, Workflow]]) -> str:
    lines = [
        f"- project `{p.slug}`, workflow `{w.metadata.name}`"
        + (f" ({w.metadata.description.strip()[:100]})" if w.metadata.description else "")
        + f": fields {_inputs_line(w.metadata.inputs)}"
        for p, w in pairs[:CATALOGUE_MAX]
    ]
    if len(pairs) > CATALOGUE_MAX:
        lines.append(f"- and {len(pairs) - CATALOGUE_MAX} more: ask the person which one they mean")
    return "\n".join(lines)


async def offered(session: AsyncSession, record: AgentSessionRecord) -> dict[str, LoopTool]:
    """`propose_work_item`, to a person's conversation with an installation, when the three conditions of the
    module's docstring hold; nothing otherwise."""
    if record.kind != "conversation" or not record.installation_id or not record.user_id:
        return {}
    if await start_workflows_of_org(session, record.org_id) != "person":
        return {}
    organisation = await session.get(Organization, record.org_id)
    person = await person_of(session, record)
    if organisation is None or person is None:
        return {}
    pairs = await _requestable(session, person, organisation)
    if not pairs:
        return {}
    return {
        PROPOSE_WORK_ITEM: LoopTool(
            PROPOSE_WORK_ITEM,
            "Propose to create a work item in a project's workflow, with its fields filled from what the "
            "person said. Calling it does NOT create anything: the person reads the form, edits it and "
            "confirms or refuses it in the console. Use it only when the person asked for the work. A field "
            "marked * is required; leave out a field you do not know rather than invent it, the person "
            "fills it in. What can be started:\n" + _catalogue(pairs),
            {
                "type": "object",
                "properties": {
                    "project": {"type": "string", "minLength": 1, "maxLength": 64, "description": "A slug."},
                    "workflow": {"type": "string", "minLength": 1, "maxLength": 64},
                    "title": {"type": "string", "minLength": 1, "maxLength": TITLE_MAX},
                    "fields": {
                        "type": "object",
                        "description": "The work item's fields, as the workflow's inputs name them.",
                    },
                },
                "required": ["project", "workflow", "title"],
                "additionalProperties": False,
            },
        )
    }


def _form(workflow: Workflow, values: dict[str, Any]) -> dict[str, Any]:
    """The form the card shows: one entry per field the workflow declares, in its order, with what the model
    filled (`value`) and what the workflow defaults to; the person edits `value`."""
    schema = workflow.metadata.inputs or {}
    required = set(schema.get("required") or [])
    entries: list[dict[str, Any]] = []
    for name, declared in (schema.get("properties") or {}).items():
        spec = declared if isinstance(declared, dict) else {}
        entry: dict[str, Any] = {
            "name": name,
            "type": spec.get("type", "string"),
            "required": name in required,
            "value": values.get(name, spec.get("default")),
        }
        for key in ("title", "description", "enum", "format", "default"):
            if key in spec:
                entry[key] = spec[key]
        entries.append(entry)
    return {"title_max": TITLE_MAX, "fields": entries}


def _declared_names(row: WorkflowDef) -> list[str]:
    """The workflow's fields in the order its author wrote them. Only the YAML keeps it: the stored document
    and the proposal's arguments are `jsonb`, which sorts keys by length."""
    written, _ = parse_workflow(row.yaml, strict=False, stored=True)
    return list((written.metadata.inputs or {}).get("properties") or {})


def _in_words(schema: dict[str, Any] | None, values: dict[str, Any], order: list[str]) -> list[str]:
    """The fields as a person reads them in the ticket, each under its name and in `order`: the body is what
    an external tracker shows, and a JSON block showed a paragraph as one line full of `\\n`."""
    declared = (schema or {}).get("properties") or {}
    said: list[str] = []
    for name in [*(n for n in order if n in values), *(n for n in values if n not in order)]:
        value = values[name]
        if value is None or value == "":
            continue
        spec = declared.get(name)
        label = str((spec.get("title") if isinstance(spec, dict) else None) or humanise(name))
        text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
        said.append(f"**{label}**\n\n{text.strip()}")
    return said


def _problems(schema: dict[str, Any] | None, fields: dict[str, Any], workflow: str) -> list[str]:
    """What is wrong with the fields the model gave, leaving out the required ones it did not fill: the person
    fills those in on the form, and the confirmation checks them."""
    if schema is None:
        return [f"workflow `{workflow}` declares no field"] if fields else []
    kept = {k: v for k, v in fields.items() if k != TRACKER_FIELD}
    return [
        f"{'/'.join(map(str, e.path)) or 'fields'}: {e.message}"
        for e in sorted(jsonschema.Draft202012Validator(schema).iter_errors(kept), key=lambda e: list(e.path))
        if e.validator != "required"
    ][:5]


async def _restricted_assigned(session: AsyncSession, record: AgentSessionRecord) -> dict[str, str]:
    """`{slug: name}` of the restricted bases given to this assistant, its own and the bound ones its person
    reads: they mark what it proposes even unread, since what it remembers may come from them."""
    from .conversation_knowledge import assigned_bases

    return {b.slug: b.name for b in await assigned_bases(session, record) if b.restricted}


async def _restricted_served(session: AsyncSession, record: AgentSessionRecord) -> dict[str, str]:
    """`{slug: name}` of the restricted bases this discussion was served content of, by a knowledge tool or
    through a work item they mark (the one it is about included: its card is in every turn). Everything it
    proposes inherits them (ADR 0114), with the assistant's own. A base it could read and did not is not one
    of them: the house assistant reaches every base its person reads, so an administrator's every request was
    "Restricted"."""
    from .conversation_knowledge import installation_bases

    read = restricted_bases_read(record)
    if read is None:
        # Something restricted was read before the bases were recorded: which one is unknown, so all.
        return {b.slug: b.name for b in await installation_bases(session, record) if b.restricted}
    slugs = set(read)
    if record.scope_kind == "work_item" and record.scope_ref:
        about = await session.get(WorkItem, record.scope_ref)
        slugs |= set(about.restricted_knowledge or []) if about is not None else set()
    assigned = await _restricted_assigned(session, record)
    slugs -= set(assigned)
    if not slugs:
        return assigned
    rows = await session.execute(
        select(KnowledgeBase.slug, KnowledgeBase.name).where(
            KnowledgeBase.org_id == record.org_id, KnowledgeBase.slug.in_(slugs)
        )
    )
    # A base deleted since keeps its mark, under its slug; a secret connector's entry is said by its name.
    named = {slug: slug.removeprefix(SOURCE_PREFIX) for slug in slugs}
    return {**assigned, **named, **{row.slug: row.name for row in rows}}


async def call(session: AsyncSession, record: AgentSessionRecord, arguments: dict[str, Any]) -> str:
    """The agent called `propose_work_item`; what it reads back. Nothing is created."""
    # No journal line here: `call_extra` books the call (ledger, `tool.called`, one journal line).
    slug, name, title = arguments.get("project"), arguments.get("workflow"), arguments.get("title")
    given = arguments.get("fields", {})
    if not all(isinstance(v, str) and v.strip() for v in (slug, name)):
        return "not proposed: `project` and `workflow` are names; they are listed in this tool's description"
    if not isinstance(title, str) or not title.strip() or len(title) > TITLE_MAX:
        return f"not proposed: give a `title` of 1 to {TITLE_MAX} characters"
    if not isinstance(given, dict):
        return "not proposed: `fields` must be an object"
    organisation = await session.get(Organization, record.org_id)
    person = await person_of(session, record)
    if organisation is None or person is None:
        return "not proposed: the person is no longer a member. Nothing was proposed."
    if await start_workflows_of_org(session, record.org_id) != "person":
        return (
            "not proposed: this organisation starts work only through the launches its administrators bound"
        )
    project = (
        await session.execute(
            select(Project).where(Project.org_id == organisation.id, Project.slug == str(slug).strip())
        )
    ).scalar_one_or_none()
    if (
        project is None
        or project.status == "archived"
        or not person.can(Permission.ITEM_CONTROL, organisation.slug, project.slug)
    ):
        # The same words for a project that does not exist and one the person may not start work in.
        return (
            f"not proposed: no project `{slug}` where the person may start work (it needs the developer "
            "role there, or above). Tell them so; nothing was proposed."
        )
    row = await active_workflow_named(session, project.id, str(name).strip())
    workflow = workflow_model(row) if row is not None else None
    if workflow is None or not can_propose_generic("person", workflow.metadata):
        return (
            f"not proposed: the project `{project.slug}` has no workflow `{name}` that can be proposed. "
            "Nothing was proposed."
        )
    try:
        refuse_reserved_fields(given)
    except ApiError as refused:
        return f"not proposed: {refused.detail}"
    given = with_defaults(workflow.metadata.inputs, given)
    if problems := _problems(workflow.metadata.inputs, given, workflow.metadata.name):
        return (
            "not proposed: the fields do not match the workflow's inputs: " + "; ".join(problems) + ". "
            "Nothing was proposed; call the tool again with fields that match."
        )
    served = await _restricted_served(session, record)
    summary = f"Create the work item “{title.strip()}” in {project.slug} ({workflow.metadata.name})"
    action = ConversationAction(
        org_id=record.org_id,
        conversation_id=record.id,
        user_id=record.user_id or "",
        need=NEED,
        operation=OPERATION,
        kind="launch",
        arguments={"title": title.strip(), "fields": dict(given)},
        summary=summary if len(summary) <= 300 else summary[:299] + "...",
        target={
            "project_id": project.id,
            "project": project.slug,
            "project_name": project.name,
            "workflow": workflow.metadata.name,
            "form": _form(workflow, dict(given)),
            "restricted_knowledge": sorted(served),
            #: What the card says the work item may contain, in the bases' own names (S63-63).
            "restricted_names": [served[slug] for slug in sorted(served)],
        },
    )
    marked = carry_mark(record, action)
    session.add(action)
    await session.flush()
    await journal(
        session,
        record,
        "action.proposed",
        {"action_id": action.id, "need": NEED, "operation": OPERATION, "summary": action.summary, **marked},
    )
    return (
        f"Action `{action.id}` is proposed and awaits the person's confirmation: {action.summary}. NOTHING "
        "was created. Tell the person what you propose, that they can edit the form, and that they confirm "
        "or refuse it in the console; do not call the tool again for the same request."
    )


def _refused(detail: str, code: str) -> ApiError:
    return conflict(f"{detail}: nothing was created", extra={"code": code})


async def confirm(
    session: AsyncSession,
    record: AgentSessionRecord,
    action: ConversationAction,
    principal: Principal,
    *,
    title: str | None = None,
    fields: dict[str, Any] | None = None,
) -> ConversationAction:
    """Files the work item as `principal`, the conversation's owner confirming in their own request; `title`
    and `fields` are what they edited on the form (`fields` replaces the proposed ones whole)."""
    from .tickets import create_work_item

    target = action.target or {}
    organisation = await session.get(Organization, record.org_id)
    project = await session.get(Project, str(target.get("project_id") or ""))
    if organisation is None or project is None or project.org_id != record.org_id:
        raise _refused("the project is no longer there", "project_not_found")
    if not principal.can(Permission.ITEM_CONTROL, organisation.slug, project.slug):
        raise ApiError(
            http.HTTP_403_FORBIDDEN,
            "Forbidden",
            f"you may not create work items in `{project.slug}` (it needs the developer role there, or "
            "above): nothing was created",
            extra={"code": "item_forbidden"},
        )
    switch: StartWorkflows = await start_workflows_of_org(session, record.org_id)
    if switch != "person":
        raise _refused(
            "this organisation now starts work only through its bound launches", "start_workflows_bound"
        )
    name = str(target.get("workflow") or "")
    row = await active_workflow_named(session, project.id, name)
    if row is None:
        raise _refused(f"the workflow `{name}` is no longer active in `{project.slug}`", "workflow_inactive")
    workflow = workflow_model(row)
    if not can_propose_generic(switch, workflow.metadata):
        raise _refused(f"the workflow `{name}` can no longer be proposed", "workflow_not_requestable")
    arguments = dict(action.arguments)
    chosen = str(title if title is not None else arguments.get("title") or "").strip()
    values = dict(fields if fields is not None else arguments.get("fields") or {})
    if not chosen or len(chosen) > TITLE_MAX:
        raise ApiError(
            http.HTTP_422_UNPROCESSABLE_ENTITY,
            "Unprocessable",
            f"give a title of 1 to {TITLE_MAX} characters: nothing was created",
            extra={"code": "title_invalid"},
        )
    refuse_reserved_fields(values)
    values = with_defaults(workflow.metadata.inputs, values)
    validate_fields(workflow.metadata.inputs, values, workflow.metadata.name)
    # What was read after the proposal is not in it: the mark its card announced, and the assistant's own.
    assigned = await _restricted_assigned(session, record)
    marks = sorted({*(target.get("restricted_knowledge") or []), *assigned})
    said = f"Proposed in the discussion {record.id}, confirmed by {principal.email}."
    body = "\n\n".join([*_in_words(workflow.metadata.inputs, values, _declared_names(row)), said])
    item = await create_work_item(
        session,
        principal,
        project,
        WorkItemCreate(title=chosen, body=body, workflow=workflow.metadata.name, fields=values),
        canal="assistant",
        restricted_knowledge=marks,
    )
    now = utcnow()
    await start_following(session, record, item)
    action.arguments = {"title": chosen, "fields": values}
    action.confirmed_by, action.confirmed_at = principal.user_id, now
    action.status, action.executed_at = "executed", now
    base = await org_base_url_of_id(session, record.org_id)
    action.result = {
        "work_item_id": item.id,
        "work_item_key": item.tracker_key,
        "project": project.slug,
        "workflow": workflow.metadata.name,
        "url": f"{base.rstrip('/')}/p/{project.slug}/items/{item.id}",
    }
    await journal(
        session,
        record,
        "action.confirmed",
        {
            "action_id": action.id,
            "status": action.status,
            "need": NEED,
            "work_item": item.tracker_key,
            "project": project.slug,
        },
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
        project=project.slug,
        workflow=workflow.metadata.name,
        work_item=item.id,
        restricted=bool(marks),
    )
    record.messages = [
        *(record.messages or []),
        {
            "role": "system",
            "content": f"The person confirmed the action `{action.id}` ({action.summary}): the work item "
            f"{item.tracker_key} was created in `{project.slug}`.",
        },
    ]
    await session.flush()
    return action
