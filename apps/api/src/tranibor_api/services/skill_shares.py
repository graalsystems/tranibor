# SPDX-License-Identifier: Apache-2.0
"""A skill shared by copying one version (S109-04, ADR 0362 §4), to a project or to the organisation.

Whoever may write at the destination shares at once; anybody else who writes the skill asks, and one
request of a skill waits at most. Accepting publishes the copy there, checked by the gate again: in the
library through `skills.publish_version`, in a project through `scoped_skills.publish`. A name the
destination already has is refused, never published as its next version. The original stays its owner's.

A request and the files it asks for are read by whoever made it and, while it is pending, by whoever may
decide it (as an agent's promotion, ADR 0348 §13).
"""

from __future__ import annotations

from sqlalchemy import ColumnElement, and_, false, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_core import utcnow

from ..audit import record
from ..db.models import (
    Organization,
    Project,
    ScopedSkill,
    ScopedSkillVersion,
    Skill,
    SkillShareRequest,
    User,
)
from ..errors import conflict, forbidden, not_found
from ..rbac import Permission, Principal
from ..schemas.skills_of_ask import SkillShareAsk, SkillShareDecision, SkillShareRequestDto
from . import scoped_skills
from .skills import publish_version, refuse_reserved_slug

ORG, PROJECT, PENDING, ACCEPTED = "org", "project", "pending", "accepted"


def may_write_there(principal: Principal, org: str, scope: str, project: str | None) -> bool:
    """Whether the caller writes at the destination, hence shares at once and decides what is asked."""
    if not scoped_skills.is_person(principal):
        return False
    if scope == ORG:
        return principal.can(Permission.AGENT_MANAGE, org)
    return project is not None and principal.can(Permission.AGENT_PROJECT_MANAGE, org, project)


async def _refuse_taken(
    session: AsyncSession, organisation: Organization, name: str, project: Project | None
) -> None:
    if project is None:
        await refuse_reserved_slug(session, organisation.id, name)
        query = select(Skill.id).where(Skill.org_id == organisation.id, Skill.slug == name)
    else:
        query = select(ScopedSkill.id).where(ScopedSkill.project_id == project.id, ScopedSkill.slug == name)
    if (await session.execute(query)).first():
        raise conflict(_taken(name, project))


def _taken(name: str, project: Project | None) -> str:
    where = f"project `{project.slug}`" if project else "the organisation's library"
    return f"{where} already has a skill `{name}`"


async def _copy(
    session: AsyncSession,
    principal: Principal,
    organisation: Organization,
    skill: ScopedSkill,
    number: int,
    project: Project | None,
) -> None:
    """Publishes version `number` of `skill` at the destination, as a new skill there; not once the skill is
    archived, the project is, or the organisation switched these skills off (ADR 0362 §7)."""
    if not scoped_skills.own_skills_allowed(organisation):
        raise conflict("the organisation switched off the skills of projects and people")
    if skill.status != "active":
        raise conflict(f"`{skill.slug}` is archived: it is not shared")
    if project is not None and project.status == "archived":
        raise conflict(f"project `{project.slug}` is archived: it takes no new skill")
    version = (
        await session.execute(
            select(ScopedSkillVersion).where(
                ScopedSkillVersion.skill_id == skill.id, ScopedSkillVersion.version == number
            )
        )
    ).scalar_one_or_none()
    if version is None:
        raise not_found("Skill version", f"{skill.id}@{number}")
    await _refuse_taken(session, organisation, skill.slug, project)
    if project is None:
        try:
            _, copy = await publish_version(session, principal, organisation, dict(version.files), None)
        except IntegrityError as error:  # two copies of the same name raced
            raise conflict(_taken(skill.slug, None)) from error
        # One published between the check and here would have made this its next version: rolled back.
        if copy.version != 1:
            raise conflict(_taken(skill.slug, None))
    else:
        await scoped_skills.publish(
            session,
            principal,
            organisation,
            scope=PROJECT,
            project=project,
            files=dict(version.files),
        )


