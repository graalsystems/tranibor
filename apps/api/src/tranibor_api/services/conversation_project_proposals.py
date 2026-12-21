# SPDX-License-Identifier: Apache-2.0
"""A discussion proposes a new project and the copy of a workflow (ADR 0158 amended, ADR 0235).

`propose_project(name, slug?, repositories?, primary?)` and `propose_workflow_copy(source_project,
source_workflow, target_project, target_name?, changes_summary?)` are proposals, like every tool that acts:
calling one executes NOTHING. It stores a `ConversationAction` of kind `write` with the reserved need
`tranibor` (no new kind, ADR 0168), `proposed`, the arguments as the model gave them (checked here) and a
summary built here, never by the model. The person confirms or refuses it with one gesture in the console.

What is offered, read from the person's own rights at each turn:

- `propose_project` when they hold `project:create` in the organisation (its administrators);
- `propose_workflow_copy` when they hold `workflow:write` on at least one project of the organisation, or
  `project:create` (a project proposed in the same discussion has no workflow yet, and receives one).

Confirming reads everything again from the confirming person's own request and creates nothing when it no
longer holds:

- the project is created by `project_creation.create_project_as`, the very code of `POST /orgs/{org}/projects`
  (the right, the reserved slugs, the gesture check, the draft status, the owner's membership): the first
  repository is `delivery.repo`, the others `delivery.repositories`, each named after its URL's last segment;
- the workflow is copied by `publish_workflow(create_only=True)`, the very code of `PUT
  /projects/{id}/workflows/{name}`: the source YAML as it is NOW (renamed when `target_name` differs), a new
  workflow in the target, never a new version of an existing one. A copy proposed for a project that a
  card of the same discussion creates can only be confirmed after that one: before, 409 `project_not_found`.

A replayed confirmation does not do it twice: an executed action answers 409 before reaching here
(`conversation_actions.confirm`, ADR 0008), and the project's slug and the workflow's name are unique.
"""

from __future__ import annotations

import re
from typing import Any, Final

import yaml
from fastapi import status as http
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_contracts import ProjectConfig
from tranibor_contracts.delivery import name_of_url
from tranibor_core import utcnow
from tranibor_core.prompt_loop import LoopTool

from ..audit import record as audit
from ..db.models import AgentSessionRecord, ConversationAction, Organization, Project, WorkflowDef
from ..errors import ApiError, conflict
from ..rbac import Permission, Principal
from ..schemas import ProjectCreate
from ..tenant_host import org_base_url_of_id
from .agent_sessions import journal
from .conversation_launches import person_of
from .conversation_web import carry_mark
from .definitions import active_workflow_named, publish_workflow
from .project_creation import create_project_as
from .spaces import is_reserved_slug, listed

NEED: Final = "tranibor"
PROPOSE_PROJECT: Final = "propose_project"
PROPOSE_WORKFLOW_COPY: Final = "propose_workflow_copy"
#: What the actions store as their operation (`action_preview`, `conversation_platform.confirm`).
CREATE_PROJECT: Final = "create_project"
COPY_WORKFLOW: Final = "copy_workflow"
OPERATIONS: Final = frozenset({CREATE_PROJECT, COPY_WORKFLOW})
TOOLS: Final = frozenset({PROPOSE_PROJECT, PROPOSE_WORKFLOW_COPY})
NAME_MAX = 200
REPOSITORIES_MAX = 10
#: The same bound, under the neutral name the MCP door speaks (ADR 0181: a door names no trade).
SOURCES_MAX = REPOSITORIES_MAX
URL_MAX = 300
SUMMARY_MAX = 500
_SLUG = re.compile(r"^[a-z0-9][a-z0-9-]{0,62}$")
_NOT_PROPOSED = "not proposed: "


def slug_of(name: str) -> str:
    """`Tranibor Agents` -> `tranibor-agents`: the slug a project gets from its name when none is given."""
    return re.sub(r"-{2,}", "-", re.sub(r"[^a-z0-9]+", "-", name.lower())).strip("-")[:63].strip("-")


