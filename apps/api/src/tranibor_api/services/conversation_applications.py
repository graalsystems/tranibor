# SPDX-License-Identifier: Apache-2.0
"""A discussion proposes an application instead of an artifact (ADR 0309 §8, S97-10).

`propose_application(project, workflow, name, criteria, because, requirements)` is a proposal, like every tool
that acts: calling it starts NOTHING. It stores a `ConversationAction` of kind `launch` with the reserved need
`tranibor` (no new kind, ADR 0168), operation `start_application`, and a summary built here, never by the
model, that carries the reason: which of the four criteria of ADR 0309 §8
(`tranibor_core.applications.CRITERIA`) made it software, and what in the discussion met them. The person
confirms or refuses it with one gesture in the console (`POST
/me/conversations/{id}/actions/{action}/confirm`, a person session only).

It is offered when ALL of these hold, read at each turn:

- the installation's configuration names a starter (`application_starter`, a template repository started from
  the design system; the house assistant declares it in its `config_schema`): without one there is nothing to
  start an application from, and the assistant says so in words instead;
- the organisation's switch `start_workflows` is `person` (the same switch as `propose_work_item`);
- the person holds `item:control` on a project with an active, requestable workflow that delivers code (an
  agent of it `needs: [scm]`) and asks for no field at its start.

Confirming reads all of it again from the confirming person's own request; any change answers 409 or 403 and
starts nothing: the right on the project (403 `item_forbidden`), the switch, the workflow, the starter (409
`starter_changed`). Then, in this order:

1. the repository is started from the starter (`RepositoryStarter`, keyed by the action, so a replayed
   confirmation starts it once, ADR 0008): the fake under `TRANIBOR_FAKES=1`, GitHub's through the App's
   installation the organisation claimed on the starter's owner (`repository_starter`). On another forge, or
   without an App, the repository is not started, and the work item and the link say it is to be started from
   the starter by a person. A forge or a credential that refuses answers 502 with a code, and nothing is
   created;
2. a work item of the chosen workflow is filed in the project through the one creation path, the person its
   reporter and initiator, its body naming the starter, the repository, the reason and the requirements, its
   `documents.application` the same as data, and the discussion's restricted bases as its mark (ADR 0114);
3. the person keeps an artifact in the discussion, `application-<name>`, a Markdown document that links to the
   repository and the work item: no code, nothing Tranibor hosts (`link_markdown`).
"""

from __future__ import annotations

from typing import Any, Final

from fastapi import status as http
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_contracts import Workflow
from tranibor_core import utcnow
from tranibor_core.applications import (
    APPLICATION_TOOL,
    BECAUSE_CHARS,
    CODE,
    CONFIG_KEY,
    CRITERIA,
    NAME_PATTERN,
    REQUIREMENT_CHARS,
    REQUIREMENTS_MAX,
    RepositoryStarter,
    RepositoryStartError,
    checked_criteria,
    checked_name,
    checked_starter,
    delivers_code,
    link_markdown,
    reason,
    repository_url,
)
from tranibor_core.prompt_loop import LoopTool

from ..audit import record as audit
from ..config import get_settings
from ..db.models import (
    AgentSessionRecord,
    AssistantInstallation,
    Connector,
    ConversationAction,
    Organization,
    Project,
    WorkflowDef,
)
from ..errors import ApiError, conflict, upstream
from ..rbac import Permission, Principal
from ..schemas.tickets import WorkItemCreate
from ..tenant_host import org_base_url_of_id
from .agent_sessions import journal
from .conversation_follow import start_following
from .conversation_launches import person_of
from .conversation_web import carry_mark
from .definitions import active_workflow_named, workflow_model
from .start_workflows import can_propose_generic, start_workflows_of_org

