# SPDX-License-Identifier: Apache-2.0
"""What a discussion is about: everything, a project or a work item (S63-32, ADR 0230 §1-2).

The scope is chosen when the conversation opens, checked against the person's rights exactly as the
console checks a page (a project or a work item they cannot read does not exist: 404), and kept on the
conversation: `scope_kind` and `scope_ref` (the project's id, the work item's id). The names a list
shows are read here, one query per kind for a page.
"""

from __future__ import annotations

import re

from sqlalchemy import false, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.elements import ColumnElement

from ..db.models import AgentSessionRecord, ConversationAction, Organization, Project, WorkItem
from ..db.org_aliases import current_slug
from ..deps import resolve_project
from ..errors import ApiError, not_found, unprocessable
from ..knowledge.marked import readable, readable_ids
from ..rbac import Permission, Principal
from ..schemas.assistants import ConversationScope

ORGANISATION = "organisation"
#: A work item's tracker key (`REC-12`). A project's slug is lower case (`SLUG`), so the two never collide.
_KEY = re.compile(r"[A-Z][A-Z0-9_]*-\d+")


def scope_from_about(about: str) -> ConversationScope:
    """`ConversationScope` of an `about` as a person writes it (the CLI's `--about`, the MCP door's `about`):
    `org:project` (or `org/project`) names a project, `org:KEY` (`northwind:REC-12`, S63-110) a work item of
    that organisation (a tracker key is upper case, a project's slug is not), anything else a work item by its
    key or its id."""
    text = about.strip()
    if not text:
        raise unprocessable("`about` is empty: a work item's key (REC-12) or `org:project`")
    org, sep, project = text.replace("/", ":", 1).partition(":")
    if sep:
        if not org or not project:
            raise unprocessable(f"`about` `{text}`: a project is `org:project`")
        if _KEY.fullmatch(project):
            return ConversationScope(kind="work_item", ref=f"{org}:{project}")
        return ConversationScope(kind="project", ref=f"{org}:{project}")
    return ConversationScope(kind="work_item", ref=text)


async def split_qualified(session: AsyncSession, principal: Principal, ref: str) -> tuple[str | None, str]:
    """`(organisation slug, key)` of a work item named `org:KEY`, else `(None, ref)` (S63-95).

    A bare key (REC-12) can exist in two of a person's organisations; `org:KEY` says which one. The prefix
    counts only when it names (now or formerly, ADR 0090) an organisation the person holds a role in: a key
    that happens to contain a colon stays whole."""
    prefix, sep, key = ref.partition(":")
    if sep and prefix and key:
        slug = await current_slug(session, prefix)
        if slug in principal.org_roles:
            return slug, key
    return None, ref


async def within_project(session: AsyncSession, kind: str, ref: str | None, project_id: str) -> bool:
    """Whether a resolved scope (`resolve_scope`'s result) lies in the project: the project itself, or one of
    its work items. What a project-bound token may open a discussion about."""
    if kind == "project":
        return ref == project_id
    if kind == "work_item":
        item = await session.get(WorkItem, ref) if ref else None
        return item is not None and item.project_id == project_id
    return False


