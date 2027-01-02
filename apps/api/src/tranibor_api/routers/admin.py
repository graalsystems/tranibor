# SPDX-License-Identifier: Apache-2.0
"""Platform administration: agent backends, executors, gateway keys, members, audit."""

from __future__ import annotations

import os
from datetime import datetime, timedelta
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query, Response, status
from fastapi.responses import StreamingResponse
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import contains_eager
from tranibor_adapters.registry import allowed_executor_kinds
from tranibor_contracts import Role
from tranibor_core import backend_enabled, utcnow
from tranibor_core.images import is_digest_pinned
from tranibor_core.models import KNOWN_BACKEND_CAPABILITIES

from ..audit import record
from ..browser_sessions import revoke_user_sessions
from ..db.models import (
    BackendRegistryRow,
    GatewayKeyRow,
    Membership,
    NetworkDecision,
    Organization,
    Project,
    User,
)
from ..db.session import in_platform_scope
from ..deps import Config, Db, Me, Pagination, is_instance_admin, require_platform_admin
from ..errors import conflict, forbidden, not_found, unprocessable
from ..keyset import keyset_page
from ..rbac import Principal
from ..schemas import (
    AgentBackendInfo,
    AgentBackendUpdate,
    AgentImageInfo,
    AuditEntryDetail,
    AuditPage,
    ConformanceReport,
    ExecutorInfo,
    GatewayKeyInfo,
    GatewayKeyPage,
    MembershipDto,
    MembershipPage,
    MembershipUpsert,
    PlatformCapacity,
    SecretsRewrap,
)
from ..schemas.network import NetworkActivity, NetworkActivityRow
from ..services import audit_download, confidential, project_roles
from ..services.audit_reading import AuditFilters, audit_access, entry_detail, entry_of, page_of
from ..services.capacity import platform_capacity
from ..services.memberships import after_membership_ended, after_membership_started, after_role_changed

router = APIRouter(tags=["admin"])

KNOWN_BACKENDS = [(name, list(capabilities)) for name, capabilities in KNOWN_BACKEND_CAPABILITIES]


@router.post("/platform/secrets/rewrap", response_model=SecretsRewrap, operation_id="rewrapSecrets")
async def rewrap_secrets(session: Db, principal: Me) -> SecretsRewrap:
    """After a KEK rotation (the new key first in `TRANIBOR_SECRETS_KEKS`): re-wrap every sealed
    secret's data key under the active key. The values are never read out nor changed (ADR 0058).
    The GitHub App registered from a manifest is sealed under the same key and moves with them (ADR 0167),
    and so do the organisations' Temporal data keys (ADR 0225): their wrapping changes, not the keys."""
    from ..secret_store import SealedDbSecretStore, SecretStoreUnavailable, get_secret_store
    from ..services import github_app_credentials, model_providers, temporal_keys

    await require_platform_admin(session, principal)
    # The store an extension set (a KMS or Vault wrapper, ADR 0103), else the environment keyring: a
    # rotation must run under the wrapper that seals, not under a keyring the deployment may not hold.
    configured = get_secret_store()
    store = configured if isinstance(configured, SealedDbSecretStore) else SealedDbSecretStore()
    try:
        async with in_platform_scope(session):
            rewrapped = await store.rewrap(session)
        wrapper = store.key_wrapper()
        if wrapper is not None:
            rewrapped += await github_app_credentials.rewrap(session, wrapper)
            async with in_platform_scope(session):
                rewrapped += await temporal_keys.rewrap_data_keys(session, wrapper)
                rewrapped += await model_providers.rewrap(session, wrapper)
    except SecretStoreUnavailable as refus:
        raise conflict(str(refus)) from refus
    await record(
        session, principal, "org.secret.rewrap", org_id=None, target_type="org_secret", rewrapped=rewrapped
    )
    return SecretsRewrap(rewrapped=rewrapped)


