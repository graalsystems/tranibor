# SPDX-License-Identifier: Apache-2.0
"""The skills a person may use in a discussion (S109-05, ADR 0362): their own, those of the projects they
read, and the organisation's library. The ONLY place that joins the library (`skills`) and the two others
(`scoped_skills`): everything else that finds a library skill cannot find one of these.

Read under the person's rights at the moment of the call. Missing, forbidden, archived, switched off and
unapproved are one answer: nothing. An embed's token uses none."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Final

from sqlalchemy import Select, case, false, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..db.models import (
    Organization,
    Project,
    ScopedSkill,
    ScopedSkillVersion,
    Skill,
    SkillVersion,
)
from ..rbac import Permission, Principal
from .agent_governance import is_member
from .scoped_skills import own_skills_allowed
from .spaces import listed

SCOPES: Final = ("personal", "project", "org")
#: The key of the organisation's settings that holds its two switches.
SETTINGS_KEY: Final = "ask_skills"


@dataclass(frozen=True)
class Usable:
    id: str
    name: str
    description: str | None
    #: `personal`, `project` or `org`.
    scope: str
    #: A project's skill: its slug.
    project: str | None
    version: int
    digest: str
    #: Read by `usable_skill` only.
    files: dict[str, str] = field(default_factory=dict)


def automatic_allowed(organisation: Organization) -> bool:
    """Whether Ask may pick a skill by itself (ADR 0362 §7)."""
    return bool(((organisation.settings or {}).get(SETTINGS_KEY) or {}).get("automatic", True))


async def _readable_projects(
    session: AsyncSession, principal: Principal, organisation: Organization
) -> dict[str, str]:
    rows = await session.execute(
        select(Project.id, Project.slug).where(
            Project.org_id == organisation.id, Project.status != "archived", listed()
        )
    )
    return {
        i: slug
        for i, slug in rows.tuples()
        if principal.can(Permission.PROJECT_READ, organisation.slug, slug)
    }


def _scoped(organisation: Organization, *, files: bool) -> Select[Any]:
    """The active skills of projects and people, at their latest version."""
    latest = (
        select(ScopedSkillVersion.skill_id, func.max(ScopedSkillVersion.version).label("version"))
        .where(ScopedSkillVersion.org_id == organisation.id)
        .group_by(ScopedSkillVersion.skill_id)
        .subquery()
    )
    columns: list[Any] = [
        ScopedSkill.id,
        ScopedSkill.slug,
        ScopedSkill.description,
        ScopedSkill.scope,
        ScopedSkill.project_id,
        ScopedSkillVersion.version,
        ScopedSkillVersion.digest,
    ]
    if files:
        columns.append(ScopedSkillVersion.files)
    return (
        select(*columns)
        .join(latest, latest.c.skill_id == ScopedSkill.id)
        .join(
            ScopedSkillVersion,
            (ScopedSkillVersion.skill_id == ScopedSkill.id)
            & (ScopedSkillVersion.version == latest.c.version),
        )
        .where(ScopedSkill.org_id == organisation.id, ScopedSkill.status == "active")
    )


def _library(organisation: Organization, *, files: bool) -> Select[Any]:
    """The active skills of the library, at their latest APPROVED version."""
    latest = (
        select(SkillVersion.skill_id, func.max(SkillVersion.version).label("version"))
        .where(SkillVersion.org_id == organisation.id, SkillVersion.review_status == "approved")
        .group_by(SkillVersion.skill_id)
        .subquery()
    )
    columns: list[Any] = [Skill.id, Skill.slug, Skill.description, SkillVersion.version, SkillVersion.digest]
    if files:
        columns.append(SkillVersion.files)
    return (
        select(*columns)
        .join(latest, latest.c.skill_id == Skill.id)
        .join(SkillVersion, (SkillVersion.skill_id == Skill.id) & (SkillVersion.version == latest.c.version))
        .where(Skill.org_id == organisation.id, Skill.status == "active")
    )


def _reads_library(principal: Principal, organisation: Organization) -> bool:
    """The library's own rule (`skill_views.require_skill_reader`)."""
    return principal.can(Permission.PROJECT_READ, organisation.slug)