#: The reserved need of the platform's own proposals (the same as `conversation_platform.NEED`).
NEED: Final = "tranibor"
PROPOSE_APPLICATION: Final = APPLICATION_TOOL
#: What the action stores as its operation (`action_preview`, `conversation_platform.confirm`).
OPERATION: Final = "start_application"
TOOLS: Final = frozenset({PROPOSE_APPLICATION})
OPERATIONS: Final = frozenset({OPERATION})
#: The (project, workflow) pairs the tool's description lists.
CATALOGUE_MAX = 20
_NOT_PROPOSED = "not proposed: "


#: The problem codes of a start the platform's credential cannot make (502, nothing started).
FORGE_NOT_CONNECTED: Final = "starter_forge_not_connected"
OWNER_UNCLAIMED: Final = "starter_owner_unclaimed"


def _forge_refused(detail: str, code: str) -> ApiError:
    """502: the forge, or the platform's credential on it, cannot start the repository; nothing started."""
    refused = upstream("forge", f"the repository was not started ({detail}): nothing was started")
    refused.extra = {"code": code}
    return refused


async def repository_starter(
    session: AsyncSession, org_id: str, project: Project, starter: str
) -> RepositoryStarter | None:
    """What starts the application's repository from `starter`, with which credential (ADR 0309, As built
    S97-10, 2026-12-18 note).

    - `TRANIBOR_FAKES=1`: the fake.
    - A starter on github.com, on a deployment with a GitHub App: GitHub's starter, through the App's
      installation the organisation claimed on the starter's owner (ADR 0073), which mints the git tokens of
      the delivery's runs for that owner's repositories. It is used only when the project's source control
      IS that App (its `scm` connector is GitHub's, on github.com): otherwise the delivery's agents would not
      reach the repository it starts. Either missing is a 502 with a code, and nothing is started. Whether
      the installation may create a repository there (Administration: write) is GitHub's answer, refused
      the same way by the starter.
    - Any other forge, or no App: `None`; the work item and the link say a person starts the repository.

    A person's lent subscription is never a credential here."""
    if get_settings().fakes:
        from tranibor_adapters.fakes.repository_starter import current_fake_repository_starter

        return current_fake_repository_starter()
    from tranibor_adapters.github import GitHubAppAuth
    from tranibor_adapters.github.repository_starter import GitHubRepositoryStarter
    from tranibor_adapters.project_repository import github_repository

    from . import github_app_credentials
    from .github_app import get_github_app, installation_for_owner, served_by_the_app

    template = github_repository(starter)
    app = await github_app_credentials.refresh(session) if template is not None else None
    if template is None or app is None:
        return None
    scm = (
        await session.execute(
            select(Connector).where(Connector.project_id == project.id, Connector.kind == CODE)
        )
    ).scalar_one_or_none()
    if scm is None or not served_by_the_app(scm.kind, scm.type) or (scm.config or {}).get("api_url"):
        raise _forge_refused(
            f"the project `{project.slug}` does not reach its code through the GitHub App, so its delivery "
            f"could not work in a repository started from {starter}; connect its source control to GitHub",
            FORGE_NOT_CONNECTED,
        )
    owner = template.split("/", 1)[0]
    installation = await installation_for_owner(session, org_id, owner, get_github_app())
    if installation is None:
        raise _forge_refused(
            f"the GitHub App is not installed on `{owner}` for this organisation; install it there from "
            "Settings, Connections",
            OWNER_UNCLAIMED,
        )
    return GitHubRepositoryStarter(
        GitHubAppAuth(
            app_id=app.app_id,
            private_key=app.private_key,
            pinned_installation=installation.id,
            pinned_account=owner,
        )
    )


async def starter_of(session: AsyncSession, record: AgentSessionRecord) -> str | None:
    """The starter the discussion's installation names, checked; `None` when it names none."""
    row = await session.get(AssistantInstallation, record.installation_id) if record.installation_id else None
    return checked_starter((row.config or {}).get(CONFIG_KEY)) if row is not None else None


def _starts_bare(workflow: Workflow) -> bool:
    """A work item of it can be filed with no field: the application's are its body, not its inputs."""
    return not ((workflow.metadata.inputs or {}).get("required") or [])