@router.get("/platform/backends", response_model=list[AgentBackendInfo], operation_id="listBackends")
async def list_backends(session: Db, principal: Me) -> list[AgentBackendInfo]:
    rows = {row.name: row for row in (await session.execute(select(BackendRegistryRow))).scalars().all()}
    out: list[AgentBackendInfo] = []
    for name, capabilities in KNOWN_BACKENDS:
        row = rows.get(name)
        out.append(
            AgentBackendInfo(
                name=name,
                enabled=backend_enabled(name, row.enabled if row else None),
                version=row.version if row else None,
                capabilities=list(row.capabilities) if row and row.capabilities else capabilities,
                conformance=ConformanceReport.model_validate(row.conformance)
                if row and row.conformance
                else ConformanceReport(),
                disabled_reason=row.disabled_reason if row else None,
            )
        )
    return out


@router.put("/platform/backends", response_model=AgentBackendInfo, operation_id="putBackend")
async def put_backend(body: AgentBackendUpdate, session: Db, principal: Me) -> AgentBackendInfo:
    await require_platform_admin(session, principal)
    row = (
        await session.execute(select(BackendRegistryRow).where(BackendRegistryRow.name == body.name))
    ).scalar_one_or_none()
    if row is None:
        row = BackendRegistryRow(name=body.name, capabilities=[])
        session.add(row)
    row.enabled = body.enabled
    row.disabled_reason = body.disabled_reason
    await session.flush()
    await record(
        session,
        principal,
        "backend.update",
        org_id=None,  # the backend catalogue belongs to the platform
        target_type="backend",
        target_id=row.name,
        enabled=body.enabled,
    )
    return AgentBackendInfo(
        name=row.name,
        enabled=row.enabled,
        version=row.version,
        capabilities=list(row.capabilities or []),
        conformance=ConformanceReport.model_validate(row.conformance or {}),
        disabled_reason=row.disabled_reason,
    )


@router.get("/platform/agent-images", response_model=list[AgentImageInfo], operation_id="listAgentImages")
async def list_agent_images(principal: Me, settings: Config) -> list[AgentImageInfo]:
    """The names an operator gave to agent images (ADR 0063), for the builder's picker.

    The references are the operator's: they stay out of the response, only whether each is pinned
    by digest is said.
    """
    return [
        AgentImageInfo(name=name, digest_pinned=is_digest_pinned(reference))
        for name, reference in sorted(settings.agent_images.items())
    ]


@router.get("/platform/capacity", response_model=PlatformCapacity, operation_id="getPlatformCapacity")
async def get_platform_capacity(session: Db, principal: Me) -> PlatformCapacity:
    """The runs' capacity and its occupation (ADR 0340).

    The platform's administrator reads the whole instance: every project's runs holding a slot and waiting
    for one, and what each executor last said it runs with (its caps, its runs' pod, its warm pool). An
    organisation's administrator reads the occupation and the wait of the projects of the organisations
    they administer, and nothing of the instance's settings. Anyone else is refused.
    """
    if await is_instance_admin(session, principal):
        return await platform_capacity(session, orgs=None)
    administered = {org for org, role in principal.org_roles.items() if role == Role.ORG_ADMIN}
    if not administered:
        raise forbidden(
            "reserved for administrators: the platform's, or an organisation's for its own projects."
        )
    return await platform_capacity(session, orgs=administered)


@router.get("/platform/executors", response_model=list[ExecutorInfo], operation_id="listExecutors")
async def list_executors(principal: Me) -> list[ExecutorInfo]:
    """The executors this deployment runs agent stages on, read from its own configuration.

    Always the deployment's answer (`TRANIBOR_EXECUTOR_KIND`, `TRANIBOR_EXECUTORS_ALLOWED`, the
    chart's `global.runner.allowedExecutors`), never a stored row: the table is dropped (S42-07d,
    ADR 0072), as a stored list showed the console a list that nothing applied and hid the real
    one (S42-07). Not a hand-written list either: it used to claim Tekton was
    on everywhere, and a project that picked it on a cluster without Tekton died at its first run.
    """
    allowed = allowed_executor_kinds()
    pattern = os.environ.get("TRANIBOR_RUNNER_NAMESPACE_PATTERN", "") or None
    return [
        ExecutorInfo(
            kind=kind,
            enabled=kind in allowed,
            namespace_pattern=pattern if kind in {"tekton", "k8s_job", "agent_sandbox"} else None,
        )
        for kind in ("agent_sandbox", "k8s_job", "tekton", "aca", "local_docker")
    ]