async def _may_write_a_workflow(session: AsyncSession, person: Principal, org: Organization) -> bool:
    """A team's project: the person's own space, where they publish what they like (ADR 0348 §4), is no
    target of a proposal."""
    if person.can(Permission.PROJECT_CREATE, org.slug):
        return True
    slugs = (
        await session.execute(
            select(Project.slug).where(Project.org_id == org.id, Project.status != "archived", listed())
        )
    ).scalars()
    return any(person.can(Permission.WORKFLOW_WRITE, org.slug, slug) for slug in slugs)


async def offered(session: AsyncSession, record: AgentSessionRecord) -> dict[str, LoopTool]:
    """`propose_project` and `propose_workflow_copy`, to a person's conversation with an installation,
    when the rights of the module's docstring hold; nothing otherwise."""
    if record.kind != "conversation" or not record.installation_id or not record.user_id:
        return {}
    organisation = await session.get(Organization, record.org_id)
    person = await person_of(session, record)
    if organisation is None or person is None:
        return {}
    tools: dict[str, LoopTool] = {}
    if person.can(Permission.PROJECT_CREATE, organisation.slug):
        tools[PROPOSE_PROJECT] = LoopTool(
            PROPOSE_PROJECT,
            "Propose to create a project, with its repositories (one or several: the first, or `primary`, is "
            "the project's main repository). Calling it does NOT create anything: the person reads the card "
            "and confirms or refuses it in the console. Use it only when the person asked for the project. "
            "Look for an existing project first (`platform_list_projects` with `query`).",
            {
                "type": "object",
                "properties": {
                    "name": {"type": "string", "minLength": 1, "maxLength": NAME_MAX},
                    "slug": {
                        "type": "string",
                        "maxLength": 63,
                        "description": "Lowercase letters, digits, dashes; from the name when absent.",
                    },
                    "repositories": {
                        "type": "array",
                        "maxItems": REPOSITORIES_MAX,
                        "items": {"type": "string", "minLength": 1, "maxLength": URL_MAX},
                        "description": "Repository URLs, e.g. https://github.com/acme/app.",
                    },
                    "primary": {
                        "type": "string",
                        "maxLength": URL_MAX,
                        "description": "The main repository's URL, one of `repositories`; else the first.",
                    },
                },
                "required": ["name"],
                "additionalProperties": False,
            },
        )
    if await _may_write_a_workflow(session, person, organisation):
        tools[PROPOSE_WORKFLOW_COPY] = LoopTool(
            PROPOSE_WORKFLOW_COPY,
            "Propose to copy a workflow of a project into another project (an existing one, or one that a "
            f"`{PROPOSE_PROJECT}` card of this discussion creates: the person confirms the project's card "
            "first). The copy is verbatim: it is a NEW workflow in the target, nothing existing is changed; "
            "say in `changes_summary` what the person should adjust afterwards. Calling it does NOT copy "
            "anything. Find the source with `platform_list_workflows` first.",
            {
                "type": "object",
                "properties": {
                    "source_project": {"type": "string", "minLength": 1, "maxLength": 130},
                    "source_workflow": {"type": "string", "minLength": 1, "maxLength": 64},
                    "target_project": {"type": "string", "minLength": 1, "maxLength": 130},
                    "target_name": {
                        "type": "string",
                        "maxLength": 63,
                        "description": "The copy's name; the source's own when absent.",
                    },
                    "changes_summary": {"type": "string", "maxLength": SUMMARY_MAX},
                },
                "required": ["source_project", "source_workflow", "target_project"],
                "additionalProperties": False,
            },
        )
    return tools


def _text(value: Any, limit: int) -> str | None:
    return value.strip() if isinstance(value, str) and value.strip() and len(value.strip()) <= limit else None