async def _deliverable(
    session: AsyncSession, person: Principal, org: Organization
) -> list[tuple[Project, Workflow]]:
    """The (project, workflow) pairs where the person may start the delivery of an application."""
    projects = {
        p.id: p
        for p in (
            await session.execute(
                select(Project).where(Project.org_id == org.id, Project.status != "archived")
            )
        ).scalars()
        if person.can(Permission.ITEM_CONTROL, org.slug, p.slug)
    }
    if not projects:
        return []
    rows = await session.execute(
        select(WorkflowDef).where(WorkflowDef.project_id.in_(projects), WorkflowDef.is_active.is_(True))
    )
    found = [
        (projects[row.project_id], workflow)
        for row in rows.scalars()
        if _fits(workflow := workflow_model(row))
    ]
    return sorted(found, key=lambda pair: (pair[0].slug, pair[1].metadata.name))


def _fits(workflow: Workflow) -> bool:
    return (
        can_propose_generic("person", workflow.metadata)
        and delivers_code(workflow)
        and _starts_bare(workflow)
    )


def _catalogue(pairs: list[tuple[Project, Workflow]]) -> str:
    lines = [
        f"- project `{p.slug}`, workflow `{w.metadata.name}`"
        + (f" ({w.metadata.description.strip()[:100]})" if w.metadata.description else "")
        for p, w in pairs[:CATALOGUE_MAX]
    ]
    if len(pairs) > CATALOGUE_MAX:
        lines.append(f"- and {len(pairs) - CATALOGUE_MAX} more: ask the person which project they mean")
    return "\n".join(lines)


DESCRIPTION = (
    "Propose an application instead of an artifact, when what the person asks for is software (ADR 0309): it "
    "needs several related tables, a write to another system (a CRM, an ERP, a ticketing tool), readers "
    "outside the organisation (customers, suppliers, the public), or an uptime someone answers for. Name the "
    "criteria that hold and, in `because`, what the person said that meets them, in one sentence. A "
    "checklist, one table, a tool to enter hours, a dashboard or a report is NOT an application: write it as "
    "a document or a page. Calling it does NOT start anything: the person reads the card, with the reason, "
    "and confirms or refuses it. Once confirmed, a repository is started from the organisation's starter, a "
    "work item in the project delivers it, and the person keeps a link to both. Ask the person which project "
    "when they have not said. Where it can be delivered:\n"
)


async def offered(session: AsyncSession, record: AgentSessionRecord) -> dict[str, LoopTool]:
    """`propose_application`, when the conditions of the module's docstring hold; nothing otherwise."""
    if record.kind != "conversation" or not record.installation_id or not record.user_id:
        return {}
    if await starter_of(session, record) is None:
        return {}
    if await start_workflows_of_org(session, record.org_id) != "person":
        return {}
    organisation = await session.get(Organization, record.org_id)
    person = await person_of(session, record)
    if organisation is None or person is None:
        return {}
    pairs = await _deliverable(session, person, organisation)
    if not pairs:
        return {}
    return {PROPOSE_APPLICATION: application_tool(_catalogue(pairs))}


def application_tool(catalogue: str) -> LoopTool:
    """The tool's definition, with the (project, workflow) pairs where an application can be delivered."""
    return LoopTool(
        PROPOSE_APPLICATION,
        DESCRIPTION + catalogue,
        {
            "type": "object",
            "properties": {
                "project": {"type": "string", "minLength": 1, "maxLength": 64, "description": "A slug."},
                "workflow": {"type": "string", "minLength": 1, "maxLength": 64},
                "name": {
                    "type": "string",
                    "pattern": NAME_PATTERN,
                    "description": "The application's repository name: lowercase letters, digits, dashes.",
                },
                "criteria": {
                    "type": "array",
                    "minItems": 1,
                    "uniqueItems": True,
                    "items": {"type": "string", "enum": list(CRITERIA)},
                    "description": "Which of the four reasons hold: "
                    + "; ".join(f"{k} ({v})" for k, v in CRITERIA.items()),
                },
                "because": {
                    "type": "string",
                    "minLength": 1,
                    "maxLength": BECAUSE_CHARS,
                    "description": "One sentence: what the person asked for that meets the criteria.",
                },
                "requirements": {
                    "type": "array",
                    "minItems": 1,
                    "maxItems": REQUIREMENTS_MAX,
                    "items": {"type": "string", "minLength": 1, "maxLength": REQUIREMENT_CHARS},
                    "description": "What the application must do, drawn from the discussion, one per item.",
                },
            },
            "required": ["project", "workflow", "name", "criteria", "because", "requirements"],
            "additionalProperties": False,
        },
    )


