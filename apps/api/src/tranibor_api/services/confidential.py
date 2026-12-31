# SPDX-License-Identifier: Apache-2.0
"""A project kept to its own members (ADR 0372): what reads must leave out, in one place.

Two layers. `rbac.Principal.role_for` gives no role on a confidential project without a role on the project,
so every check of ONE project refuses it. A listing, a search or a total over a whole organisation checks no
project: for those, the session of a principal that reads carries the confidential projects it has no role on,
and every ORM `SELECT` of that session leaves out their rows (`arm`), whether a row carries the project's id
or only a foreign key that leads to it (`tied`). A query does not have to remember. SQL written as text is not
filtered: `test_confidential_reach.py` holds the list of it, and refuses a new one.

Every request is filtered, whatever its method: a search is a POST, and a write answers with what it read
(`read_as`). The few writes that must reach every project are named in `MAINTAINS`, each with its reason; a
write that only needs one statement whole says so on that statement, and names nothing hidden (`spoken`).

Not filtered: the rows of `memberships`, a person's own API tokens, and a statement that says it must see
every project (`ALL_PROJECTS`, `unfiltered`). A statement that joins memberships to their projects says so,
and leaves out what it must not name (`unnamed_to`): joined to a hidden project, a membership would read as
a role on the whole organisation. A platform process never arms.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
from functools import lru_cache
from typing import Any, Final, TypedDict

from sqlalchemy import Column, event, not_, or_, select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapper, ORMExecuteState, Session, with_loader_criteria
from tranibor_contracts import Role

from ..db.base import Base
from ..db.models import (
    ApiToken,
    ArtifactHead,
    BudgetAlert,
    KnowledgeBase,
    Membership,
    Project,
    PushSubscription,
    UserSession,
)
from ..rbac import Permission, Principal

#: In `Session.info`: the ids of the projects this session's reads leave out.
_HIDDEN: Final = "tranibor.confidential.hidden"
#: In `Session.info`: the ids of the projects this session's answers must not name, filtered or not.
_UNNAMED: Final = "tranibor.confidential.unnamed"
#: What an answer says of such a project, where it cannot leave it out: why an agent may not be deleted.
SOME_PROJECT: Final = "a confidential project"
_OPTION: Final = "all_projects"
#: The execution options of a statement that reads every project, whoever asks: a slug's uniqueness.
ALL_PROJECTS: Final[dict[str, bool]] = {_OPTION: True}
#: Tables whose link to a project hides nothing, and leads to nothing hidden: who is a member of what; a
#: person's own tokens, sessions and devices (an app's session is one: revoking it must reach it); and what a
#: person keeps under their own name, which its author chose to take out of the work item (ADR 0295 §2) and
#: shares or not (ADR 0372, 'Consequences').
NOT_FOLLOWED: Final = frozenset(
    {
        Membership.__tablename__,
        ApiToken.__tablename__,
        ArtifactHead.__tablename__,
        UserSession.__tablename__,
        PushSubscription.__tablename__,
    }
)

#: The writes that maintain the organisation or the platform in every project, whoever asks: the route → what
#: would be left behind if the filter hid a project from it. Their answers name no project. A route that is
#: not here is filtered: a new one, and an extension's, is closed until it is judged.
MAINTAINS: Final[Mapping[str, str]] = {
    "PATCH /orgs/{org}": "a new slug is written in the configuration of every project",
    "POST /orgs/{org}/members": "a lowered role releases the work items the person may no longer hold",
    "DELETE /orgs/{org}/members/{user_id}": "who leaves is relieved of what they held in every project",
    "POST /platform/users/{user_id}/merge-into/{target_id}": "every row of the account moves",
    "PUT /orgs/{org}/models/settings": "the authors of every project the change breaks are told",
    "POST /orgs/{org}/plugins/install": "the projects born of its templates receive their knowledge",
    "POST /orgs/{org}/plugins/{name}/upgrade": "the projects born of its templates receive their knowledge",
    "DELETE /orgs/{org}/plugins/{name}": "an agent that any project pins is kept",
    "POST /orgs/{org}/plugin-approvals/{approval_id}/approve": "it runs the installation it approves",
    "POST /orgs/{org}/assistants/{slug}/erasure": "an erasure leaves nothing of the person behind",
    "DELETE /me/assistants/{org}/{slug}": "an erasure leaves nothing of the person behind",
    "POST /orgs/{org}/outposts/{slug}/revoke": "the runs a person's runner holds are given back",
    "POST /me/runners/{org}/revocation": "the runs it holds are given back in every project",
}
_API: Final = "/api/v1"


class OfProjects(TypedDict):
    """What a principal says of its organisations' projects beside its roles."""

    confidential: dict[str, str]
    personal_apps: frozenset[str]


