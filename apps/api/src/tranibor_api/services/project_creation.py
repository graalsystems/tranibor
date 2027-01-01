# SPDX-License-Identifier: Apache-2.0
"""The one path that creates a project: `POST /orgs/{org}/projects` and Ask's confirmed `propose_project`.

Both go through `create_project_as`, so the right (`project:create`), the reserved slugs, the
gesture check, the template defaults and the owner's membership are the same whoever asks."""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_contracts import ProjectConfig, Role

from ..audit import record
from ..config import get_settings
from ..db.models import ErasedProject, Organization, Project
from ..errors import ApiError, conflict, forbidden, unprocessable
from ..extensions import GestureRequest, check_gesture
from ..rbac import Permission, Principal
from ..schemas import ProjectCreate, ProjectDto
from . import notice_routes, project_roles
from .confidential import ALL_PROJECTS
from .definitions import ensure_defaults, require_active_workflows
from .organisations import organisation_by_slug
from .project_connectors import connect_repositories
from .projects import project_dto
from .spaces import is_reserved_slug
from .templates import apply_template_openings, apply_template_start_rules


def with_deployment_defaults(config: ProjectConfig) -> dict[str, Any]:
    """The configuration of a new project: what the request says, and — for what it leaves out — the
    backend and the model profiles the deployment can serve (#245). A request that names
    `agent` or `models` keeps its own: the deployment proposes, the project disposes."""
    deployment_settings = get_settings()
    payload = config.model_dump(mode="json", exclude_none=True)
    if "agent" not in config.model_fields_set and deployment_settings.default_agent_backend:
        permitted = list(deployment_settings.allowed_agent_backends) or [
            deployment_settings.default_agent_backend
        ]
        payload["agent"] = {
            "default_backend": deployment_settings.default_agent_backend,
            "allowed_backends": permitted,
        }
    if "models" not in config.model_fields_set and deployment_settings.default_model_profiles:
        payload["models"] = {
            **payload.get("models", {}),
            "profiles": dict(deployment_settings.default_model_profiles),
        }
    # Passed back through the contract: a profile is written in shorthand (`standard: platform/standard`).
    return ProjectConfig.model_validate(payload).model_dump(mode="json", exclude_none=True)


async def create_project_as(
    session: AsyncSession,
    principal: Principal,
    org: str,
    body: ProjectCreate,
    *,
    customer: bool = False,
    for_oneself: bool = False,
) -> ProjectDto:
    """Creates the project (status `draft`) in `org` as `principal`: its administrator, or a
    member when it lets its members create (ADR 0382). Whoever creates it owns it, unless an extension's
    check refuses that role: the project is then born without it, and the audit says why (S112-67).
    `customer`: the project is made for a customer of an app, whose installation is written after it.
    `for_oneself`: a member makes the project of an app they install for themselves (ADR 0401), which the
    right to create projects does not govern; the caller has checked that they are a member."""
    organization = await organisation_by_slug(session, org)
    if not for_oneself and not principal.can(Permission.PROJECT_CREATE, org):
        raise forbidden(
            "creating a project needs the org_admin role: an administrator of the organisation may let every "
            "member create one, in its settings"
        )
    if is_reserved_slug(body.slug):
        # A personal space's slug (ADR 0134): its row is invisible to the caller, so the unique key would
        # be the only refusal, as a 500.
        raise unprocessable(f"`{body.slug}` is reserved: a project slug may not start with `personal-`")
    existing = (
        await session.execute(
            select(Project)
            .where(Project.org_id == organization.id, Project.slug == body.slug)
            # A slug is taken whether or not the caller may open the project that holds it.
            .execution_options(**ALL_PROJECTS)
        )
    ).scalar_one_or_none()
    if existing is not None:
        raise conflict(f"project `{body.slug}` already exists in {org}")
    erased = (
        await session.execute(
            select(ErasedProject.erased_at).where(
                ErasedProject.org_id == organization.id, ErasedProject.slug == body.slug
            )
        )
    ).scalar_one_or_none()
    if erased is not None:
        # ADR 0313: the memory, the closed workflows and what provisioning created are still named by it.
        raise conflict(
            f"`{body.slug}` named a project erased on {erased.date().isoformat()}; it is not given again, "
            "choose another slug"
        )
    await check_gesture(session, GestureRequest("project.create", org, principal, {"slug": body.slug}))
    project = Project(
        org_id=organization.id,
        slug=body.slug,
        name=body.name,
        template_ref=body.template_ref,
        config=with_deployment_defaults(body.config),
        status="draft",
        provision_state={"status": "pending", "steps": [], "inputs": body.inputs},
    )
    session.add(project)
    await session.flush()
    await notice_routes.require_valid(session, organization.id, project, body.config.notify)
    await ensure_defaults(session, project, refuse_unenforced=True)
    if "start_rules" not in body.config.model_fields_set:
        # The template's start rules (`defaults.start_rules`), unless the request states its own.
        await apply_template_start_rules(session, project)
    # Its schedules and triggers too (S112-74), each section unless the request states it.
    await apply_template_openings(session, project, stated=set(body.config.model_fields_set))
    if body.default_workflow is not None:
        # The routing endpoint's own rule, once the template's workflows exist (S80-21).
        await require_active_workflows(session, project.id, [body.default_workflow])
        project.default_workflow = body.default_workflow
    # A template whose tracker is a plugin's server wires it, or refuses the project (S43-07). Imported
    # here: the MCP door creates projects through this function, and must not import the plugin servers'
    # client (ADR 0105); wiring a tracker writes a connector, it forwards no call.
    from .plugin_tracker import wire_template_tracker

    await wire_template_tracker(session, project)
    await _own(session, principal, organization, project, customer=customer)
    await record(
        session,
        principal,
        "project.create",
        org_id=project.org_id,
        target_type="project",
        target_id=project.id,
        slug=body.slug,
    )
    # The repositories are declared: the connector that reaches them is not asked for again (ADR 0298).
    await connect_repositories(session, project, org, principal)
    return await project_dto(session, project, org)


async def _own(
    session: AsyncSession,
    principal: Principal,
    organisation: Organization,
    project: Project,
    *,
    customer: bool,
) -> None:
    """The creator's role. A refusal keeps the project and withholds the role (403 and 409): adding oneself
    afterwards answers with the check's sentence, which says how to get it. A demand to sign in again (401)
    refuses the whole request, which is then made again; so does a check that fails."""
    try:
        await project_roles.give(
            session,
            principal,
            organisation,
            project,
            user_id=principal.user_id,
            address=principal.email,
            role=str(Role.PROJECT_OWNER),
            reason="created",
            customer=customer,
        )
    except ApiError as refused:
        if refused.status_code not in (403, 409):
            raise
        await record(
            session,
            principal,
            "project.role.refused",
            org_id=project.org_id,
            target_type="project",
            target_id=project.id,
            role=str(Role.PROJECT_OWNER),
            refusal=refused.detail,
        )