def _delivery(urls: list[str], primary: str) -> dict[str, Any]:
    """`delivery.repo` is the primary, `delivery.repositories` the others, each named after its URL."""
    others = [u for u in urls if u != primary]
    return {
        "repo": {"url": primary},
        "repositories": [{"name": name_of_url(u), "url": u} for u in others],
    }


def _config(slug: str, org: str, urls: list[str], primary: str | None) -> dict[str, Any]:
    config: dict[str, Any] = {"slug": slug, "org": org}
    if urls and primary is not None:
        config["delivery"] = _delivery(urls, primary)
    return config


def _same(a: str, b: str) -> bool:
    return (
        a.strip().removesuffix("/").removesuffix(".git").lower()
        == b.strip().removesuffix("/").removesuffix(".git").lower()
    )


async def _call_project(session: AsyncSession, record: AgentSessionRecord, arguments: dict[str, Any]) -> str:
    name = _text(arguments.get("name"), NAME_MAX)
    if name is None:
        return f"{_NOT_PROPOSED}give a `name` of 1 to {NAME_MAX} characters"
    given = arguments.get("repositories", [])
    if not isinstance(given, list) or len(given) > REPOSITORIES_MAX:
        return f"{_NOT_PROPOSED}`repositories` is a list of at most {REPOSITORIES_MAX} URLs"
    urls: list[str] = []
    for entry in given:
        url = _text(entry, URL_MAX)
        if url is None or " " in url:
            return f"{_NOT_PROPOSED}a repository is a URL, as https://github.com/acme/app"
        urls.append(url)
    primary: str | None = None
    if urls:
        wanted = arguments.get("primary")
        if wanted is None:
            primary = urls[0]
        else:
            primary = next((u for u in urls if isinstance(wanted, str) and _same(u, wanted)), None)
            if primary is None:
                return f"{_NOT_PROPOSED}`primary` must be one of `repositories`"
    elif arguments.get("primary") is not None:
        return f"{_NOT_PROPOSED}`primary` names one of `repositories`, which is empty"
    slug = _text(arguments.get("slug"), 63) or slug_of(name)
    if not _SLUG.match(slug) or is_reserved_slug(slug):
        return f"{_NOT_PROPOSED}`{slug}` is not a usable project slug (lowercase letters, digits and dashes)"
    organisation = await session.get(Organization, record.org_id)
    person = await person_of(session, record)
    if organisation is None or person is None:
        return f"{_NOT_PROPOSED}the person is no longer a member. Nothing was proposed."
    if not person.can(Permission.PROJECT_CREATE, organisation.slug):
        return f"{_NOT_PROPOSED}creating a project needs the org_admin role. Nothing was proposed."
    taken = (
        await session.execute(
            select(Project.id).where(Project.org_id == organisation.id, Project.slug == slug)
        )
    ).first()
    if taken is not None:
        return (
            f"{_NOT_PROPOSED}a project `{slug}` already exists. Nothing was proposed; ask for another slug."
        )
    try:
        ProjectConfig.model_validate(_config(slug, organisation.slug, urls, primary))
    except ValidationError as invalid:
        why = "; ".join(str(e["msg"]) for e in invalid.errors()[:3])
        return f"{_NOT_PROPOSED}the repositories are refused: {why}. Nothing was proposed."
    repositories = [{"name": name_of_url(u), "url": u, "primary": u == primary} for u in urls] if urls else []
    count = f" with {len(urls)} repositor{'y' if len(urls) == 1 else 'ies'}" if urls else ""
    action = ConversationAction(
        org_id=record.org_id,
        conversation_id=record.id,
        user_id=record.user_id or "",
        need=NEED,
        operation=CREATE_PROJECT,
        kind="write",
        arguments={"name": name, "slug": slug, "repositories": urls, "primary": primary},
        summary=f"Create the project “{name}” ({slug}){count}"[:300],
        target={"org": organisation.slug, "project": slug, "repositories": repositories},
    )
    return await _store(session, record, action)