async def pending_of(session: AsyncSession, skill_id: str) -> SkillShareRequest | None:
    query = select(SkillShareRequest).where(
        SkillShareRequest.skill_id == skill_id, SkillShareRequest.status == PENDING
    )
    return (await session.execute(query)).scalar_one_or_none()


def _details(request: SkillShareRequest, project: str | None) -> dict[str, object]:
    """What the audit says of a request: never a name of the skill, nor what was written."""
    return {
        "request": request.id,
        "scope": request.target_scope,
        "project": project,
        "version": request.version,
    }


async def share(
    session: AsyncSession,
    principal: Principal,
    organisation: Organization,
    skill: ScopedSkill,
    body: SkillShareAsk,
) -> SkillShareRequest:
    """Copies the latest version at once, or asks for it. The caller checked `may_edit` on `skill`."""
    if await pending_of(session, skill.id) is not None:
        raise conflict("a request to share this skill is already waiting: withdraw it first")
    project = (
        await scoped_skills.project_read(session, principal, organisation, body.project)
        if body.project
        else None
    )
    if not scoped_skills.own_skills_allowed(organisation) or skill.status != "active":
        raise conflict("an archived skill, or one the organisation switched off, is not shared")
    number = int(
        await session.scalar(
            select(func.max(ScopedSkillVersion.version)).where(ScopedSkillVersion.skill_id == skill.id)
        )
        or 0
    )
    at_once = may_write_there(principal, organisation.slug, body.scope, body.project)
    if at_once:
        await _copy(session, principal, organisation, skill, number, project)
    else:
        await _refuse_taken(session, organisation, skill.slug, project)
    request = SkillShareRequest(
        org_id=organisation.id,
        skill_id=skill.id,
        version=number,
        target_scope=body.scope,
        project_id=project.id if project else None,
        asked_by=principal.user_id,
        message=body.message,
        status=ACCEPTED if at_once else PENDING,
        decided_by=principal.user_id if at_once else None,
        decided_at=utcnow() if at_once else None,
    )
    session.add(request)
    await session.flush()
    await record(
        session,
        principal,
        "skill.share",
        org_id=organisation.id,
        target_type="scoped_skill",
        target_id=skill.id,
        status=request.status,
        **_details(request, body.project),
    )
    return request


def _decides(principal: Principal, organisation: Organization) -> ColumnElement[bool]:
    """The requests whose destination the caller writes."""
    org = organisation.slug
    if not scoped_skills.is_person(principal):
        return false()
    clauses = []
    if principal.can(Permission.AGENT_MANAGE, org):
        clauses.append(SkillShareRequest.target_scope == ORG)
    projects = select(Project.id).where(Project.org_id == organisation.id)
    if not principal.can(Permission.AGENT_PROJECT_MANAGE, org):
        held = [key.split("/", 1)[1] for key in principal.project_roles if key.startswith(f"{org}/")]
        projects = projects.where(
            Project.slug.in_(
                [slug for slug in held if principal.can(Permission.AGENT_PROJECT_MANAGE, org, slug)]
            )
        )
    clauses.append(
        and_(SkillShareRequest.target_scope == PROJECT, SkillShareRequest.project_id.in_(projects))
    )
    return or_(*clauses)


def visible_clause(principal: Principal, organisation: Organization) -> ColumnElement[bool]:
    """The requests the caller made, and the pending ones they may decide."""
    if principal.credential == "frame":
        return false()
    return and_(
        SkillShareRequest.org_id == organisation.id,
        or_(
            SkillShareRequest.asked_by == principal.user_id,
            and_(SkillShareRequest.status == PENDING, _decides(principal, organisation)),
        ),
    )


async def visible(
    session: AsyncSession, principal: Principal, organisation: Organization, request_id: str
) -> SkillShareRequest:
    """The request, or a 404 for a missing one and a forbidden one alike."""
    query = select(SkillShareRequest).where(
        SkillShareRequest.id == request_id, visible_clause(principal, organisation)
    )
    request = (await session.execute(query)).scalar_one_or_none()
    if request is None:
        raise not_found("Skill share request", request_id)
    return request