def _requirements(value: object) -> list[str] | None:
    if not isinstance(value, list) or not 1 <= len(value) <= REQUIREMENTS_MAX:
        return None
    kept = [" ".join(v.split()) for v in value if isinstance(v, str)]
    if len(kept) != len(value) or any(not v or len(v) > REQUIREMENT_CHARS for v in kept):
        return None
    return kept


async def _project_named(session: AsyncSession, org: Organization, slug: str) -> Project | None:
    return (
        await session.execute(
            select(Project).where(
                Project.org_id == org.id, Project.slug == slug.removeprefix(f"{org.slug}:").strip()
            )
        )
    ).scalar_one_or_none()


async def call(session: AsyncSession, record: AgentSessionRecord, arguments: dict[str, Any]) -> str:
    """The agent called `propose_application`; what it reads back. Nothing is started."""
    from .conversation_work_items import _restricted_served

    name = checked_name(arguments.get("name"))
    if name is None:
        return f"{_NOT_PROPOSED}`name` is a repository name: lowercase letters, digits and dashes"
    criteria = checked_criteria(arguments.get("criteria"))
    if criteria is None:
        return f"{_NOT_PROPOSED}`criteria` names one or more of: {', '.join(CRITERIA)}"
    because = arguments.get("because")
    if not isinstance(because, str) or not because.strip() or len(because) > BECAUSE_CHARS:
        return f"{_NOT_PROPOSED}`because` is one sentence of at most {BECAUSE_CHARS} characters"
    requirements = _requirements(arguments.get("requirements"))
    if requirements is None:
        return (
            f"{_NOT_PROPOSED}`requirements` is a list of 1 to {REQUIREMENTS_MAX} texts of at most "
            f"{REQUIREMENT_CHARS} characters"
        )
    slug, wanted = arguments.get("project"), arguments.get("workflow")
    if not all(isinstance(v, str) and v.strip() for v in (slug, wanted)):
        return (
            f"{_NOT_PROPOSED}`project` and `workflow` are names; they are listed in this tool's description"
        )
    starter = await starter_of(session, record)
    organisation = await session.get(Organization, record.org_id)
    person = await person_of(session, record)
    if starter is None or organisation is None or person is None:
        return (
            f"{_NOT_PROPOSED}this assistant names no starter to start an application from. "
            "Nothing was proposed."
        )
    if await start_workflows_of_org(session, record.org_id) != "person":
        return (
            f"{_NOT_PROPOSED}this organisation starts work only through the launches its administrators bound"
        )
    project = await _project_named(session, organisation, str(slug))
    if (
        project is None
        or project.status == "archived"
        or not person.can(Permission.ITEM_CONTROL, organisation.slug, project.slug)
    ):
        return (
            f"{_NOT_PROPOSED}no project `{slug}` where the person may start work (it needs the developer "
            "role there, or above). Tell them so; nothing was proposed."
        )
    row = await active_workflow_named(session, project.id, str(wanted).strip())
    workflow = workflow_model(row) if row is not None else None
    if workflow is None or not _fits(workflow):
        return (
            f"{_NOT_PROPOSED}the project `{project.slug}` has no workflow `{wanted}` that delivers code "
            "and can be proposed. Nothing was proposed."
        )
    said = reason(criteria, because)
    served = await _restricted_served(session, record)
    summary = f"Start the application “{name}” in {project.slug}. {said}"
    action = ConversationAction(
        org_id=record.org_id,
        conversation_id=record.id,
        user_id=record.user_id or "",
        need=NEED,
        operation=OPERATION,
        kind="launch",
        arguments={
            "name": name,
            "criteria": criteria,
            "because": " ".join(because.split()),
            "requirements": requirements,
        },
        summary=summary if len(summary) <= 300 else summary[:299] + "…",
        target={
            "project_id": project.id,
            "project": project.slug,
            "project_name": project.name,
            "workflow": workflow.metadata.name,
            "starter": starter,
            "repository": repository_url(starter, name),
            "reason": said,
            "restricted_knowledge": sorted(served),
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
        f"Action `{action.id}` is proposed and awaits the person's confirmation: {action.summary} "
        "NOTHING was started. Tell the person why this is an application rather than a document, what "
        "confirming does (a repository started from the organisation's starter, a work item in the project "
        "that delivers it, and a link to both kept in their artifacts), and that they confirm or refuse it "
        "on the card; do not call the tool again for the same request."
    )


def _refused(detail: str, code: str) -> ApiError:
    return conflict(f"{detail}: nothing was started", extra={"code": code})


def _body(
    target: dict[str, Any], arguments: dict[str, Any], repository: str, started: bool, said: str
) -> str:
    where = (
        f"The repository {repository} was started from the starter {target['starter']}."
        if started
        else f"Start the repository {repository} from the starter {target['starter']}: the platform wrote "
        "to no forge."
    )
    requirements = "\n".join(f"- {r}" for r in arguments.get("requirements") or [])
    return "\n\n".join(
        [
            f"**Why an application**\n\n{target.get('reason') or ''}",
            f"**Repository**\n\n{where}",
            f"**Requirements**\n\n{requirements}",
            said,
        ]
    )


async def _check(
    session: AsyncSession, record: AgentSessionRecord, action: ConversationAction, principal: Principal
) -> tuple[Project, Workflow, str]:
    """Everything the proposal relied on, read again as the confirming person."""
    target = action.target or {}
    organisation = await session.get(Organization, record.org_id)
    project = await session.get(Project, str(target.get("project_id") or ""))
    if (
        organisation is None
        or project is None
        or project.org_id != record.org_id
        or project.status == "archived"
    ):
        raise _refused("the project is no longer there", "project_not_found")
    if not principal.can(Permission.ITEM_CONTROL, organisation.slug, project.slug):
        raise ApiError(
            http.HTTP_403_FORBIDDEN,
            "Forbidden",
            f"you may not create work items in `{project.slug}` (it needs the developer role there, or "
            "above): nothing was started",
            extra={"code": "item_forbidden"},
        )
    if await start_workflows_of_org(session, record.org_id) != "person":
        raise _refused(
            "this organisation now starts work only through its bound launches", "start_workflows_bound"
        )
    name = str(target.get("workflow") or "")
    row = await active_workflow_named(session, project.id, name)
    workflow = workflow_model(row) if row is not None else None
    if workflow is None or not _fits(workflow):
        raise _refused(
            f"the workflow `{name}` can no longer deliver it in `{project.slug}`", "workflow_inactive"
        )
    starter = await starter_of(session, record)
    if starter is None or starter != target.get("starter"):
        raise _refused("the assistant's starter changed since the proposal", "starter_changed")
    return project, workflow, starter


async def confirm(
    session: AsyncSession, record: AgentSessionRecord, action: ConversationAction, principal: Principal
) -> ConversationAction:
    """Starts the repository, files the work item that delivers it, and writes the link the person keeps, as
    `principal`, the conversation's owner confirming in their own request."""
    from .conversation_work_items import _restricted_assigned
    from .tickets import create_work_item

    project, workflow, starter = await _check(session, record, action, principal)
    target, arguments = dict(action.target or {}), dict(action.arguments or {})
    name = str(arguments["name"])
    said = f"Proposed in the discussion {record.id}, confirmed by {principal.email}."
    repository, started = str(target.get("repository") or repository_url(starter, name)), False
    starting = await repository_starter(session, record.org_id, project, starter)
    if starting is not None:
        try:
            made = await starting.start(
                starter=starter, name=name, description=str(target.get("reason")), key=action.id
            )
        except RepositoryStartError as refused:
            raise _forge_refused(str(refused), refused.code) from refused
        repository, started = made.url, True
    marks = sorted(
        {*(target.get("restricted_knowledge") or []), *await _restricted_assigned(session, record)}
    )
    item = await create_work_item(
        session,
        principal,
        project,
        WorkItemCreate(
            title=f"Deliver the application {name}",
            body=_body(target, arguments, repository, started, said),
            workflow=workflow.metadata.name,
            fields={},
        ),
        canal="assistant",
        restricted_knowledge=marks,
    )
    item.documents = {
        **(item.documents or {}),
        "application": {
            "name": name,
            "starter": starter,
            "repository": repository,
            "started": started,
            "criteria": list(arguments.get("criteria") or []),
            "reason": target.get("reason"),
            "requirements": list(arguments.get("requirements") or []),
            "conversation_id": record.id,
        },
    }
    base = (await org_base_url_of_id(session, record.org_id)).rstrip("/")
    item_url = f"{base}/p/{project.slug}/items/{item.id}"
    artifact = await _link(
        session,
        record,
        principal,
        name=name,
        text=link_markdown(
            name=name,
            repository=repository,
            started=started,
            starter=starter,
            work_item=item.tracker_key,
            work_item_url=item_url,
            project=project.slug,
            said=str(target.get("reason") or ""),
            requirements=[str(r) for r in arguments.get("requirements") or []],
        ),
    )
    await start_following(session, record, item)
    now = utcnow()
    action.confirmed_by, action.confirmed_at = principal.user_id, now
    action.status, action.executed_at = "executed", now
    action.result = {
        "work_item_id": item.id,
        "work_item_key": item.tracker_key,
        "project": project.slug,
        "workflow": workflow.metadata.name,
        "repository": repository,
        "started": started,
        "artifact": artifact,
        "url": item_url,
    }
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
        project=project.slug,
        workflow=workflow.metadata.name,
        work_item=item.id,
        repository=repository,
        started=started,
        restricted=bool(marks),
    )
    record.messages = [
        *(record.messages or []),
        {
            "role": "system",
            "content": f"The person confirmed the action `{action.id}` ({action.summary}): the work item "
            f"{item.tracker_key} was created in `{project.slug}` to deliver it, "
            + (
                f"the repository {repository} was started from the starter"
                if started
                else f"the repository {repository} is still to be started from the starter by a person"
            )
            + f", and the person keeps the artifact `{artifact}` that links to both.",
        },
    ]
    await session.flush()
    return action


async def _link(
    session: AsyncSession, record: AgentSessionRecord, person: Principal, *, name: str, text: str
) -> str:
    """The person's artifact of the application, in this discussion: a Markdown document of links, no code."""
    from ..object_store import object_store
    from . import artifact_provenance, person_artifacts
    from .conversation_steps import JOURNAL_ARTIFACT

    made_from = await artifact_provenance.snapshot(session, record)
    head, row = await person_artifacts.write_revision(
        session,
        object_store(),
        org_id=record.org_id,
        owner_user_id=person.user_id,
        origin=record.id,
        name=f"application-{name}",
        type_="markdown",
        content=text,
        layout="document",
        title=f"The application {name}",
        provenance=made_from.provenance,
        restricted=made_from.restricted,
    )
    await journal(
        session,
        record,
        JOURNAL_ARTIFACT,
        {
            "artifact": head.id,
            "name": head.name,
            "version": row.version,
            "layout": head.layout,
            "restricted": bool(row.restricted),
        },
    )
    return head.name