@router.get("/platform/gateway/keys", response_model=GatewayKeyPage, operation_id="listGatewayKeys")
async def list_gateway_keys(
    session: Db,
    principal: Me,
    page: Pagination,
    q: Annotated[str | None, Query(max_length=200)] = None,
    state: Annotated[Literal["active", "revoked"] | None, Query()] = None,
) -> GatewayKeyPage:
    """The keys the gateway minted, newest first, one page at a time (ADR 0206).

    `q` matches a substring of the key id, the run id or the project slug; `state` keeps the active or
    the revoked keys. Until 2026-11-19 the route returned the 200 newest keys and nothing else: the
    201st was unreachable, and the console filtered what it had been given.
    """
    await require_platform_admin(session, principal)
    query = select(GatewayKeyRow)
    if state is not None:
        query = query.where(GatewayKeyRow.revoked.is_(state == "revoked"))
    if q and q.strip():
        needle = q.strip()
        matching_projects = select(Project.id).where(Project.slug.icontains(needle, autoescape=True))
        query = query.where(
            or_(
                GatewayKeyRow.key_id.icontains(needle, autoescape=True),
                GatewayKeyRow.run_id.icontains(needle, autoescape=True),
                GatewayKeyRow.project_id.in_(matching_projects),
            )
        )
    # The whole instance: the caller administers every organisation (`require_platform_admin`), and
    # under the RLS of `gateway_keys` a key minted without a project belongs to no organisation, so
    # the request's own scope hid it — on PostgreSQL only (found 2026-11-20, ADR 0206).
    async with in_platform_scope(session):
        rows, meta = await keyset_page(
            session, query, sort=GatewayKeyRow.created_at, tiebreak=GatewayKeyRow.id, page=page
        )
        # The slugs of this page's projects only, not of every project on the instance.
        project_ids = {row.project_id for row in rows if row.project_id}
        slugs: dict[str, str] = {}
        if project_ids:
            page_projects = select(Project.id, Project.slug).where(Project.id.in_(project_ids))
            slug_rows = (await session.execute(page_projects)).all()
            slugs = {str(row[0]): str(row[1]) for row in slug_rows}
    return GatewayKeyPage(
        items=[
            GatewayKeyInfo(
                key_id=row.key_id,
                run_id=row.run_id,
                project_slug=slugs.get(row.project_id or ""),
                budget_usd=row.budget_usd,
                spend_usd=row.spend_usd,
                expires_at=row.expires_at,
                revoked=row.revoked,
                created_at=row.created_at,
            )
            for row in rows
        ],
        meta=meta,
    )


