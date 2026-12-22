"""An identity provider that signs a person in: its mock, the sign-in, the organisation roles it leaves."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any
from urllib.parse import parse_qs, urlparse

import pytest
import respx
from httpx import AsyncClient, Response
from sqlalchemy import select

ISSUER = "https://idp.example.test/realms/x"
EMAIL = "jo@northwind.dev"


@pytest.fixture
async def idp(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[dict[str, Any]]:
    """An instance provider whose userinfo answers `state["groups"]`."""
    from tranibor_api.config import reset_settings_cache
    from tranibor_api.routers.auth import forget_discovery

    monkeypatch.setenv("TRANIBOR_DEV_LOGIN_ENABLED", "false")
    monkeypatch.setenv("TRANIBOR_OIDC_ISSUER", ISSUER)
    monkeypatch.setenv("TRANIBOR_PUBLIC_URL", "http://front.test")
    reset_settings_cache()
    forget_discovery()
    state: dict[str, Any] = {"groups": []}
    with respx.mock(assert_all_called=False) as mock:
        mock.get(f"{ISSUER}/.well-known/openid-configuration").mock(
            return_value=Response(
                200,
                json={
                    "issuer": ISSUER,
                    "authorization_endpoint": f"{ISSUER}/authorize",
                    "token_endpoint": f"{ISSUER}/token",
                    "userinfo_endpoint": f"{ISSUER}/userinfo",
                },
            )
        )
        mock.post(f"{ISSUER}/token").mock(return_value=Response(200, json={"access_token": "at-1"}))
        mock.get(f"{ISSUER}/userinfo").mock(
            side_effect=lambda _request: Response(
                200, json={"sub": "u-1", "email": EMAIL, "name": "Jo", "groups": state["groups"]}
            )
        )
        yield state
    reset_settings_cache()
    forget_discovery()


async def sign_in(client: AsyncClient, idp: dict[str, Any], groups: list[str]) -> None:
    idp["groups"] = groups
    start = await client.get("/api/v1/auth/login")
    assert start.status_code == 307, start.text
    state = parse_qs(urlparse(start.headers["location"]).query)["state"][0]
    done = await client.get("/api/v1/auth/callback", params={"code": "c", "state": state})
    assert done.status_code == 307, done.text


async def memberships(client: AsyncClient) -> set[tuple[str, str]]:
    me = (await client.get("/api/v1/me")).json()
    return {(m["org"], m["role"]) for m in me["memberships"]}


async def revocations() -> list[Any]:
    from tranibor_api.db.models import AuditLog
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        stmt = select(AuditLog).where(AuditLog.action == "member.revoke")
        return list((await session.execute(stmt)).scalars().all())


async def seed(slug: str, role: str, source: str, email: str = EMAIL) -> None:
    from tranibor_api.db.models import Membership, Organization, User
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        org = (await session.execute(select(Organization).where(Organization.slug == slug))).scalar_one()
        found = (await session.execute(select(User).where(User.email == email))).scalar_one_or_none()
        user = found or User(email=email, display_name=email)
        session.add(user)
        await session.flush()
        session.add(Membership(user_id=user.id, org_id=org.id, role=role, source=source))


async def source(slug: str, email: str = EMAIL) -> str | None:
    from tranibor_api.db.models import Membership, Organization, User
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        stmt = (
            select(Membership.source)
            .join(User, User.id == Membership.user_id)
            .join(Organization, Organization.id == Membership.org_id)
            .where(User.email == email, Organization.slug == slug, Membership.project_id.is_(None))
        )
        return (await session.execute(stmt)).scalar_one_or_none()
