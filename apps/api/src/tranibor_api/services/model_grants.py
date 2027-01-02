# SPDX-License-Identifier: Apache-2.0
"""The projects a model of the catalogue is granted to (ADR 0384): an entry that is not enabled for the
organisation is usable in them and nowhere else.

The one writer of `model_catalogue_grants`: every change writes its audit line (`model.grant.added`,
`model.grant.removed`). A grant is to a team's project, never to a member's space (ADR 0348). Nothing here
checks a right: the caller holds `model:catalogue:manage`.
"""

from __future__ import annotations

from collections.abc import Iterable

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_core import utcnow

from ..audit import record
from ..db.models import ModelCatalogueRow, Project
from ..db.models.gateway import ModelCatalogueGrantRow
from ..errors import unprocessable
from ..rbac import Principal
from . import spaces


async def grants_of(session: AsyncSession, org_id: str) -> dict[str, list[str]]:
    """`entry id → the slugs of the projects it is granted to`, sorted; an entry with no grant is absent."""
    rows = await session.execute(
        select(ModelCatalogueGrantRow.entry_id, Project.slug)
        .join(Project, Project.id == ModelCatalogueGrantRow.project_id)
        .where(ModelCatalogueGrantRow.org_id == org_id, spaces.listed())
        .order_by(Project.slug)
    )
    out: dict[str, list[str]] = {}
    for entry_id, slug in rows.all():
        out.setdefault(entry_id, []).append(slug)
    return out


async def _grant_row(session: AsyncSession, entry_id: str, project_id: str) -> ModelCatalogueGrantRow | None:
    return (
        await session.execute(
            select(ModelCatalogueGrantRow).where(
                ModelCatalogueGrantRow.entry_id == entry_id,
                ModelCatalogueGrantRow.project_id == project_id,
            )
        )
    ).scalar_one_or_none()


def _by(principal: Principal) -> str:
    return principal.email or principal.user_id


async def grant(
    session: AsyncSession,
    entry: ModelCatalogueRow,
    project: Project,
    by: Principal,
    request_id: str | None = None,
) -> ModelCatalogueGrantRow:
    """Grants `entry` to `project` and answers the grant. Idempotent: a grant already there is answered as it
    is, with no second audit line. 422 for a project of another organisation or a member's space."""
    if project.org_id != entry.org_id or not spaces.capabilities(project).project_grants:
        raise unprocessable(f"no project named `{project.slug}` can be granted a model")
    held = await _grant_row(session, entry.id, project.id)
    if held is not None:
        return held
    row = ModelCatalogueGrantRow(
        org_id=entry.org_id,
        entry_id=entry.id,
        project_id=project.id,
        granted_by=_by(by),
        granted_at=utcnow(),
        request_id=request_id,
    )
    try:
        async with session.begin_nested():
            session.add(row)
    except IntegrityError:  # granted by another call between the read and the write
        held = await _grant_row(session, entry.id, project.id)
        if held is None:
            raise
        return held
    await _audit(session, by, "model.grant.added", entry, project.slug, request_id)
    return row


async def revoke(session: AsyncSession, entry: ModelCatalogueRow, project: Project, by: Principal) -> bool:
    """Removes the grant of `entry` to `project`; `False`, and no audit line, when there was none."""
    row = await _grant_row(session, entry.id, project.id)
    if row is None:
        return False
    await session.delete(row)
    await session.flush()
    await _audit(session, by, "model.grant.removed", entry, project.slug, row.request_id)
    return True


async def adds(session: AsyncSession, entry: ModelCatalogueRow, slugs: Iterable[str]) -> bool:
    """Whether naming `slugs` as the entry's projects would grant it to one it is not granted to yet."""
    held = (await grants_of(session, entry.org_id)).get(entry.id, [])
    return not set(slugs) <= set(held)


async def replace(
    session: AsyncSession, entry: ModelCatalogueRow, slugs: Iterable[str], by: Principal
) -> list[str]:
    """Makes `entry` granted to exactly the projects named, and answers their slugs, sorted. 422, before
    anything is written, when a slug names no project of the organisation (a member's space names none)."""
    wanted = set(slugs)
    found = {
        p.slug: p
        for p in (
            await session.execute(
                select(Project).where(
                    Project.org_id == entry.org_id, Project.slug.in_(sorted(wanted)), spaces.listed()
                )
            )
        ).scalars()
    }
    unknown = sorted(wanted - set(found))
    if unknown:
        raise unprocessable(
            "no project of this organisation is named " + ", ".join(f"`{slug}`" for slug in unknown),
            [{"loc": ["body", "granted_projects"], "msg": "unknown project"}],
        )
    held = (
        await session.execute(
            select(Project)
            .join(ModelCatalogueGrantRow, ModelCatalogueGrantRow.project_id == Project.id)
            .where(ModelCatalogueGrantRow.entry_id == entry.id, spaces.listed())
            .order_by(Project.slug)
        )
    ).scalars()
    for project in list(held):
        if project.slug not in wanted:
            await revoke(session, entry, project, by)
    for slug in sorted(found):
        await grant(session, entry, found[slug], by)
    return sorted(found)


async def _audit(
    session: AsyncSession,
    by: Principal,
    action: str,
    entry: ModelCatalogueRow,
    project: str,
    request_id: str | None,
) -> None:
    await record(
        session,
        by,
        action,
        org_id=entry.org_id,
        target_type="model",
        target_id=entry.id,
        model=entry.model_name,
        project=project,
        request_id=request_id,
    )