@router.get("/orgs/{org}/members", response_model=MembershipPage, operation_id="listMembers")
async def list_members(
    org: str,
    session: Db,
    principal: Me,
    page: Pagination,
    project: Annotated[str | None, Query()] = None,
    q: Annotated[str | None, Query(max_length=200)] = None,
) -> MembershipPage:
    """Who belongs to the organisation, or to one of its projects with `?project=`, one page at a time.

    S26-04: any signed-in user could list any organisation. A role in the organisation reads every
    membership; a role on some of its projects only reads the memberships of those projects; anyone
    else gets 403 — before the lookup, so an organisation's existence is not told to a stranger (as
    `/orgs/{org}/agents` does). S30-06: `?project=` narrows to that project and asks the same right
    on it. `q` matches a substring of the e-mail or of the person's name (ADR 0206). The rows come by
    e-mail, then id, so one person's memberships are neighbours. Each row names the person
    (OR-1204-14); a caller who manages the members also reads their last sign-in and whether they
    ever signed in.
    """
    from ..rbac import Permission

    org_wide = principal.can(Permission.MEMBER_READ, org)
    readable_projects = {
        key.split("/", 1)[1]
        for key in principal.project_roles
        if key.startswith(f"{org}/") and principal.can(Permission.MEMBER_READ, org, key.split("/", 1)[1])
    }
    if project and not (org_wide or project in readable_projects):
        raise forbidden(f"reading the members of {org}/{project} requires being a member of it")
    if not org_wide and not readable_projects:
        raise forbidden(f"reading the members of {org} requires being a member of it")
    organization = (
        await session.execute(select(Organization).where(Organization.slug == org))
    ).scalar_one_or_none()
    if organization is None:
        raise not_found("Organisation", org)
    query = (
        select(Membership)
        .join(User, Membership.user_id == User.id)
        .options(contains_eager(Membership.user))
        .outerjoin(Project, Membership.project_id == Project.id)
        # A machine account is not a member one invites or removes (ADR 0131): its own page lists it.
        .where(Membership.org_id == organization.id, User.is_service.is_(False))
        .execution_options(**confidential.ALL_PROJECTS)
    )
    if project:
        query = query.where(Project.slug == project)
    # Who is on a confidential project is its members' and the administrator's to read (ADR 0372 §3).
    if hidden := confidential.unnamed_to(principal, org):
        theirs = Membership.project_id.not_in(sorted(hidden))
        query = query.where(or_(Membership.project_id.is_(None), theirs))
    if not org_wide:
        # A role on some projects only reads those projects' memberships: decided in SQL, so the page is full.
        query = query.where(Project.slug.in_(readable_projects))
    if q and q.strip():
        wanted = q.strip()
        query = query.where(
            or_(
                User.email.icontains(wanted, autoescape=True),
                User.display_name.icontains(wanted, autoescape=True),
            )
        )
    rows, meta = await keyset_page(
        session, query, sort=User.email, tiebreak=Membership.id, page=page, descending=False
    )
    # The slugs of this page's projects only.
    project_ids = {row.project_id for row in rows if row.project_id}
    slugs: dict[str, str] = {}
    if project_ids:
        slug_rows = (
            await session.execute(
                select(Project.id, Project.slug)
                .where(Project.id.in_(project_ids))
                # Unnamed, a membership's project would read as a role on the whole organisation.
                .execution_options(**confidential.ALL_PROJECTS)
            )
        ).all()
        slugs = {str(row[0]): str(row[1]) for row in slug_rows}
    # The last sign-in is shown to whoever manages the members, as on a member's profile (ADR 0162).
    manager = principal.can(Permission.MEMBER_MANAGE, org)
    return MembershipPage(
        items=[
            MembershipDto(
                user_id=row.user.id,
                email=row.user.email,
                org=org,
                project_slug=slugs.get(row.project_id or ""),
                role=Role(row.role),
                display_name=row.user.display_name or None,
                given_name=row.user.given_name,
                family_name=row.user.family_name,
                last_login_at=row.user.last_login_at if manager else None,
                active=(row.user.last_login_at is not None) if manager else None,
            )
            for row in rows
        ],
        meta=meta,
    )


