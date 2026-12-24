# SPDX-License-Identifier: Apache-2.0
"""The skills a discussion may use, and the organisation's two switches (S109-05, ADR 0362 §7 and §11)."""

from __future__ import annotations

from fastapi import APIRouter
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..audit import record
from ..db.models import Organization, Project, ScopedSkill
from ..deps import Db, Me
from ..errors import forbidden
from ..rbac import Permission, Principal
from ..schemas.skills_of_ask import (
    AskSkillSettings,
    AskSkillSwitches,
    UsableSkill,
    UsableSkillGroup,
    UsableSkillQuery,
    UsableSkills,
)
from ..services.agent_governance import is_member
from ..services.organisations import organisation_by_slug
from ..services.scoped_skills import own_skills_allowed
from ..services.spaces import listed
from ..services.usable_skills import SETTINGS_KEY, automatic_allowed, usable

router = APIRouter(tags=["skills-of-ask"])


def _member(principal: Principal, org: str) -> None:
    if not is_member(principal, org):
        raise forbidden(f"the skills of {org} are for its members")


@router.post("/orgs/{org}/usable-skills", operation_id="listUsableSkills")
async def list_usable_skills(org: str, body: UsableSkillQuery, session: Db, principal: Me) -> UsableSkills:
    # A POST that writes nothing: what is typed stays out of addresses and logs (ADR 0266).
    _member(principal, org)
    organisation = await organisation_by_slug(session, org)
    # The discussion's project only orders the answer: one the caller cannot read, or none, changes nothing.
    about = None
    if body.project:
        about = (
            (
                await session.execute(
                    select(Project).where(
                        Project.org_id == organisation.id,
                        or_(Project.id == body.project, Project.slug == body.project),
                        listed(),
                    )
                )
            )
            .scalars()
            .first()
        )
    groups = await usable(session, principal, organisation, words=body.q, project=about, limit=body.limit)
    return UsableSkills(
        groups=[
            UsableSkillGroup(
                scope=scope,
                items=[
                    UsableSkill(
                        id=one.id,
                        name=one.name,
                        description=one.description,
                        scope=scope,
                        project=one.project,
                        version=one.version,
                    )
                    for one in items
                ],
                more=more,
            )
            for scope, items, more in groups
        ]
    )


async def _settings(
    session: AsyncSession, principal: Principal, organisation: Organization
) -> AskSkillSettings:
    counts: dict[str, int] = {}
    if principal.can(Permission.AGENT_MANAGE, organisation.slug):
        # A total per scope: never whose, never what.
        rows = await session.execute(
            select(ScopedSkill.scope, func.count())
            .where(ScopedSkill.org_id == organisation.id)
            .group_by(ScopedSkill.scope)
        )
        counts = {"personal": 0, "project": 0} | dict(rows.tuples().all())
    return AskSkillSettings(
        own_skills=own_skills_allowed(organisation),
        automatic=automatic_allowed(organisation),
        personal_count=counts.get("personal"),
        project_count=counts.get("project"),
    )


@router.get("/orgs/{org}/ask-skills", operation_id="getAskSkillSettings")
async def get_ask_skill_settings(org: str, session: Db, principal: Me) -> AskSkillSettings:
    _member(principal, org)
    return await _settings(session, principal, await organisation_by_slug(session, org))


@router.put("/orgs/{org}/ask-skills", operation_id="putAskSkillSettings")
async def put_ask_skill_settings(
    org: str, body: AskSkillSwitches, session: Db, principal: Me
) -> AskSkillSettings:
    if not principal.can(Permission.AGENT_MANAGE, org):
        raise forbidden(f"the skills of {org}'s discussions are set by its administrators")
    organisation = await organisation_by_slug(session, org)
    organisation.settings = {**(organisation.settings or {}), SETTINGS_KEY: body.model_dump()}
    await record(
        session,
        principal,
        "ask_skills.update",
        org_id=organisation.id,
        target_type="organisation",
        target_id=organisation.id,
        **body.model_dump(),
    )
    return await _settings(session, principal, organisation)