def in_project(project_id: str) -> ColumnElement[bool]:
    """The condition on a discussion's scope for the ones about `project_id` or one of its work items."""
    return or_(
        (AgentSessionRecord.scope_kind == "project") & (AgentSessionRecord.scope_ref == project_id),
        (AgentSessionRecord.scope_kind == "work_item")
        & AgentSessionRecord.scope_ref.in_(select(WorkItem.id).where(WorkItem.project_id == project_id)),
    )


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
        # Ids, not display names: a slug or a key can be renamed, the id does not move.
        return "project", project.id
    qualifier, key = await split_qualified(session, principal, scope.ref)
    if qualifier is not None and qualifier != organisation.slug:
        raise not_found("Work item", scope.ref)  # `other-org:KEY` in this organisation's door: not here
    item = await session.get(WorkItem, key)
    if item is None:
        found = await session.execute(
            select(WorkItem)
            .join(Project, Project.id == WorkItem.project_id)
            .where(WorkItem.tracker_key == key, Project.org_id == organisation.id)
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


async def scope_filter(
    session: AsyncSession, principal: Principal, kind: str | None, ref: str
) -> ColumnElement[bool]:
    """The condition on `scope_ref` for the subject `ref` names (a project's id, qualified or bare slug; a
    work item's id or key), looked up only among the caller's organisations. A key found in two of them is
    ambiguous and refused as `resolve_scope` refuses it (404); one found in none matches nothing. A work
    item's key may be qualified, `org:KEY`, to name the organisation (S63-95)."""
    if kind not in ("project", "work_item"):
        raise unprocessable("`scope_ref` goes with `scope_kind` project or work_item")
    orgs = select(Organization.id).where(Organization.slug.in_(list(principal.org_roles)))
    if kind == "project":
        query = select(Project.id).where(Project.org_id.in_(orgs))
        if "/" in ref or ":" in ref:
            org_slug, slug = ref.replace("/", ":", 1).split(":", 1)
            query = query.join(Organization, Organization.id == Project.org_id).where(
                Organization.slug == await current_slug(session, org_slug), Project.slug == slug
            )
        else:
            query = query.where(or_(Project.id == ref, Project.slug == ref))
    else:
        qualifier, key = await split_qualified(session, principal, ref)
        query = (
            select(WorkItem.id)
            .join(Project, Project.id == WorkItem.project_id)
            .where(Project.org_id.in_(orgs), or_(WorkItem.id == key, WorkItem.tracker_key == key))
        )
        if qualifier is not None:
            query = query.join(Organization, Organization.id == Project.org_id).where(
                Organization.slug == qualifier
            )
    ids = (await session.execute(query.limit(2))).scalars().all()
    if len(ids) > 1:
        raise not_found("Project" if kind == "project" else "Work item", ref)
    return AgentSessionRecord.scope_ref == ids[0] if ids else false()


async def with_scope_names(
    session: AsyncSession, principal: Principal, records: list[AgentSessionRecord]
) -> dict[str, str]:
    """`{conversation id: name}` of the scopes of a page: the project's name or the work item's key and title.

    Read on show and re-checked against the person's rights now: a project they can no longer read, or a work
    item whose content they can no longer read, has no name here (the id stays, the title does not leak)."""
    names: dict[str, str] = {}
    wanted = {r.scope_ref for r in records if r.scope_kind == "project" and r.scope_ref}
    if wanted:
        found_projects = await session.execute(
            select(Project.id, Project.org_id, Project.slug, Project.name, Organization.slug)
            .join(Organization, Organization.id == Project.org_id)
            .where(Project.id.in_(wanted))
        )
        projects = {row[0]: row for row in found_projects.all()}
        for record in records:
            found = projects.get(record.scope_ref or "") if record.scope_kind == "project" else None
            if (
                found
                and found[1] == record.org_id
                and principal.can(Permission.PROJECT_READ, found[4], found[2])
            ):
                names[record.id] = found[3]
    wanted = {r.scope_ref for r in records if r.scope_kind == "work_item" and r.scope_ref}
    if wanted:
        found_items = await session.execute(
            select(WorkItem, Project.org_id, Project.slug, Organization.slug)
            .join(Project, Project.id == WorkItem.project_id)
            .join(Organization, Organization.id == Project.org_id)
            .where(WorkItem.id.in_(wanted))
        )
        items = {row[0].id: row for row in found_items.all()}
        # The rights are the person's today: project role first, then the content marks (`readable`).
        allowed: set[str] = set()
        for org_id in {row[1] for row in items.values()}:
            mine = [row[0] for row in items.values() if row[1] == org_id]
            allowed |= await readable_ids(session, principal, mine, org_id)
        for record in records:
            held = items.get(record.scope_ref or "") if record.scope_kind == "work_item" else None
            if (
                held
                and held[1] == record.org_id
                and held[0].id in allowed
                and principal.can(Permission.PROJECT_READ, held[3], held[2])
            ):
                names[record.id] = f"{held[0].tracker_key} {held[0].title}".strip()
    return names


async def pending_counts(session: AsyncSession, records: list[AgentSessionRecord]) -> dict[str, int]:
    """`{conversation id: proposals waiting for Confirm or Cancel}`."""
    from .conversation_actions import awaits_the_person

    if not records:
        return {}
    rows = await session.execute(
        select(ConversationAction.conversation_id, func.count())
        .where(
            ConversationAction.conversation_id.in_([r.id for r in records]),
            awaits_the_person(),
        )
        .group_by(ConversationAction.conversation_id)
    )
    return dict(rows.all())