async def _store(session: AsyncSession, record: AgentSessionRecord, action: ConversationAction) -> str:
    marked = carry_mark(record, action)
    session.add(action)
    await session.flush()
    await journal(
        session,
        record,
        "action.proposed",
        {
            "action_id": action.id,
            "need": NEED,
            "operation": action.operation,
            "summary": action.summary,
            **marked,
        },
    )
    return (
        f"Action `{action.id}` is proposed and awaits the person's confirmation: {action.summary}. NOTHING "
        "was done. Tell the person what you propose and that they confirm or refuse it in the console; "
        "do not "
        "call the tool again for the same request."
    )


def _slug_of_reference(organisation: Organization, reference: str) -> str:
    """`org:slug` (as the readers name a project) or the bare slug."""
    prefix = f"{organisation.slug}:"
    return reference.removeprefix(prefix) if reference.startswith(prefix) else reference


async def _project_named(session: AsyncSession, org: Organization, reference: str) -> Project | None:
    return (
        await session.execute(
            select(Project).where(
                Project.org_id == org.id,
                Project.slug == _slug_of_reference(org, reference),
                Project.status != "archived",
                listed(),
            )
        )
    ).scalar_one_or_none()


async def _created_here(session: AsyncSession, record: AgentSessionRecord, slug: str) -> bool:
    """Does a card of this discussion create the project `slug` (proposed, or already confirmed)?"""
    rows = await session.execute(
        select(ConversationAction).where(
            ConversationAction.conversation_id == record.id,
            ConversationAction.operation == CREATE_PROJECT,
            ConversationAction.status.in_(("proposed", "executed")),
        )
    )
    return any((row.arguments or {}).get("slug") == slug for row in rows.scalars())


async def _call_copy(session: AsyncSession, record: AgentSessionRecord, arguments: dict[str, Any]) -> str:
    source_ref, workflow_name = (
        _text(arguments.get("source_project"), 130),
        _text(arguments.get("source_workflow"), 64),
    )
    target_ref = _text(arguments.get("target_project"), 130)
    if source_ref is None or workflow_name is None or target_ref is None:
        return f"{_NOT_PROPOSED}`source_project`, `source_workflow` and `target_project` are names"
    target_name = _text(arguments.get("target_name"), 63) or workflow_name
    if not _SLUG.match(target_name):
        return f"{_NOT_PROPOSED}`{target_name}` is not a usable workflow name (letters, digits, dashes)"
    changes = arguments.get("changes_summary")
    if changes is not None and _text(changes, SUMMARY_MAX) is None:
        return f"{_NOT_PROPOSED}`changes_summary` is a text of at most {SUMMARY_MAX} characters"
    organisation = await session.get(Organization, record.org_id)
    person = await person_of(session, record)
    if organisation is None or person is None:
        return f"{_NOT_PROPOSED}the person is no longer a member. Nothing was proposed."
    source = await _project_named(session, organisation, source_ref)
    if source is None or not person.can(Permission.PROJECT_READ, organisation.slug, source.slug):
        return f"{_NOT_PROPOSED}no project `{source_ref}` that the person may read. Nothing was proposed."
    row = await active_workflow_named(session, source.id, workflow_name)
    if row is None:
        names = (
            await session.execute(
                select(WorkflowDef.name)
                .where(WorkflowDef.project_id == source.id, WorkflowDef.is_active.is_(True))
                .order_by(WorkflowDef.name)
            )
        ).scalars()
        return (
            f"{_NOT_PROPOSED}`{source.slug}` has no workflow `{workflow_name}` (it has: "
            f"{', '.join(names) or 'none'}). Nothing was proposed."
        )
    target_slug = _slug_of_reference(organisation, target_ref)
    target = await _project_named(session, organisation, target_ref)
    pending = False
    if target is None:
        if person.can(Permission.PROJECT_CREATE, organisation.slug) and await _created_here(
            session, record, target_slug
        ):
            pending = True
        else:
            return (
                f"{_NOT_PROPOSED}no project `{target_ref}`. Propose creating it first (`{PROPOSE_PROJECT}`) "
                "if the person asked for it; nothing was proposed."
            )
    else:
        if not person.can(Permission.WORKFLOW_WRITE, organisation.slug, target.slug):
            return (
                f"{_NOT_PROPOSED}the person may not write workflows in `{target.slug}` (it needs the "
                "project's owner or an administrator). Tell them; nothing was proposed."
            )
        if await active_workflow_named(session, target.id, target_name) is not None:
            return (
                f"{_NOT_PROPOSED}`{target.slug}` already has a workflow `{target_name}`: the copy creates a "
                "new one, never a new version. Nothing was proposed; give another `target_name`."
            )
    summary = f"Copy the workflow “{row.name}” of {source.slug} into {target_slug}" + (
        f" as “{target_name}”" if target_name != row.name else ""
    )
    action = ConversationAction(
        org_id=record.org_id,
        conversation_id=record.id,
        user_id=record.user_id or "",
        need=NEED,
        operation=COPY_WORKFLOW,
        kind="write",
        arguments={
            "source_project": source.slug,
            "source_workflow": row.name,
            "target_project": target_slug,
            "target_name": target_name,
            "changes_summary": _text(changes, SUMMARY_MAX) if changes is not None else None,
        },
        summary=summary[:300],
        target={
            "org": organisation.slug,
            "project": target_slug,
            "source_version": row.version,
            "target_pending": pending,
        },
    )
    return await _store(session, record, action)


