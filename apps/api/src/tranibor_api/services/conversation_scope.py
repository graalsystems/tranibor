# SPDX-License-Identifier: Apache-2.0
"""What a discussion is about: everything, a project or a work item (S63-32, ADR 0230 §1-2).

The scope is chosen when the conversation opens, checked against the person's rights exactly as the
console checks a page (a project or a work item they cannot read does not exist: 404), and kept on the
conversation: `scope_kind` and `scope_ref` (the project's slug, the work item's id). The names a list
shows are read here, one query per kind for a page.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..db.models import AgentSessionRecord, ConversationAction, Organization, Project, WorkItem
from ..deps import resolve_project
from ..errors import ApiError, not_found
from ..knowledge.marked import readable
from ..rbac import Permission, Principal
from ..schemas.assistants import ConversationScope

ORGANISATION = "organisation"


async def resolve_scope(
    session: AsyncSession, principal: Principal, organisation: Organization, scope: ConversationScope | None
) -> tuple[str, str | None]:
    """`(scope_kind, scope_ref)` of a discussion about `scope`, in `organisation`; 404 when the person
    cannot read it or it belongs to another organisation."""
    if scope is None or scope.kind == ORGANISATION:
        return ORGANISATION, None
    assert scope.ref is not None  # the schema says so
    if scope.kind == "project":
        project = await _project(session, principal, organisation, scope.ref)
        return "project", project.slug
    item = await session.get(WorkItem, scope.ref)
    if item is None:
        found = await session.execute(
            select(WorkItem)
            .join(Project, Project.id == WorkItem.project_id)
            .where(WorkItem.tracker_key == scope.ref, Project.org_id == organisation.id)
            .limit(2)
        )
        rows = found.scalars().all()
        item = rows[0] if len(rows) == 1 else None
    if item is None:
        raise not_found("Work item", scope.ref)
    project = await _project(session, principal, organisation, item.project_id)
    if not await readable(session, principal, item, project.org_id):
        raise not_found("Work item", scope.ref)
    return "work_item", item.id


async def _project(
    session: AsyncSession, principal: Principal, organisation: Organization, identifier: str
) -> Project:
    try:
        project, org_slug = await resolve_project(session, identifier)
    except ApiError as error:
        raise not_found("Project", identifier) from error
    if project.org_id != organisation.id or not principal.can(
        Permission.PROJECT_READ, org_slug, project.slug
    ):
        raise not_found("Project", identifier)
    return project


async def with_scope_names(session: AsyncSession, records: list[AgentSessionRecord]) -> dict[str, str]:
    """`{conversation id: name}` of the scopes of a page: the project's name or the work item's title."""
    projects = {r.id: r.scope_ref for r in records if r.scope_kind == "project" and r.scope_ref}
    items = {r.id: r.scope_ref for r in records if r.scope_kind == "work_item" and r.scope_ref}
    names: dict[str, str] = {}
    if projects:
        rows = await session.execute(
            select(Project.org_id, Project.slug, Project.name).where(Project.slug.in_(set(projects.values())))
        )
        by_org = {(org_id, slug): name for org_id, slug, name in rows.all()}
        for record in records:
            if record.id in projects:
                name = by_org.get((record.org_id, projects[record.id]))
                if name:
                    names[record.id] = name
    if items:
        rows = await session.execute(
            select(WorkItem.id, WorkItem.tracker_key, WorkItem.title).where(
                WorkItem.id.in_(set(items.values()))
            )
        )
        by_id = {item_id: f"{key} {title}".strip() for item_id, key, title in rows.all()}
        for conversation, item_id in items.items():
            if item_id in by_id:
                names[conversation] = by_id[item_id]
    return names


async def pending_counts(session: AsyncSession, records: list[AgentSessionRecord]) -> dict[str, int]:
    """`{conversation id: proposals waiting for Confirm or Cancel}`."""
    from sqlalchemy import func

    if not records:
        return {}
    rows = await session.execute(
        select(ConversationAction.conversation_id, func.count())
        .where(
            ConversationAction.conversation_id.in_([r.id for r in records]),
            ConversationAction.status == "proposed",
        )
        .group_by(ConversationAction.conversation_id)
    )
    return dict(rows.all())
