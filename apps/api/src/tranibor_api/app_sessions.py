# SPDX-License-Identifier: Apache-2.0
"""What every route of an app stands behind (ADR 0392, S112-22): `AppCtx`, and `in_project`.

A person of an app holds no membership, no role: a grant on one installation, and a session of that
installation. `deps` lets such a session open `deps.APP_OPERATIONS` and nothing else; each of those routes
depends on `AppCtx` (a test checks it), which answers for one installation and limits the database session to
its organisation and its project (`db/project_wall.py`). A console session whose person holds a grant passes
the same way, without its roles.

**The wall holds for the whole session.** What `limit_to_project` sets lives for one transaction, so a route
that commits and reads again would read unwalled. A walled session is therefore pinned: every transaction it
begins, after a commit or a rollback, states the organisation, the person and the project again before its
first statement (`_walled`). Code that works outside the request's session (a stream, whose dependencies have
ended when it is sent, a background task, a conversation) opens `in_project(ctx)`, never a `sessionmaker`.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass
from typing import Annotated, Any, Final

from fastapi import Depends
from sqlalchemy import event, select, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from . import audit
from .config import get_settings
from .db.models import AppGrant, AppInstallation, Organization, Project, UserSession
from .db.session import (
    get_sessionmaker,
    in_platform_scope,
    limit_to_organisations,
    limit_to_project,
    name_the_user,
    run_after_commit,
    run_after_end,
)
from .decision_session import APP_CREDENTIAL
from .deps import Db, Me
from .errors import ApiError, forbidden, not_found
from .logging import bind
from .rbac import Principal
from .services import confidential
from .services.usage_activity import APP, record_app_visit, state_door

#: In `Session.info`: (organisation's slug, person's id, project's id) of a walled session.
_WALL: Final = "tranibor.app_wall"
#: What the principal of a request on an app's route may be: the app's own session, or the console's cookie of
#: a person who holds a grant. An API token, a developer surface, a frame or a runner opens no app.
_CREDENTIALS: Final = frozenset({APP_CREDENTIAL, "cookie"})
#: The `code` of the 409 of a suspended installation.
APP_SUSPENDED: Final = "app_suspended"


@event.listens_for(Session, "after_begin")
def _walled(session: Session, transaction: Any, connection: Any) -> None:
    """A walled session starts each of its transactions inside its wall. Registered after the listener of
    `release_connection` (`db/session.py`), so what is pinned here has the last word."""
    wall: tuple[str, str, str] | None = session.info.get(_WALL)
    if wall is None or transaction.nested or get_settings().is_sqlite:
        return
    orgs, user, project = wall
    connection.execute(
        text(
            "SELECT set_config('app.current_orgs', :orgs, true), "
            "set_config('app.current_user', :user, true), "
            "set_config('app.current_project', :project, true)"
        ),
        {"orgs": orgs, "user": user, "project": project},
    )


@dataclass(frozen=True, slots=True)
class AppContext:
    """One person in one installation: everything a route of an app may act on.

    `installation` and `project` are rows of the request's session: after a `rollback` their attributes are
    to be read again. The ids and the slug beside them are plain values, good for as long as the context."""

    #: The person, holding no role of any organisation or project.
    principal: Principal
    installation: AppInstallation
    project: Project
    org_slug: str
    project_id: str
    #: The installation's slug: the `{app}` of the address.
    app: str
    #: The role of the grant, of the app's manifest.
    role: str
    #: The groups of human actors this role answers for, in this project only.
    answers_for: frozenset[str]
    #: `browser` or `phone`: what holds the session. A console's cookie is a browser.
    client: str


async def answers_for_of(session: AsyncSession, installation: AppInstallation, role: str) -> frozenset[str]:
    """`roles.<role>.answers_for` of the app's manifest, at the version the installation pins, as the manifest
    writes it (`owner`, `{project}-owner`). An app nobody can read any more answers for nobody."""
    from .services.plugin_files import app_at

    files = await app_at(session, installation.org_id, installation.plugin_digest, installation.app_name)
    declared = (files.document.get("roles") or {}).get(role) if files is not None else None
    return frozenset(str(group) for group in (declared or {}).get("answers_for") or [])


def _pin(session: AsyncSession, ctx: AppContext) -> None:
    """From now on `session` reads and writes what this context's installation holds, in every transaction."""
    session.info[_WALL] = (ctx.org_slug, ctx.principal.user_id, ctx.project_id)
    confidential.arm(session, ctx.principal)  # no role, no confidential project known: nothing is hidden
    state_door(session, ctx.principal.user_id, APP)