async def call(
    session: AsyncSession, record: AgentSessionRecord, name: str, arguments: dict[str, Any]
) -> str:
    """The agent called one of the two tools; what it reads back. Nothing is executed."""
    # No journal line here: `call_extra` books the call (ledger, `tool.called`, one journal line).
    if name == PROPOSE_PROJECT:
        return await _call_project(session, record, arguments)
    return await _call_copy(session, record, arguments)


def _forbidden(detail: str, code: str) -> ApiError:
    return ApiError(http.HTTP_403_FORBIDDEN, "Forbidden", detail, extra={"code": code})


def _finish(
    record: AgentSessionRecord, action: ConversationAction, principal: Principal, result: dict[str, Any]
) -> None:
    now = utcnow()
    action.confirmed_by, action.confirmed_at = principal.user_id, now
    action.status, action.executed_at, action.result = "executed", now, result


async def _booked(
    session: AsyncSession,
    record: AgentSessionRecord,
    action: ConversationAction,
    principal: Principal,
    told: str,
    **audited: Any,
) -> None:
    await journal(
        session,
        record,
        "action.confirmed",
        {"action_id": action.id, "status": action.status, "need": NEED, "operation": action.operation},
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
        **audited,
    )
    record.messages = [
        *(record.messages or []),
        {
            "role": "system",
            "content": f"The person confirmed the action `{action.id}` ({action.summary}): {told}",
        },
    ]
    await session.flush()


async def confirm(
    session: AsyncSession, record: AgentSessionRecord, action: ConversationAction, principal: Principal
) -> ConversationAction:
    """Does what was proposed as `principal`, the conversation's owner confirming in their own request."""
    organisation = await session.get(Organization, record.org_id)
    if organisation is None:
        raise conflict(
            "the organisation is no longer there: nothing was done", extra={"code": "org_not_found"}
        )
    if action.operation == CREATE_PROJECT:
        return await _confirm_project(session, record, action, principal, organisation)
    return await _confirm_copy(session, record, action, principal, organisation)


