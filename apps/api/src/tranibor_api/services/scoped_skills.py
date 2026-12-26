# SPDX-License-Identifier: Apache-2.0
"""The skills of a project and of a person (S109-03, ADR 0362): who reads them, who writes them.

They live apart from the organisation's library (§2): no agent, run, catalogue or plugin lookup finds one.
What a version must satisfy, and the gate it passes, are the library's (`services.skills`); one the gate finds
`high` is refused and nothing is stored (§3).

A personal skill is its owner's alone: to anybody else, an administrator included, it does not exist. A
project's is read by whoever reads the project and written by who manages its agents (`project_owner`).
Writing is a person's gesture: a machine account and an embed token write nothing, and an embed token reads
nothing either.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Literal

from sqlalchemy import ColumnElement, and_, delete, false, func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_core import utcnow

from ..audit import record
from ..db.models import Membership, Organization, Project, ScopedSkill, ScopedSkillVersion, SkillShareRequest
from ..db.session import in_platform_scope
from ..errors import conflict, forbidden, not_found, unprocessable
from ..rbac import Permission, Principal
from .agent_governance import is_member
from .skills import SkillRefused, assess_version, digest, validate
from .spaces import is_space, listed

PERSONAL, PROJECT = "personal", "project"
ScopeName = Literal["personal", "project"]
#: The organisation's setting these skills are switched by (`settings["ask_skills"]["own_skills"]`).
SETTINGS_KEY = "ask_skills"
#: How long a person's skills wait for them after their last membership ended (ADR 0362).
KEPT_AFTER_LEAVING_DAYS = 30


def own_skills_allowed(organisation: Organization) -> bool:
    """Whether projects and people may have their own skills (ADR 0362 §7); on unless switched off."""
    written = (organisation.settings or {}).get(SETTINGS_KEY)
    return bool(written.get("own_skills", True)) if isinstance(written, dict) else True


def is_person(principal: Principal) -> bool:
    """A person, not a machine account nor the embedded component's token."""
    return principal.kind == "user" and principal.credential != "frame"


def may_edit(principal: Principal, org: str, skill: ScopedSkill, project_slug: str | None) -> bool:
    """Whether the caller publishes, archives, deletes and shares it."""
    if not is_person(principal):
        return False
    if skill.scope == PERSONAL:
        return skill.owner_id == principal.user_id and is_member(principal, org)
    return project_slug is not None and principal.can(Permission.AGENT_PROJECT_MANAGE, org, project_slug)


def _projects_read(principal: Principal, organisation: Organization) -> ColumnElement[bool]:
    """The organisation's projects the caller reads, never a space."""
    org = organisation.slug
    clauses = [Project.org_id == organisation.id, listed()]
    if not principal.can(Permission.PROJECT_READ, org):
        held = [key.split("/", 1)[1] for key in principal.project_roles if key.startswith(f"{org}/")]
        clauses.append(
            Project.slug.in_([slug for slug in held if principal.can(Permission.PROJECT_READ, org, slug)])
        )
    return and_(*clauses)


def readable_clause(principal: Principal, organisation: Organization) -> ColumnElement[bool]:
    """The condition on `ScopedSkill` for what the caller reads: their own, and those of the projects they
    read. The one definition: a list and a lookup by id both use it."""
    if principal.credential == "frame":
        return false()
    projects = select(Project.id).where(_projects_read(principal, organisation))
    clauses = [and_(ScopedSkill.scope == PROJECT, ScopedSkill.project_id.in_(projects))]
    if is_member(principal, organisation.slug):
        clauses.append(and_(ScopedSkill.scope == PERSONAL, ScopedSkill.owner_id == principal.user_id))
    return and_(ScopedSkill.org_id == organisation.id, or_(*clauses))


async def readable(
    session: AsyncSession, principal: Principal, organisation: Organization, skill_id: str
) -> ScopedSkill | None:
    """The skill, or `None` for a missing one and a forbidden one alike."""
    query = select(ScopedSkill).where(ScopedSkill.id == skill_id, readable_clause(principal, organisation))
    return (await session.execute(query)).scalar_one_or_none()


async def project_read(
    session: AsyncSession, principal: Principal, organisation: Organization, slug: str
) -> Project:
    """The project with this slug that the caller reads; 404 for a missing one and a forbidden one alike."""
    query = select(Project).where(Project.slug == slug, _projects_read(principal, organisation))
    project = (await session.execute(query)).scalar_one_or_none()
    if project is None or principal.credential == "frame":
        raise not_found("Project", f"{organisation.slug}/{slug}")
    return project


