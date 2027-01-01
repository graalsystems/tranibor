# SPDX-License-Identifier: Apache-2.0
"""A customer of an app, the people who have a grant on it and their sessions, for the tests of S112."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from starlette.requests import Request
from tranibor_api.app_sessions import AppCtx
from tranibor_api.db.models import WorkItem
from tranibor_api.deps import Db, Me
from tranibor_api.services.usage_activity import person_door, record_activity


@dataclass
class Customer:
    org_id: str
    project_id: str
    installation_id: str
    app: str


async def a_customer(app_slug: str, *, org: str = "northwind", confidential: bool = True) -> Customer:
    """One installation and its project, as S112-24 will make them; the organisation when it is missing."""
    from tranibor_api.db.models import AppInstallation, Organization, Project, WorkItem
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        organisation = (
            await session.execute(select(Organization).where(Organization.slug == org))
        ).scalar_one_or_none()
        if organisation is None:
            organisation = Organization(slug=org, name=org.title())
            session.add(organisation)
            await session.flush()
        project = Project(
            org_id=organisation.id,
            slug=f"c-{app_slug}",
            name=app_slug,
            status="active",
            config={"slug": f"c-{app_slug}", "org": org},
            confidential=confidential,
        )
        session.add(project)
        await session.flush()
        installation = AppInstallation(
            org_id=organisation.id,
            project_id=project.id,
            slug=app_slug,
            plugin="p",
            app_name="a",
            plugin_version="1.0.0",
            plugin_digest="sha256:0",
            customer=app_slug.title(),
            status="ready",
        )
        session.add(installation)
        session.add(WorkItem(project_id=project.id, tracker_key=f"{app_slug}-1", title="T", state="ready"))
        await session.flush()
        return Customer(organisation.id, project.id, installation.id, app_slug)


async def a_person(email: str, *customers: Customer, org_admin_of: str | None = None) -> str:
    """A user with a live grant on each of `customers`, and no membership unless asked."""
    from tranibor_api.db.models import AppGrant, Membership, User
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        user = (await session.execute(select(User).where(User.email == email))).scalar_one_or_none()
        if user is None:
            user = User(email=email, display_name=email.split("@", maxsplit=1)[0])
            session.add(user)
            await session.flush()
        for customer in customers:
            session.add(
                AppGrant(
                    org_id=customer.org_id,
                    installation_id=customer.installation_id,
                    user_id=user.id,
                    role="owner",
                )
            )
        if org_admin_of is not None:
            session.add(Membership(user_id=user.id, org_id=org_admin_of, role="org_admin"))
        return user.id


def a_request() -> Request:
    return Request({"type": "http", "headers": [], "client": ("127.0.0.1", 1), "method": "GET", "path": "/"})


async def a_session(user_id: str, customer: Customer, client: str = "browser") -> tuple[str, str]:
    """(session's id, signed value): what `joinApp` of S112-23 will do."""
    from tranibor_api.browser_sessions import app_session_value, open_app_session
    from tranibor_api.config import get_settings
    from tranibor_api.db.models import User
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        user = await session.get(User, user_id)
        assert user is not None
        row = await open_app_session(
            session,
            user,
            installation_id=customer.installation_id,
            client=client,
            request=a_request(),
            settings=get_settings(),
        )
        return row.id, app_session_value(row, get_settings())


def a_probe(app: Any) -> None:
    """A route of the list that says what `AppCtx` gave it: what every later story's handler receives."""

    async def probe(org: str, ctx: AppCtx, session: Db, principal: Me) -> dict[str, Any]:
        await record_activity(session, ctx.installation.org_id, ctx.principal.user_id)
        return {
            "org": ctx.org_slug,
            "installation": ctx.installation.id,
            "project": ctx.project.id,
            "role": ctx.role,
            "answers_for": sorted(ctx.answers_for),
            "client": ctx.client,
            "roles": [*principal.org_roles, *principal.project_roles, *principal.spaces, *principal.groups],
            "door": person_door(session, principal.user_id),
            "items": (await session.execute(select(WorkItem.tracker_key))).scalars().all(),
        }

    app.add_api_route("/api/v1/me/apps/{org}/{app}/_probe", probe, operation_id="readAppScreen")


def probe_path(app: str, org: str = "northwind") -> str:
    return f"/api/v1/me/apps/{org}/{app}/_probe"