async def of_projects(session: AsyncSession, member_of: Mapping[str, str]) -> OfProjects:
    """What every builder of a principal that carries a role gives it, as keywords: `Principal(...,
    **await of_projects(...))`. For these organisations (`org id → slug`), `confidential`: `org/slug →
    project id` of the confidential projects; `personal_apps`: `org/slug` of those that are one person's own
    app (ADR 0401). Both together, so that no builder forgets one. Read in the caller's scope, which must
    show their projects."""
    if not member_of:
        return OfProjects(confidential={}, personal_apps=frozenset())
    rows = (
        await session.execute(
            select(Project.org_id, Project.slug, Project.id, Project.confidential, Project.app_person_id)
            .where(
                Project.org_id.in_(sorted(member_of)),
                or_(Project.confidential.is_(True), Project.app_person_id.is_not(None)),
            )
            .execution_options(**ALL_PROJECTS)
        )
    ).all()
    return OfProjects(
        confidential={f"{member_of[r.org_id]}/{r.slug}": r.id for r in rows if r.confidential},
        personal_apps=frozenset(
            f"{member_of[r.org_id]}/{r.slug}" for r in rows if r.app_person_id is not None
        ),
    )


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


def hidden_slugs(principal: Principal, org: str) -> frozenset[str]:
    """The slugs of the confidential projects of `org` the principal has no role on: for a row that lists
    projects by their slugs, which no filter on rows can shorten."""
    return frozenset(
        slug
        for owner, slug in (key.split("/", 1) for key in principal.confidential)
        if owner == org and principal.role_for(org, slug) is None
    )


def spoken(session: AsyncSession, project_id: str | None, said: str) -> str:
    """`said` of a project, or `SOME_PROJECT` when the session's principal has no role on it: for a statement
    that counts every project (`ALL_PROJECTS`) and whose answer says which."""
    return SOME_PROJECT if project_id in session.info.get(_UNNAMED, frozenset()) else said


def read_as(session: AsyncSession, principal: Principal, method: str, path: str | None) -> None:
    """Arms the session of a request made as `principal`, unless its route is one of `MAINTAINS`."""
    arm(session, principal)
    if f"{method} {(path or '').removeprefix(_API)}" in MAINTAINS:
        session.info.pop(_HIDDEN, None)


def may_manage_members(principal: Principal, org: str, project_slug: str | None) -> bool:
    """Whether the principal gives and takes roles on the organisation, or on this project. The members of a
    confidential project stay the organisation administrator's too (ADR 0372 §3): they read nothing of it, and
    a project whose last member left has a way back, which the audit journal records."""
    if f"{org}/{project_slug}" in principal.confidential and principal.org_roles.get(org) is Role.ORG_ADMIN:
        return True
    return principal.can(Permission.MEMBER_MANAGE, org, project_slug)


def arm(session: AsyncSession, principal: Principal) -> None:
    """From now on, what `session` reads leaves out the projects `principal` may not open."""
    session.info[_HIDDEN] = session.info[_UNNAMED] = hidden_from(principal)


@asynccontextmanager
async def unfiltered(session: AsyncSession) -> AsyncIterator[None]:
    """For the length of a block, `session` reads every project again: what an administrator keeps for audit
    and spend (ADR 0372 §3), a cap that must count every spend, an agent stopped wherever it runs. Never a
    content, but for an extension's export of a whole organisation, which says so in its audit row (ADR 0372,
    'Consequences')."""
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