async def named(
    session: AsyncSession,
    organisation: Organization,
    *,
    scope: str,
    project: Project | None,
    owner_id: str | None,
    name: str,
) -> ScopedSkill | None:
    """The skill of that name that this owner already has: the project, or the person."""
    whose = (
        ScopedSkill.project_id == project.id
        if scope == PROJECT and project is not None
        else ScopedSkill.owner_id == owner_id
    )
    query = select(ScopedSkill).where(
        ScopedSkill.org_id == organisation.id, ScopedSkill.scope == scope, ScopedSkill.slug == name, whose
    )
    return (await session.execute(query)).scalar_one_or_none()


def _require_writer(
    principal: Principal,
    organisation: Organization,
    scope: str,
    project: Project | None,
    skill: ScopedSkill | None,
) -> None:
    org = organisation.slug
    if not is_member(principal, org):
        raise forbidden(f"writing a skill in {org} requires being a member of it")
    if skill is not None and (
        skill.org_id != organisation.id
        or skill.scope != scope
        or skill.project_id != (project.id if project else None)
        or (skill.scope == PERSONAL and skill.owner_id != principal.user_id)
    ):
        raise not_found("Skill", skill.id)
    if scope == PROJECT:
        if (
            project is None
            or project.org_id != organisation.id
            or is_space(project)
            or not principal.can(Permission.PROJECT_READ, org, project.slug)
        ):
            raise not_found("Project", f"{org}/{project.slug if project else ''}")
    elif scope != PERSONAL or project is not None:
        raise unprocessable("`project` goes with `scope: project`, and only with it")
    if not is_person(principal):
        raise forbidden("a skill is written by a person, not by a machine account or an embed token")
    if project is not None and not principal.can(Permission.AGENT_PROJECT_MANAGE, org, project.slug):
        raise forbidden(f"writing a skill of `{project.slug}` needs the project_owner role there")


async def publish(
    session: AsyncSession,
    principal: Principal,
    organisation: Organization,
    *,
    scope: str,
    project: Project | None,
    files: dict[str, str],
    skill: ScopedSkill | None = None,
    executables: list[str] | None = None,
) -> tuple[ScopedSkill, ScopedSkillVersion]:
    """Creates the skill (version 1), or publishes the next version of `skill`; never a rewrite. Checks the
    right, the organisation's switch and the gate before anything is stored."""
    _require_writer(principal, organisation, scope, project, skill)
    if not own_skills_allowed(organisation):
        raise conflict("the organisation switched off the skills of projects and people")
    try:
        head = validate(files, skill.slug if skill else None)
    except SkillRefused as refusal:
        raise unprocessable(str(refusal)) from refusal
    owner_id = principal.user_id if scope == PERSONAL else None
    taken = f"a skill `{head.name}` already exists here: publish its next version instead"
    if skill is None and await named(
        session, organisation, scope=scope, project=project, owner_id=owner_id, name=head.name
    ):
        raise conflict(taken)
    assessment = await assess_version(files, executables=executables)
    if assessment.risk == "high":
        raise unprocessable(
            "this version is assessed high risk: it is not stored. An administrator may publish it in the "
            "organisation's library, where a second person reviews it",
            extra={"findings": assessment.findings_as_dicts()},
        )
    if skill is None:
        skill = ScopedSkill(
            org_id=organisation.id,
            scope=scope,
            project_id=project.id if project else None,
            owner_id=owner_id,
            slug=head.name,
            status="active",
        )
        try:
            async with session.begin_nested():
                session.add(skill)
                await session.flush()
        except IntegrityError as error:  # two creations of the same name raced
            raise conflict(taken) from error
    skill.description = head.description
    skill.updated_at = utcnow()
    latest = await session.scalar(
        select(func.max(ScopedSkillVersion.version)).where(ScopedSkillVersion.skill_id == skill.id)
    )
    version = ScopedSkillVersion(
        skill_id=skill.id,
        org_id=organisation.id,
        version=int(latest or 0) + 1,
        files=dict(files),
        digest=digest(files),
        created_by=principal.user_id,
        risk=assessment.risk,
        findings=assessment.findings_as_dicts(),
    )
    session.add(version)
    await session.flush()
    await _audit(session, principal, "publish", skill, project, version=version.version, risk=version.risk)
    return skill, version