async def decide(
    session: AsyncSession,
    principal: Principal,
    organisation: Organization,
    request_id: str,
    body: SkillShareDecision,
) -> SkillShareRequest:
    """Accepted or refused by whoever writes at the destination, withdrawn by whoever asked or may edit the
    skill (a project's has several owners, and its one request would block them all); once. Who decided it
    keeps the 409 of a decided request, without reading it any more."""
    if principal.credential == "frame":
        raise not_found("Skill share request", request_id)
    query = (
        select(SkillShareRequest)
        .where(SkillShareRequest.id == request_id, SkillShareRequest.org_id == organisation.id)
        .with_for_update()
    )
    request = (await session.execute(query)).scalar_one_or_none()
    skill = await session.get(ScopedSkill, request.skill_id) if request else None
    if request is None or skill is None:
        raise not_found("Skill share request", request_id)
    source = await session.get(Project, skill.project_id) if skill.project_id else None
    edits = scoped_skills.may_edit(principal, organisation.slug, skill, source.slug if source else None)
    project = await session.get(Project, request.project_id) if request.project_id else None
    slug = project.slug if project else None
    asked = request.asked_by == principal.user_id
    decides = may_write_there(principal, organisation.slug, request.target_scope, slug)
    if not (asked or edits or decides):
        raise not_found("Skill share request", request_id)
    if body.status == "withdrawn":
        if not (asked or edits) or not scoped_skills.is_person(principal):
            raise forbidden("only whoever asked, or may edit the skill, withdraws a request")
    elif not decides:
        raise forbidden("deciding a request needs the right to write at its destination")
    if request.status != PENDING:
        raise conflict(f"this request was already {request.status}")
    if body.status == ACCEPTED:
        await _copy(session, principal, organisation, skill, request.version, project)
    request.status = body.status
    request.decided_by = principal.user_id
    request.decided_at = utcnow()
    request.reason = (body.reason or "").strip() or None
    await session.flush()
    await record(
        session,
        principal,
        "skill.share.decide",
        org_id=organisation.id,
        target_type="scoped_skill",
        target_id=request.skill_id,
        status=request.status,
        **_details(request, slug),
    )
    return request


async def dtos(
    session: AsyncSession,
    principal: Principal,
    organisation: Organization,
    requests: list[SkillShareRequest],
    *,
    files: bool = False,
) -> list[SkillShareRequestDto]:
    """`files`: on the read of one request, to whoever may decide it while it is pending, or who still reads
    the skill. Names are display names, never an address."""
    if not requests:
        return []
    org = organisation.slug
    skills = {
        skill.id: skill
        for skill in await session.scalars(
            select(ScopedSkill).where(ScopedSkill.id.in_([r.skill_id for r in requests]))
        )
    }
    projects = {
        project.id: project.slug
        for project in await session.scalars(
            select(Project).where(Project.id.in_([r.project_id for r in requests if r.project_id]))
        )
    }
    people = [i for r in requests for i in (r.asked_by, r.decided_by) if i]
    rows = await session.execute(select(User.id, User.display_name).where(User.id.in_(people)))
    names = {user_id: name for user_id, name in rows.tuples() if name and "@" not in name}
    out = []
    for request in requests:
        skill = skills[request.skill_id]
        slug = projects.get(request.project_id or "")
        may_decide = request.status == PENDING and may_write_there(principal, org, request.target_scope, slug)
        reads = await scoped_skills.readable(session, principal, organisation, skill.id) is not None
        content = None
        if files and (may_decide or reads):
            content = await session.scalar(
                select(ScopedSkillVersion.files).where(
                    ScopedSkillVersion.skill_id == skill.id, ScopedSkillVersion.version == request.version
                )
            )
        out.append(
            SkillShareRequestDto(
                id=request.id,
                # Somebody else's skill has no page for the caller: its id leads nowhere.
                skill_id=skill.id if reads else None,
                skill_name=skill.slug,
                version=request.version,
                scope=request.target_scope,
                project=slug,
                asked_by=names.get(request.asked_by or ""),
                message=request.message,
                status=request.status,
                asked_at=request.created_at,
                decided_by=names.get(request.decided_by or ""),
                decided_at=request.decided_at,
                reason=request.reason,
                may_decide=may_decide,
                files=content,
            )
        )
    return out