@router.post(
    "/orgs/{org}/members",
    response_model=MembershipDto,
    status_code=status.HTTP_201_CREATED,
    operation_id="addMember",
)
async def add_member(org: str, body: MembershipUpsert, session: Db, principal: Me) -> MembershipDto:
    organization = (
        await session.execute(select(Organization).where(Organization.slug == org))
    ).scalar_one_or_none()
    if organization is None:
        raise not_found("Organisation", org)
    if not confidential.may_manage_members(principal, org, body.project_slug):
        raise forbidden("managing members needs the project_owner or org_admin role")
    # A project role adds to the organisation role (rbac.py): `org_admin` on a project row would
    # read as a project-scoped administrator, which RBAC does not have (S30-06).
    if body.project_slug and body.role == Role.ORG_ADMIN:
        raise unprocessable("`org_admin` is a role of the organisation, not of a project")
    # `member` says a person belongs to the organisation: on a project it would open nothing (ADR 0372).
    if body.project_slug and body.role == Role.MEMBER:
        raise unprocessable("`member` is a role of the organisation, not of a project")
    # A member's space gives `space_owner`; no membership holds it (ADR 0348 §4).
    if body.role == Role.SPACE_OWNER:
        raise unprocessable("`space_owner` is given by a member's own space, never by a membership")
    # The e-mail is unique across the whole INSTANCE: a user who already belongs to another
    # organisation is invisible under the RLS of `users`, and the route tried a duplicate.
    async with in_platform_scope(session):
        user = (await session.execute(select(User).where(User.email == body.email))).scalar_one_or_none()
    if user is None:
        user = User(email=body.email, display_name=body.email.split("@")[0])
        session.add(user)
        await session.flush()
    project = None
    if body.project_slug:
        # In THIS organisation: a slug exists in several, and looking it up by slug alone
        # attached the member to the first match — found by the boundary-crossing test.
        project = (
            await session.execute(
                select(Project).where(Project.slug == body.project_slug, Project.org_id == organization.id)
            )
        ).scalar_one_or_none()
        if project is None:
            raise not_found("Project", f"{org}/{body.project_slug}")
    existing = (
        await session.execute(
            select(Membership).where(
                Membership.user_id == user.id,
                Membership.org_id == organization.id,
                Membership.project_id == (project.id if project else None),
            )
        )
    ).scalar_one_or_none()
    stored = body.role
    lowered = existing is not None and existing.role != str(stored)
    if project is not None:
        new = existing is None
        existing = await project_roles.give(
            session,
            principal,
            organization,
            project,
            user_id=user.id,
            address=user.email,
            role=str(stored),
            reason="invited" if new else "changed",
            held=existing,
        )
        if new:
            await session.flush()
            await after_membership_started(session, organization, user)
    elif existing is None:
        existing = Membership(user_id=user.id, org_id=organization.id, project_id=None, role=str(stored))
        session.add(existing)
        await session.flush()
        # A member's space comes with the membership, on the organisation or on one of its projects, in the
        # same transaction (ADR 0348 §3).
        await after_membership_started(session, organization, user)
    else:
        existing.role = str(stored)
    await record(
        session,
        principal,
        "member.add",
        org_id=organization.id,
        target_type="user",
        target_id=user.id,
        role=str(stored),
    )
    if lowered:
        # The agents they can no longer manage handed over, what they may no longer hold released, in this
        # transaction (`services.memberships`).
        await after_role_changed(
            session, principal, organization, user.id, project_id=project.id if project else None
        )
    return MembershipDto(
        user_id=user.id, email=user.email, org=org, project_slug=body.project_slug, role=stored
    )