def _uses_skills(principal: Principal, organisation: Organization) -> bool:
    return principal.credential != "frame" and is_member(principal, organisation.slug)


def _item(row: Any, scope: str, projects: dict[str, str]) -> Usable:
    return Usable(
        id=row.id,
        name=row.slug,
        description=row.description,
        scope=scope,
        project=projects.get(row.project_id) if scope == "project" else None,
        version=row.version,
        digest=row.digest,
        files=dict(getattr(row, "files", None) or {}),
    )


def _matching(statement: Select[Any], model: type[Skill] | type[ScopedSkill], words: str) -> Select[Any]:
    wanted = words.strip().lower()
    if not wanted:
        return statement
    return statement.where(
        or_(
            func.lower(model.slug).contains(wanted, autoescape=True),
            func.lower(func.coalesce(model.description, "")).contains(wanted, autoescape=True),
        )
    )


async def usable(
    session: AsyncSession,
    principal: Principal,
    organisation: Organization,
    *,
    words: str = "",
    project: Project | None = None,
    limit: int = 20,
    only_project: bool = False,
) -> list[tuple[str, list[Usable], bool]]:
    """`(scope, skills, more)`, in the order personal, project, organisation; a group with nothing is left
    out. `project` is the discussion's: its skills come first, and with `only_project` no other project's are
    listed (what Ask is told)."""
    if not _uses_skills(principal, organisation):
        return []
    queries: list[tuple[str, Select[Any]]] = []
    projects: dict[str, str] = {}
    if own_skills_allowed(organisation):
        mine = _scoped(organisation, files=False).where(
            ScopedSkill.scope == "personal", ScopedSkill.owner_id == principal.user_id
        )
        queries.append(("personal", _matching(mine, ScopedSkill, words).order_by(ScopedSkill.slug)))
        projects = await _readable_projects(session, principal, organisation)
        if only_project:
            projects = {i: s for i, s in projects.items() if project is not None and i == project.id}
        theirs = _scoped(organisation, files=False).where(
            ScopedSkill.scope == "project",
            ScopedSkill.project_id.in_(list(projects)) if projects else false(),
        )
        first = case((ScopedSkill.project_id == (project.id if project else ""), 0), else_=1)
        queries.append(
            (
                "project",
                _matching(theirs, ScopedSkill, words).order_by(first, ScopedSkill.slug, ScopedSkill.id),
            )
        )
    if _reads_library(principal, organisation):
        library = _matching(_library(organisation, files=False), Skill, words)
        queries.append(("org", library.order_by(Skill.slug)))
    groups: list[tuple[str, list[Usable], bool]] = []
    for scope, statement in queries:
        rows = (await session.execute(statement.limit(limit + 1))).all()
        if rows:
            groups.append((scope, [_item(row, scope, projects) for row in rows[:limit]], len(rows) > limit))
    return groups


async def usable_skill(
    session: AsyncSession, principal: Principal, organisation: Organization, skill_id: str
) -> Usable | None:
    """One skill with its files, or `None`."""
    if not _uses_skills(principal, organisation) or not skill_id:
        return None
    if _reads_library(principal, organisation):
        row = (await session.execute(_library(organisation, files=True).where(Skill.id == skill_id))).first()
        if row is not None:
            return _item(row, "org", {})
    if not own_skills_allowed(organisation):
        return None
    row = (await session.execute(_scoped(organisation, files=True).where(ScopedSkill.id == skill_id))).first()
    if row is None:
        return None
    if row.scope == "personal":
        mine = await session.scalar(select(ScopedSkill.owner_id).where(ScopedSkill.id == skill_id))
        return _item(row, "personal", {}) if mine == principal.user_id else None
    projects = await _readable_projects(session, principal, organisation)
    return _item(row, "project", projects) if row.project_id in projects else None