def _without_roles(principal: Principal) -> None:
    """The request's principal, emptied in place: a route that also asked for `Me` sees no role either."""
    principal.org_roles = {}
    principal.project_roles = {}
    principal.groups = []
    principal.spaces = {}
    principal.creates_projects_in = frozenset()
    principal.confidential = {}


async def _context(
    session: AsyncSession, principal: Principal, org: str, app: str, *, even_suspended: bool
) -> AppContext:
    if principal.kind != "user" or principal.credential not in _CREDENTIALS:
        raise forbidden(
            "an app is opened by its own session, or by the console's of a person it was given to"
        )
    # One refusal for every case, in the words of an app that does not exist: it says nothing of what does.
    unknown = not_found("App", f"{org}/{app}")
    # A console's session sees the person's organisations only, and its roles hide confidential projects: the
    # grant, not a role, says whether this installation is theirs.
    await session.flush()  # what authenticating wrote is written before the wall stands
    async with in_platform_scope(session):
        found = (
            await session.execute(
                select(AppInstallation, Project, Organization)
                .join(Project, Project.id == AppInstallation.project_id)
                .join(Organization, Organization.id == AppInstallation.org_id)
                .where(Organization.slug == org, AppInstallation.slug == app)
                .execution_options(**confidential.ALL_PROJECTS)
            )
        ).one_or_none()
        if found is None:
            raise unknown
        installation, project, organisation = found
        client = "browser"
        if principal.credential == APP_CREDENTIAL:
            record = await session.get(UserSession, principal.session_id)
            if record is None or record.app_installation_id != installation.id:
                raise unknown
            client = record.client or client
        grant = (
            await session.execute(
                select(AppGrant)
                .where(
                    AppGrant.installation_id == installation.id,
                    AppGrant.user_id == principal.user_id,
                    AppGrant.ended_at.is_(None),
                )
                .execution_options(**confidential.ALL_PROJECTS)
            )
        ).scalar_one_or_none()
        if grant is None:
            raise unknown
        answers_for = await answers_for_of(session, installation, grant.role)
    if installation.suspended_at is not None and not even_suspended:
        raise ApiError(409, "Conflict", organisation.name, extra={"code": APP_SUSPENDED})
    if principal.credential == APP_CREDENTIAL:  # the console's preview is not the customer's person coming
        async with in_platform_scope(session):
            await record_app_visit(session, installation.org_id, principal.user_id)
    _without_roles(principal)
    ctx = AppContext(
        principal=principal,
        installation=installation,
        project=project,
        org_slug=organisation.slug,
        project_id=project.id,
        app=installation.slug,
        role=grant.role,
        answers_for=answers_for,
        client=client,
    )
    await limit_to_organisations(session, [ctx.org_slug])
    await name_the_user(session, principal.user_id)
    await limit_to_project(session, ctx.project_id)
    _pin(session, ctx)
    bind(project=f"{ctx.org_slug}/{ctx.project.slug}")
    return ctx


async def app_context(org: str, app: str, session: Db, principal: Me) -> AsyncIterator[AppContext]:
    ctx = await _context(session, principal, org, app, even_suspended=False)
    with audit.through(f"app/{ctx.app}"):
        yield ctx


async def app_context_even_suspended(
    org: str, app: str, session: Db, principal: Me
) -> AsyncIterator[AppContext]:
    ctx = await _context(session, principal, org, app, even_suspended=True)
    with audit.through(f"app/{ctx.app}"):
        yield ctx


#: The frame of every route `/me/apps/{org}/{app}/…`: 404 without a live grant, 409 `app_suspended`.
AppCtx = Annotated[AppContext, Depends(app_context, scope="function")]
#: The same, for the two gestures that only take access away (signing out, ending a session): a person of a
#: suspended app may still leave it.
LeavingAppCtx = Annotated[AppContext, Depends(app_context_even_suspended, scope="function")]


@asynccontextmanager
async def in_project(ctx: AppContext) -> AsyncIterator[AsyncSession]:
    """Another database session with the scope and the project of `ctx`: committed on exit, rolled back on
    error. For a stream, a background task or a conversation.

    It does not ask again whether the grant still holds: what runs for long asks that itself."""
    async with get_sessionmaker()() as session:
        _pin(session, ctx)
        with audit.through(f"app/{ctx.app}"):
            try:
                yield session
                await session.commit()
            except Exception:
                await session.rollback()
                await run_after_end(session)
                raise
            except BaseException:
                with suppress(Exception):
                    await session.rollback()
                await run_after_end(session)
                raise
            await run_after_commit(session)