@router.delete(
    "/orgs/{org}/members/{user_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    operation_id="removeMember",
)
async def remove_member(
    org: str,
    user_id: str,
    session: Db,
    principal: Me,
    project: Annotated[str | None, Query()] = None,
    everywhere: Annotated[bool, Query()] = False,
) -> Response:
    """Remove a membership — from the organisation, or from the one named project — or, with `everywhere`,
    every one the person holds in the organisation and its projects, their open sessions ended with them.
    Their API tokens go with the last one (`services.api_tokens.revoke_on_leaving`).

    The last `org_admin` cannot be removed: an organisation without an administrator can then
    only be managed through the database. An administrator may remove themselves if another remains.
    """
    organization = (
        await session.execute(select(Organization).where(Organization.slug == org))
    ).scalar_one_or_none()
    if organization is None:
        raise not_found("Organisation", org)
    if not confidential.may_manage_members(principal, org, project):
        raise forbidden("managing members needs the project_owner or org_admin role")
    if everywhere:
        if project:
            raise unprocessable("`everywhere` removes the person from every project: name none")
        await _remove_everywhere(session, principal, organization, user_id)
        return Response(status_code=status.HTTP_204_NO_CONTENT)
    project_id = None
    if project:
        project_row = (
            await session.execute(
                select(Project).where(Project.slug == project, Project.org_id == organization.id)
            )
        ).scalar_one_or_none()
        if project_row is None:
            raise not_found("Project", f"{org}/{project}")
        project_id = project_row.id
    membership = (
        await session.execute(
            select(Membership).where(
                Membership.user_id == user_id,
                Membership.org_id == organization.id,
                Membership.project_id == project_id if project_id else Membership.project_id.is_(None),
            )
        )
    ).scalar_one_or_none()
    if membership is None:
        raise not_found("Membership", f"{user_id} in {org}" + (f"/{project}" if project else ""))
    if project_id is None:
        await _not_the_last_administrator(session, organization, membership)
    await session.delete(membership)
    await session.flush()
    await record(
        session,
        principal,
        "member.remove",
        org_id=organization.id,
        target_type="user",
        target_id=user_id,
        project=project,
    )
    # Their agents handed over, their shares and their loan withdrawn, their space frozen, their work items
    # released: what every path that ends a membership does (`services.memberships`).
    await after_membership_ended(session, principal, organization, user_id, project_id=project_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


async def _not_the_last_administrator(
    session: AsyncSession, organization: Organization, membership: Membership
) -> None:
    """409 when this organisation membership is its last `org_admin`."""
    if membership.role != str(Role.ORG_ADMIN):
        return
    administrators = (
        await session.execute(
            select(func.count())
            .select_from(Membership)
            .where(
                Membership.org_id == organization.id,
                Membership.project_id.is_(None),
                Membership.role == str(Role.ORG_ADMIN),
            )
        )
    ).scalar_one()
    if administrators <= 1:
        raise conflict(
            f"the last administrator of {organization.slug} cannot be removed: appoint another one first"
        )


async def _remove_everywhere(
    session: AsyncSession, principal: Principal, organization: Organization, user_id: str
) -> None:
    """A person leaves: every membership they hold in the organisation goes, then their sessions end, in one
    transaction. Each membership leaves its own `member.remove`, as when they are removed one by one."""
    if principal.org_roles.get(organization.slug) != Role.ORG_ADMIN:
        raise forbidden(f"removing a person from every project of {organization.slug} takes its org_admin")
    held = (
        await session.execute(
            select(Membership, Project.slug)
            .outerjoin(Project, Project.id == Membership.project_id)
            .where(Membership.org_id == organization.id, Membership.user_id == user_id)
            .order_by(Membership.project_id.is_not(None), Project.slug)
        )
    ).all()
    user = await session.get(User, user_id)
    # A machine account is not a person: its own route removes it, its tokens with it (ADR 0131).
    if not held or user is None or user.is_service:
        raise not_found("Membership", f"{user_id} in {organization.slug}")
    for membership, _ in held:
        if membership.project_id is None:
            await _not_the_last_administrator(session, organization, membership)
    of_organisation = any(membership.project_id is None for membership, _ in held)
    project_ids = [membership.project_id for membership, _ in held if membership.project_id is not None]
    for membership, project in held:
        await session.delete(membership)
        await record(
            session,
            principal,
            "member.remove",
            org_id=organization.id,
            target_type="user",
            target_id=user_id,
            project=project,
            everywhere=True,
        )
    # Once every row is gone, so that nothing is handed over or kept by a role about to end. The
    # organisation's ending covers its projects; without one, each project's says so.
    for project_id in [None] if of_organisation else project_ids:
        await after_membership_ended(session, principal, organization, user_id, project_id=project_id)
    # Another person's rows, which the identity RLS lets the platform scope alone write (ADR 0130, 6). Written
    # out before the scope closes: with no membership left, the person is out of this organisation's sight.
    async with in_platform_scope(session):
        ended = await revoke_user_sessions(session, user)
        await session.flush()
    await record(
        session,
        principal,
        "user.sessions.revoke",
        org_id=organization.id,
        target_type="user",
        target_id=user_id,
        reason="removed from the organisation",
        ended=ended,
    )


def _audit_filters(
    actor: Annotated[str | None, Query()] = None,
    person: Annotated[str | None, Query()] = None,
    target_type: Annotated[str | None, Query()] = None,
    action: Annotated[str | None, Query()] = None,
    since: Annotated[datetime | None, Query()] = None,
    until: Annotated[datetime | None, Query()] = None,
    q: Annotated[str | None, Query(min_length=2, max_length=200)] = None,
) -> AuditFilters:
    return AuditFilters.of(
        actor=actor, person=person, target_type=target_type, action=action, since=since, until=until, q=q
    )


Filters = Annotated[AuditFilters, Depends(_audit_filters)]


@router.get("/audit", response_model=AuditPage, operation_id="listAudit")
async def list_audit(session: Db, principal: Me, page: Pagination, filters: Filters) -> AuditPage:
    access = await audit_access(session, principal)
    window, meta = await page_of(session, access, filters, page)
    return AuditPage(
        items=[entry_of(*row, reader=access.reader) for row in window],
        meta=meta,
        search_since=filters.search_since,
    )


# Before `/audit/{id}`, which would otherwise take `export` for an entry's id.
@router.get(
    "/audit/export",
    operation_id="exportAudit",
    response_class=Response,
    responses={200: {"content": {"text/csv": {}, "application/x-ndjson": {}}}},
)
async def export_audit(
    session: Db,
    principal: Me,
    filters: Filters,
    format: Annotated[audit_download.Format, Query()] = "csv",
) -> StreamingResponse:
    """The entries the list shows under the same filters, newest first, at most 100 000 of them (ADR 0357):
    the headers say how many the file holds and whether the cap cut it. The export is audited."""
    access = await audit_access(session, principal)
    export = await audit_download.prepare(session, principal, access, filters, format)
    headers = {
        "Content-Disposition": f'attachment; filename="audit.{format}"',
        "X-Content-Type-Options": "nosniff",
        "X-Audit-Export-Rows": str(export.rows),
        "X-Audit-Export-Limit": str(audit_download.MAX_ROWS),
        "X-Audit-Export-Truncated": "true" if export.truncated else "false",
    }
    if filters.search_since:
        headers["X-Audit-Search-Since"] = filters.search_since.isoformat()
    return StreamingResponse(
        audit_download.stream(principal, access, export, format),
        media_type=audit_download.MEDIA_TYPES[format],
        headers=headers,
    )


@router.get("/audit/{id}", response_model=AuditEntryDetail, operation_id="getAuditEntry")
async def get_audit_entry(id: str, session: Db, principal: Me) -> AuditEntryDetail:
    return await entry_detail(session, principal, id)


#: The most recent decisions one reading of the network activity groups.
NETWORK_DECISIONS_READ = 20_000


@router.get("/orgs/{org}/network-activity", response_model=NetworkActivity, operation_id="getNetworkActivity")
async def get_network_activity(
    org: str,
    session: Db,
    principal: Me,
    since: Annotated[datetime | None, Query()] = None,
    decision: Annotated[Literal["allowed", "denied", "rate_limited", "unreachable"] | None, Query()] = None,
    refused: Annotated[bool, Query()] = False,
    project: Annotated[str | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
) -> NetworkActivity:
    """Which hosts the organisation's runs reached or were refused, by host, layer, decision and
    reason (ADR 0070). `refused` keeps what did not go through, before the rows are cut: filtered after,
    a refusal older than the hosts reached since was never shown. Reading it takes `audit:read` (the
    organisation's administrators and owners)."""
    from ..rbac import Permission

    if not principal.can(Permission.AUDIT_READ, org):
        raise forbidden("reading the network activity is reserved for owners and administrators")
    organisation = (
        await session.execute(select(Organization).where(Organization.slug == org))
    ).scalar_one_or_none()
    if organisation is None:
        raise not_found("Organisation", org)
    floor = since or (utcnow() - timedelta(hours=24))
    query = (
        select(NetworkDecision, Project.slug)
        .join(Project, Project.id == NetworkDecision.project_id)
        .where(NetworkDecision.org_id == organisation.id, NetworkDecision.last_at >= floor)
        .order_by(NetworkDecision.last_at.desc())
        .limit(NETWORK_DECISIONS_READ)
    )
    if decision:
        query = query.where(NetworkDecision.decision == decision)
    if refused:
        query = query.where(NetworkDecision.decision != "allowed")
    if project:
        query = query.where(Project.slug == project)
    groups: dict[tuple[str, str, str, str], dict[str, Any]] = {}
    read = (await session.execute(query)).all()
    for row, slug in read:
        key = (row.host, row.layer, row.decision, row.reason)
        group = groups.setdefault(
            key, {"count": 0, "runs": set(), "projects": set(), "agents": set(), "last_at": row.last_at}
        )
        group["count"] += row.count
        group["runs"].add(row.run_id or row.id)
        group["projects"].add(slug)
        if row.agent_slug:
            group["agents"].add(row.agent_slug)
        group["last_at"] = max(group["last_at"], row.last_at)
    ranked = sorted(groups.items(), key=lambda kv: kv[1]["last_at"], reverse=True)[:limit]
    return NetworkActivity(
        rows=[
            NetworkActivityRow(
                host=host,
                layer=layer,
                decision=decided,
                reason=reason,
                count=int(g["count"]),
                runs=len(g["runs"]),
                projects=sorted(g["projects"]),
                agents=sorted(g["agents"]),
                last_at=g["last_at"],
            )
            for (host, layer, decided, reason), g in ranked
        ],
        has_more=len(groups) > limit or len(read) == NETWORK_DECISIONS_READ,
    )