def _mapped() -> dict[str, Mapper[Any]]:
    return {mapper.class_.__tablename__: mapper for mapper in Base.registry.mappers}


@lru_cache(maxsize=1)
def tied() -> dict[str, tuple[Column[Any], ...]]:
    """`table → the columns that tie its rows to a project`: its `project_id`, else its foreign keys to a
    table that is tied, however far. `knowledge_bases` names its project by a slug (`_criteria`)."""
    tables = {name: table for name, table in Base.metadata.tables.items() if name in _mapped()}
    found: dict[str, tuple[Column[Any], ...]] = {
        name: (table.c.project_id,)
        for name, table in tables.items()
        if "project_id" in table.c and name not in NOT_FOLLOWED
    }
    reached = {Project.__tablename__, KnowledgeBase.__tablename__, *found}
    while True:
        more = {
            name: columns
            for name, table in tables.items()
            if name not in reached
            and name not in NOT_FOLLOWED
            and (
                columns := tuple(
                    c for c in table.c if any(k.column.table.name in reached for k in c.foreign_keys)
                )
            )
        }
        if not more:
            return found
        found |= more
        reached |= set(more)


def _hidden_keys(table: Any, ids: list[str], key: str) -> Any:
    """`SELECT key` of the rows of `table` that belong to these projects. Every table is aliased: the bare
    one would be correlated to an enclosing query that reads it too."""
    rows = table.alias()
    if table.name == Project.__tablename__:
        return select(rows.c[key]).where(rows.c.id.in_(ids))
    if table.name == KnowledgeBase.__tablename__:
        return select(rows.c[key]).where(tuple_(rows.c.org_id, rows.c.owner_project).in_(_slugs(ids)))
    return select(rows.c[key]).where(or_(*[_leads_to(rows.c[c.name], c, ids) for c in tied()[table.name]]))


def _leads_to(expression: Any, column: Column[Any], ids: list[str]) -> Any:
    """Whether `expression`, the value of `column`, names something of these projects."""
    if column.name == "project_id":
        return expression.in_(ids)
    followed = [k.column for k in column.foreign_keys if k.column.table.name in _reached()]
    return or_(*[expression.in_(_hidden_keys(k.table, ids, k.name)) for k in followed])


def _reached() -> set[str]:
    return {Project.__tablename__, KnowledgeBase.__tablename__, *tied()}


def _slugs(ids: list[str]) -> Any:
    # The table, not the entity: the criterion on projects would hide the very rows it looks for.
    projects = Base.metadata.tables[Project.__tablename__].alias()
    return select(projects.c.org_id, projects.c.slug).where(projects.c.id.in_(ids))


@lru_cache(maxsize=256)
def _criteria(hidden: frozenset[str]) -> tuple[Any, ...]:
    ids = sorted(hidden)
    base = or_(
        KnowledgeBase.owner_project.is_(None),
        tuple_(KnowledgeBase.org_id, KnowledgeBase.owner_project).not_in(_slugs(ids)),
    )
    # An alert names its project by its slug too, and says what it spent.
    alert = or_(
        BudgetAlert.scope != "project",
        tuple_(BudgetAlert.org_id, BudgetAlert.subject).not_in(_slugs(ids)),
    )
    options = [
        with_loader_criteria(Project, Project.id.not_in(ids), include_aliases=True),
        with_loader_criteria(KnowledgeBase, base, include_aliases=True),
        with_loader_criteria(BudgetAlert, alert, include_aliases=True),
    ]
    for name, mapper in _mapped().items():
        for column in tied().get(name, ()):
            attribute = getattr(mapper.class_, mapper.get_property_by_column(column).key)
            seen = or_(attribute.is_(None), not_(_leads_to(attribute, column, ids)))
            options.append(with_loader_criteria(mapper.class_, seen, include_aliases=True))
    return tuple(options)


@event.listens_for(Session, "do_orm_execute")
def _leave_out(state: ORMExecuteState) -> None:
    hidden = state.session.info.get(_HIDDEN)
    if not hidden or not state.is_select or state.is_column_load or state.is_relationship_load:
        return
    if state.execution_options.get(_OPTION):
        return
    state.statement = state.statement.options(*_criteria(hidden))
