# SPDX-License-Identifier: Apache-2.0
"""The skills of a project and of a person (S109-03, ADR 0362) and their sharing (S109-04). Who reads and
writes them is `services.scoped_skills`' and `services.skill_shares`'; a skill or a request the caller
does not read answers like a missing one."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Path, Query, Request, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import defer

from ..db.models import (
    Organization,
    Project,
    ScopedSkill,
    ScopedSkillVersion,
    SkillShareRequest,
    User,
)
from ..deps import Db, Me, Pagination
from ..errors import forbidden, not_found, unprocessable
from ..keyset import keyset_page
from ..rbac import Principal
from ..schemas import SkillFiles, SkillFinding, SkillVersionDto
from ..schemas.skills_of_ask import (
    ScopedSkillCreate,
    ScopedSkillDto,
    ScopedSkillPage,
    ScopedSkillScope,
    ScopedSkillUpdate,
    SkillShareAsk,
    SkillShareDecision,
    SkillShareRequestDto,
    SkillShareRequestPage,
    SkillShareStatus,
)
from ..services import scoped_skills, skill_shares
from ..services.agent_governance import is_member
from ..services.organisations import organisation_by_slug
from ..services.skills import SkillRefused, read_zip, validate

router = APIRouter(tags=["skills-of-ask"])

#: An archive bigger than this does not need to be opened to be refused.
ARCHIVE_MAX = 8 * 1024 * 1024
VersionNumber = Annotated[int, Path(ge=1)]


async def _members_organisation(session: AsyncSession, principal: Principal, org: str) -> Organization:
    if not is_member(principal, org):
        raise forbidden(f"the skills of {org} are its members'")
    return await organisation_by_slug(session, org)


async def _skill(
    session: AsyncSession, principal: Principal, organisation: Organization, skill_id: str
) -> tuple[ScopedSkill, Project | None]:
    skill = await scoped_skills.readable(session, principal, organisation, skill_id)
    if skill is None:
        raise not_found("Skill", skill_id)
    return skill, await session.get(Project, skill.project_id) if skill.project_id else None


async def _editable(
    session: AsyncSession, principal: Principal, organisation: Organization, skill_id: str
) -> tuple[ScopedSkill, Project | None]:
    skill, project = await _skill(session, principal, organisation, skill_id)
    if not scoped_skills.may_edit(principal, organisation.slug, skill, project.slug if project else None):
        raise forbidden(
            "changing a project's skill needs the project_owner role there, in a session of yours"
        )
    return skill, project


async def _names(session: AsyncSession, ids: set[str]) -> dict[str, str]:
    """Display names by user id; an address is never one."""
    rows = await session.execute(select(User.id, User.display_name).where(User.id.in_(ids)))
    return {user_id: name for user_id, name in rows.tuples() if name and "@" not in name}


def _version_dto(
    version: ScopedSkillVersion, names: dict[str, str], *, files: bool = False
) -> SkillVersionDto:
    return SkillVersionDto(
        version=version.version,
        digest=version.digest,
        created_by=names.get(version.created_by or ""),
        created_at=version.created_at,
        files=version.files if files else None,
        risk=version.risk,
        review_status="approved",
        findings=[SkillFinding.model_validate(f) for f in version.findings or []],
    )


def _dto(
    principal: Principal, org: str, skill: ScopedSkill, project: str | None, latest: int
) -> ScopedSkillDto:
    return ScopedSkillDto(
        id=skill.id,
        name=skill.slug,
        description=skill.description,
        scope=skill.scope,
        project=project,
        status=skill.status,
        latest_version=latest,
        may_edit=scoped_skills.may_edit(principal, org, skill, project),
        updated_at=skill.updated_at,
    )


async def _detail(
    session: AsyncSession,
    principal: Principal,
    organisation: Organization,
    skill: ScopedSkill,
    project: Project | None,
) -> ScopedSkillDto:
    """One skill with its versions, newest first, without their files."""
    versions = list(
        await session.scalars(
            select(ScopedSkillVersion)
            .where(ScopedSkillVersion.skill_id == skill.id)
            .order_by(ScopedSkillVersion.version.desc())
            .options(defer(ScopedSkillVersion.files, raiseload=True))
        )
    )
    names = await _names(session, {v.created_by for v in versions if v.created_by})
    dto = _dto(
        principal,
        organisation.slug,
        skill,
        project.slug if project else None,
        versions[0].version if versions else 0,
    )
    dto.versions = [_version_dto(v, names) for v in versions]
    if dto.may_edit and (pending := await skill_shares.pending_of(session, skill.id)) is not None:
        (dto.share_request,) = await skill_shares.dtos(session, principal, organisation, [pending])
    return dto


@router.get("/orgs/{org}/scoped-skills", response_model=ScopedSkillPage, operation_id="listScopedSkills")
async def list_scoped_skills(
    org: str,
    session: Db,
    principal: Me,
    page: Pagination,
    scope: ScopedSkillScope,
    project: Annotated[str | None, Query(max_length=200)] = None,
    archived: bool = False,
) -> ScopedSkillPage:
    """The caller's own skills, or a project's, by name, one page at a time."""
    organisation = await _members_organisation(session, principal, org)
    if (scope == "project") != (project is not None):
        raise unprocessable("`project` goes with `scope=project`, and only with it")
    query = select(ScopedSkill).where(
        scoped_skills.readable_clause(principal, organisation),
        ScopedSkill.scope == scope,
        ScopedSkill.status == ("archived" if archived else "active"),
    )
    if project is not None:
        found = await scoped_skills.project_read(session, principal, organisation, project)
        query = query.where(ScopedSkill.project_id == found.id)
    skills, meta = await keyset_page(
        session, query, sort=ScopedSkill.slug, tiebreak=ScopedSkill.id, page=page, descending=False
    )
    rows = await session.execute(
        select(ScopedSkillVersion.skill_id, func.max(ScopedSkillVersion.version))
        .where(ScopedSkillVersion.skill_id.in_([skill.id for skill in skills]))
        .group_by(ScopedSkillVersion.skill_id)
    )
    latest = dict(rows.tuples().all())
    return ScopedSkillPage(
        items=[_dto(principal, org, skill, project, int(latest.get(skill.id, 0))) for skill in skills],
        meta=meta,
    )


@router.post(
    "/orgs/{org}/scoped-skills",
    response_model=ScopedSkillDto,
    status_code=status.HTTP_201_CREATED,
    operation_id="createScopedSkill",
)
async def create_scoped_skill(
    org: str, body: ScopedSkillCreate, session: Db, principal: Me
) -> ScopedSkillDto:
    """A new skill, version 1, named by its SKILL.md."""
    organisation = await _members_organisation(session, principal, org)
    project = (
        await scoped_skills.project_read(session, principal, organisation, body.project)
        if body.project
        else None
    )
    skill, _ = await scoped_skills.publish(
        session, principal, organisation, scope=body.scope, project=project, files=body.files
    )
    return await _detail(session, principal, organisation, skill, project)


@router.post(
    "/orgs/{org}/scoped-skills/import",
    response_model=ScopedSkillDto,
    status_code=status.HTTP_201_CREATED,
    operation_id="importScopedSkill",
)
async def import_scoped_skill(
    org: str,
    request: Request,
    session: Db,
    principal: Me,
    scope: ScopedSkillScope,
    project: Annotated[str | None, Query(max_length=200)] = None,
    skill: Annotated[str | None, Query(max_length=64)] = None,
) -> ScopedSkillDto:
    """A zip archive: the skill is born, or the owner's skill of that name gets its next version. With
    `skill`, only the next version of that one."""
    organisation = await _members_organisation(session, principal, org)
    if (scope == "project") != (project is not None):
        raise unprocessable("`project` goes with `scope=project`, and only with it")
    content = await request.body()
    if len(content) > ARCHIVE_MAX:
        raise unprocessable(f"archive larger than {ARCHIVE_MAX // (1024 * 1024)} MiB")
    found = await scoped_skills.project_read(session, principal, organisation, project) if project else None
    try:
        files, executables = read_zip(content)
        name = validate(files).name
    except SkillRefused as refusal:
        raise unprocessable(str(refusal)) from refusal
    existing = await scoped_skills.named(
        session, organisation, scope=scope, project=found, owner_id=principal.user_id, name=name
    )
    if skill is not None and (existing is None or existing.id != skill):
        raise unprocessable(f"SKILL.md is named `{name}`: not the name of this skill. Nothing was published")
    published, _ = await scoped_skills.publish(
        session,
        principal,
        organisation,
        scope=scope,
        project=found,
        files=files,
        skill=existing,
        executables=executables,
    )
    return await _detail(session, principal, organisation, published, found)


@router.get(
    "/orgs/{org}/scoped-skills/{skill_id}", response_model=ScopedSkillDto, operation_id="getScopedSkill"
)
async def get_scoped_skill(org: str, skill_id: str, session: Db, principal: Me) -> ScopedSkillDto:
    organisation = await _members_organisation(session, principal, org)
    skill, project = await _skill(session, principal, organisation, skill_id)
    return await _detail(session, principal, organisation, skill, project)


@router.patch(
    "/orgs/{org}/scoped-skills/{skill_id}", response_model=ScopedSkillDto, operation_id="updateScopedSkill"
)
async def update_scoped_skill(
    org: str, skill_id: str, body: ScopedSkillUpdate, session: Db, principal: Me
) -> ScopedSkillDto:
    """Archives the skill, or brings it back."""
    organisation = await _members_organisation(session, principal, org)
    skill, project = await _editable(session, principal, organisation, skill_id)
    await scoped_skills.set_status(session, principal, skill, project, body.status)
    return await _detail(session, principal, organisation, skill, project)


@router.delete(
    "/orgs/{org}/scoped-skills/{skill_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    operation_id="deleteScopedSkill",
)
async def delete_scoped_skill(org: str, skill_id: str, session: Db, principal: Me) -> None:
    organisation = await _members_organisation(session, principal, org)
    skill, project = await _editable(session, principal, organisation, skill_id)
    await scoped_skills.remove(session, principal, skill, project)


@router.post(
    "/orgs/{org}/scoped-skills/{skill_id}/versions",
    response_model=SkillVersionDto,
    status_code=status.HTTP_201_CREATED,
    operation_id="publishScopedSkillVersion",
)
async def publish_scoped_skill_version(
    org: str, skill_id: str, body: SkillFiles, session: Db, principal: Me
) -> SkillVersionDto:
    organisation = await _members_organisation(session, principal, org)
    skill, project = await _editable(session, principal, organisation, skill_id)
    _, version = await scoped_skills.publish(
        session,
        principal,
        organisation,
        scope=skill.scope,
        project=project,
        files=body.files,
        skill=skill,
    )
    return _version_dto(version, await _names(session, {principal.user_id}))


@router.get(
    "/orgs/{org}/scoped-skills/{skill_id}/versions/{version}",
    response_model=SkillVersionDto,
    operation_id="getScopedSkillVersion",
)
async def get_scoped_skill_version(
    org: str, skill_id: str, version: VersionNumber, session: Db, principal: Me
) -> SkillVersionDto:
    organisation = await _members_organisation(session, principal, org)
    skill, _ = await _skill(session, principal, organisation, skill_id)
    row = await session.scalar(
        select(ScopedSkillVersion).where(
            ScopedSkillVersion.skill_id == skill.id, ScopedSkillVersion.version == version
        )
    )
    if row is None:
        raise not_found("Skill version", f"{skill_id}@{version}")
    return _version_dto(row, await _names(session, {row.created_by or ""}), files=True)


@router.post(
    "/orgs/{org}/scoped-skills/{skill_id}/share",
    response_model=SkillShareRequestDto,
    status_code=status.HTTP_201_CREATED,
    operation_id="shareScopedSkill",
)
async def share_scoped_skill(
    org: str, skill_id: str, body: SkillShareAsk, session: Db, principal: Me
) -> SkillShareRequestDto:
    """Copies the latest version at once, or asks for it."""
    organisation = await _members_organisation(session, principal, org)
    skill, _ = await _editable(session, principal, organisation, skill_id)
    request = await skill_shares.share(session, principal, organisation, skill, body)
    (dto,) = await skill_shares.dtos(session, principal, organisation, [request])
    return dto


@router.get(
    "/orgs/{org}/skill-share-requests",
    response_model=SkillShareRequestPage,
    operation_id="listSkillShareRequests",
)
async def list_skill_share_requests(
    org: str, session: Db, principal: Me, page: Pagination, status: SkillShareStatus | None = None
) -> SkillShareRequestPage:
    """Those the caller made, and the pending ones they may decide, newest first."""
    organisation = await _members_organisation(session, principal, org)
    query = select(SkillShareRequest).where(skill_shares.visible_clause(principal, organisation))
    if status is not None:
        query = query.where(SkillShareRequest.status == status)
    rows, meta = await keyset_page(
        session, query, sort=SkillShareRequest.created_at, tiebreak=SkillShareRequest.id, page=page
    )
    return SkillShareRequestPage(
        items=await skill_shares.dtos(session, principal, organisation, list(rows)), meta=meta
    )


@router.get(
    "/orgs/{org}/skill-share-requests/{request_id}",
    response_model=SkillShareRequestDto,
    operation_id="getSkillShareRequest",
)
async def get_skill_share_request(
    org: str, request_id: str, session: Db, principal: Me
) -> SkillShareRequestDto:
    organisation = await _members_organisation(session, principal, org)
    request = await skill_shares.visible(session, principal, organisation, request_id)
    (dto,) = await skill_shares.dtos(session, principal, organisation, [request], files=True)
    return dto


@router.patch(
    "/orgs/{org}/skill-share-requests/{request_id}",
    response_model=SkillShareRequestDto,
    operation_id="decideSkillShareRequest",
)
async def decide_skill_share_request(
    org: str, request_id: str, body: SkillShareDecision, session: Db, principal: Me
) -> SkillShareRequestDto:
    organisation = await _members_organisation(session, principal, org)
    request = await skill_shares.decide(session, principal, organisation, request_id, body)
    (dto,) = await skill_shares.dtos(session, principal, organisation, [request])
    return dto