async def _audit(
    session: AsyncSession,
    principal: Principal,
    what: str,
    skill: ScopedSkill,
    project: Project | None,
    **payload: object,
) -> None:
    """`skill.scoped.<what>`. A project's skill is named; a personal one gives no name and no content."""
    if project is not None:
        payload.update(name=skill.slug, project=project.slug)
    await record(
        session,
        principal,
        f"skill.scoped.{what}",
        org_id=skill.org_id,
        target_type="scoped_skill",
        target_id=skill.id,
        scope=skill.scope,
        **payload,
    )


async def set_status(
    session: AsyncSession, principal: Principal, skill: ScopedSkill, project: Project | None, status: str
) -> None:
    """Archives it or brings it back; the caller checked `may_edit`."""
    skill.status = status
    skill.updated_at = utcnow()
    await session.flush()
    await _audit(session, principal, "archive", skill, project, archived=status == "archived")


async def remove(
    session: AsyncSession, principal: Principal, skill: ScopedSkill, project: Project | None
) -> None:
    """Deletes it with its versions and share requests (they cascade); the caller checked `may_edit`."""
    await _audit(session, principal, "delete", skill, project)
    await session.execute(delete(ScopedSkill).where(ScopedSkill.id == skill.id))


def _owner_is_member() -> ColumnElement[bool]:
    return (
        select(Membership.id)
        .where(Membership.org_id == ScopedSkill.org_id, Membership.user_id == ScopedSkill.owner_id)
        .exists()
    )


async def _date(session: AsyncSession, moment: datetime | None, *which: ColumnElement[bool]) -> None:
    """Writes when their owner left on these personal skills; `None` once they are back. `updated_at`, when
    the skill was last written, is handed back as it was."""
    await session.execute(
        update(ScopedSkill)
        .where(ScopedSkill.scope == PERSONAL, *which)
        .values(owner_left_at=moment, updated_at=ScopedSkill.updated_at)
        .execution_options(synchronize_session=False)
    )


async def _left(session: AsyncSession, now: datetime, *which: ColumnElement[bool]) -> None:
    """Dates those of these personal skills whose owner is no member any more, and withdraws what waits to be
    shared of them: whoever may decide a request reads the skill it names."""
    gone = (ScopedSkill.scope == PERSONAL, ~_owner_is_member(), *which)
    await session.execute(
        update(SkillShareRequest)
        .where(
            SkillShareRequest.status == "pending",
            SkillShareRequest.skill_id.in_(select(ScopedSkill.id).where(*gone)),
        )
        .values(status="withdrawn", decided_at=now)
        .execution_options(synchronize_session=False)
    )
    await _date(session, now, *gone)


async def forget_person(session: AsyncSession, org_id: str, user_id: str) -> None:
    """Starts the delay on the person's skills of the organisation once their last membership there ended
    (`purge_left` deletes them after it); nothing while they hold one. Each departure starts it again.
    Platform scope: whoever ends a membership may see only part of them."""
    async with in_platform_scope(session):
        await _left(session, utcnow(), ScopedSkill.org_id == org_id, ScopedSkill.owner_id == user_id)


async def purge_left(session: AsyncSession, now: datetime) -> int:
    """Deletes the personal skills whose owner has held no membership of the organisation for
    `KEPT_AFTER_LEAVING_DAYS`; how many went. Until then nobody reads them, and an owner who is back finds
    them.

    Two cases are settled first: a skill whose owner is back forgets its date; one whose owner left by a way
    that says nothing (a project deleted with the last membership, an account merged into another that had the
    same name) is dated now, and waits its whole delay from here."""
    await _date(session, None, ScopedSkill.owner_left_at.is_not(None), _owner_is_member())
    await _left(session, now, ScopedSkill.owner_left_at.is_(None))
    gone = await session.scalars(
        delete(ScopedSkill)
        .where(
            ScopedSkill.scope == PERSONAL,
            ScopedSkill.owner_left_at < now - timedelta(days=KEPT_AFTER_LEAVING_DAYS),
            ~_owner_is_member(),
        )
        .returning(ScopedSkill.id)
        .execution_options(synchronize_session=False)
    )
    return len(list(gone))