async def _confirm_project(
    session: AsyncSession,
    record: AgentSessionRecord,
    action: ConversationAction,
    principal: Principal,
    organisation: Organization,
) -> ConversationAction:
    if not principal.can(Permission.PROJECT_CREATE, organisation.slug):
        raise _forbidden(
            "creating a project needs the org_admin role: nothing was created", "project_forbidden"
        )
    arguments = dict(action.arguments)
    urls = [str(u) for u in arguments.get("repositories") or []]
    primary = arguments.get("primary")
    slug = str(arguments["slug"])
    try:
        config = ProjectConfig.model_validate(
            _config(slug, organisation.slug, urls, str(primary) if primary else None)
        )
    except ValidationError as invalid:  # a proposal stored by this module is valid: a defence, not a path
        raise conflict(
            f"the repositories are refused: {invalid.errors()[0]['msg']}: nothing was created",
            extra={"code": "repositories_refused"},
        ) from invalid
    dto = await create_project_as(
        session,
        principal,
        organisation.slug,
        ProjectCreate(slug=slug, name=str(arguments["name"]), config=config),
    )
    base = await org_base_url_of_id(session, record.org_id)
    _finish(
        record,
        action,
        principal,
        {
            "project": dto.slug,
            "project_id": dto.id,
            "name": dto.name,
            "repositories": len(urls),
            "url": f"{base.rstrip('/')}/p/{dto.slug}",
        },
    )
    await _booked(
        session,
        record,
        action,
        principal,
        f"the project `{dto.slug}` was created (as a draft).",
        project=dto.slug,
    )
    return action


def _renamed(source_yaml: str, name: str) -> str:
    """The workflow's YAML with `metadata.name` set to `name`; the text itself when it already has it."""
    document = yaml.safe_load(source_yaml)
    if not isinstance(document, dict) or not isinstance(document.get("metadata"), dict):
        return source_yaml
    if document["metadata"].get("name") == name:
        return source_yaml
    document["metadata"]["name"] = name
    return yaml.safe_dump(document, sort_keys=False, allow_unicode=True)


async def _confirm_copy(
    session: AsyncSession,
    record: AgentSessionRecord,
    action: ConversationAction,
    principal: Principal,
    organisation: Organization,
) -> ConversationAction:
    arguments = dict(action.arguments)
    target_slug, name = str(arguments["target_project"]), str(arguments["target_name"])
    target = await _project_named(session, organisation, target_slug)
    if target is None:
        raise conflict(
            f"the project `{target_slug}` does not exist yet: confirm the card that creates it first, then "
            "this one: nothing was copied",
            extra={"code": "project_not_found"},
        )
    if not principal.can(Permission.WORKFLOW_WRITE, organisation.slug, target.slug):
        raise _forbidden(
            f"you may not write workflows in `{target.slug}` (it needs the project's owner or an "
            "administrator): nothing was copied",
            "workflow_forbidden",
        )
    source = await _project_named(session, organisation, str(arguments["source_project"]))
    if source is None or not principal.can(Permission.PROJECT_READ, organisation.slug, source.slug):
        raise conflict(
            f"the project `{arguments['source_project']}` is no longer there for you: nothing was copied",
            extra={"code": "project_not_found"},
        )
    row = await active_workflow_named(session, source.id, str(arguments["source_workflow"]))
    if row is None:
        raise conflict(
            f"the workflow `{arguments['source_workflow']}` is no longer active in `{source.slug}`: "
            "nothing was copied",
            extra={"code": "workflow_inactive"},
        )
    published = await publish_workflow(
        session,
        principal,
        target,
        _renamed(row.yaml, name),
        source="platform",
        activate=True,
        expected_name=name,
        create_only=True,
    )
    base = await org_base_url_of_id(session, record.org_id)
    _finish(
        record,
        action,
        principal,
        {
            "project": target.slug,
            "workflow": published.name,
            "version": published.version,
            "copied_from": f"{source.slug}/{row.name}@{row.version}",
            "url": f"{base.rstrip('/')}/p/{target.slug}/workflow",
        },
    )
    await _booked(
        session,
        record,
        action,
        principal,
        f"the workflow `{published.name}` was created in `{target.slug}`.",
        project=target.slug,
        workflow=published.name,
    )
    return action
