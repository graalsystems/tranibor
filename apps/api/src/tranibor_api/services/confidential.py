# SPDX-License-Identifier: Apache-2.0
"""A project kept to its own members (ADR 0372): what reads must leave out, in one place.

Two layers. `rbac.Principal.role_for` gives no role on a confidential project without a role on the project,
so every check of ONE project refuses it. A listing, a search or a total over a whole organisation checks no
project: for those, the session of a principal that reads carries the confidential projects it has no role on,
and every ORM `SELECT` of that session leaves out their rows (`arm`). A query does not have to remember.

Not filtered: the rows of `memberships`, a person's own API tokens, and a statement that says it must see
every project (`ALL_PROJECTS`, `unfiltered`). A statement that joins memberships to their projects says so,
and leaves out what it must not name (`unnamed_to`): joined to a hidden project, a membership would read as
a role on the whole organisation. A platform process never arms.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
from functools import lru_cache
from typing import Any, Final

from sqlalchemy import event, or_, select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import ORMExecuteState, Session, with_loader_criteria
from tranibor_contracts import Role

from ..db.base import Base
from ..db.models import ApiToken, KnowledgeBase, Membership, Project
from ..rbac import Principal

#: In `Session.info`: the ids of the projects this session's reads leave out.
_HIDDEN: Final = "tranibor.confidential.hidden"
_OPTION: Final = "all_projects"
#: The execution options of a statement that reads every project, whoever asks: a slug's uniqueness.
ALL_PROJECTS: Final[dict[str, bool]] = {_OPTION: True}


async def marked(session: AsyncSession, member_of: Mapping[str, str]) -> dict[str, str]:
    """`org/slug → project id` of the confidential projects of these organisations (`org id → slug`): what
    `Principal.confidential` holds. Read in the caller's scope, which must show their projects."""
    if not member_of:
        return {}
    rows = await session.execute(
        select(Project.org_id, Project.slug, Project.id)
        .where(Project.org_id.in_(sorted(member_of)), Project.confidential.is_(True))
        .execution_options(**ALL_PROJECTS)
    )
    return {f"{member_of[org_id]}/{slug}": project_id for org_id, slug, project_id in rows.all()}


def hidden_from(principal: Principal) -> frozenset[str]:
    """The ids of the confidential projects the principal has no role on."""
    return frozenset(
        project_id
        for key, project_id in principal.confidential.items()
        if principal.role_for(*key.split("/", 1)) is None
    )


def unnamed_to(principal: Principal, org: str) -> frozenset[str]:
    """The ids of the projects of `org` that must not be named to the principal in what the organisation's
    administrator keeps (ADR 0372 §3): who is on a project, and what was spent. For the reads the armed
    session does not filter: memberships with their projects, a session opened for the platform."""
    return frozenset() if principal.org_roles.get(org) is Role.ORG_ADMIN else hidden_from(principal)


def arm(session: AsyncSession, principal: Principal) -> None:
    """From now on, what `session` reads leaves out the projects `principal` may not open. For a session that
    READS as that person: never one that maintains the organisation, which must reach every project."""
    session.info[_HIDDEN] = hidden_from(principal)


@asynccontextmanager
async def unfiltered(session: AsyncSession) -> AsyncIterator[None]:
    """For the length of a block, `session` reads every project again: what an administrator keeps for audit
    and spend (ADR 0372 §3), never a content."""
    before = session.info.pop(_HIDDEN, None)
    try:
        yield
    finally:
        if before is not None:
            session.info[_HIDDEN] = before


def for_administrator(session: AsyncSession, principal: Principal, org: str) -> None:
    """The amounts of the whole organisation stay its administrator's (ADR 0372 §3): the cost report names a
    confidential project and totals it. Nothing for anyone else."""
    if principal.org_roles.get(org) is Role.ORG_ADMIN:
        session.info.pop(_HIDDEN, None)


def _keyed_on_a_project() -> list[type[Any]]:
    return [
        mapper.class_
        for mapper in Base.registry.mappers
        if "project_id" in mapper.columns and mapper.class_ not in (Membership, ApiToken)
    ]


@lru_cache(maxsize=256)
def _criteria(hidden: frozenset[str]) -> tuple[Any, ...]:
    ids = sorted(hidden)
    # A knowledge base names the project that owns it by its slug. The table, not the entity: the
    # criterion on projects would otherwise hide from this subquery the very rows it looks for.
    projects = Base.metadata.tables[Project.__tablename__]
    owned = select(projects.c.org_id, projects.c.slug).where(projects.c.id.in_(ids))
    base = or_(
        KnowledgeBase.owner_project.is_(None),
        tuple_(KnowledgeBase.org_id, KnowledgeBase.owner_project).not_in(owned),
    )
    return (
        with_loader_criteria(Project, Project.id.not_in(ids), include_aliases=True),
        with_loader_criteria(KnowledgeBase, base, include_aliases=True),
        *[
            with_loader_criteria(
                model, or_(model.project_id.is_(None), model.project_id.not_in(ids)), include_aliases=True
            )
            for model in _keyed_on_a_project()
        ],
    )


@event.listens_for(Session, "do_orm_execute")
def _leave_out(state: ORMExecuteState) -> None:
    hidden = state.session.info.get(_HIDDEN)
    if not hidden or not state.is_select or state.is_column_load or state.is_relationship_load:
        return
    if state.execution_options.get(_OPTION):
        return
    state.statement = state.statement.options(*_criteria(hidden))
