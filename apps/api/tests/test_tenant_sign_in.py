# SPDX-License-Identifier: Apache-2.0
"""Each organisation signs in with its own identity provider (ADR 0108).

Two tenants: `acme` brings an OIDC provider, `globex` a SAML one served by an extension's route.
The resolver is the one an extension would declare; the core must confine whatever it vouches for.
"""

from __future__ import annotations

import os
import pathlib
from collections.abc import AsyncIterator, Iterator
from typing import Any
from urllib.parse import parse_qs, urlparse

import pytest
import respx
from httpx import ASGITransport, AsyncClient, Response

INSTANCE = "https://instance-idp.example.test/realms/choregos"
ACME = "https://login.acme.example/oauth2"
SAML_START = "/api/v1/saml/globex/login"

DISCOVERY = {
    "issuer": INSTANCE,
    "authorization_endpoint": f"{INSTANCE}/authorize",
    "token_endpoint": f"{INSTANCE}/token",
    "userinfo_endpoint": f"{INSTANCE}/userinfo",
}
ACME_DISCOVERY = {
    "issuer": ACME,
    "authorization_endpoint": f"{ACME}/authorize",
    "token_endpoint": f"{ACME}/token",
    "userinfo_endpoint": f"{ACME}/userinfo",
}


class Directory:
    """The extension's storage, as a test sets it."""

    def __init__(self) -> None:
        from tranibor_api.tenant_sign_in import OidcProvider, TenantSignIn

        self.tenants: dict[str, TenantSignIn] = {
            "acme": TenantSignIn(
                org="acme",
                oidc=OidcProvider(issuer=ACME, client_id="acme-client", client_secret="acme-secret"),
            ),
            "globex": TenantSignIn(org="globex", start_path=SAML_START),
        }
        self.domains = {"acme.example": "acme", "globex.example": "globex"}
        self.hints: list[Any] = []

    async def resolve(self, session: Any, hint: Any) -> Any:
        self.hints.append(hint)
        org = hint.org or self.domains.get(hint.email_domain or "")
        return self.tenants.get(org or "")


@pytest.fixture
def directory() -> Iterator[Directory]:
    from tranibor_api.edition import reset
    from tranibor_api.tenant_sign_in import declare_sign_in_resolver

    found = Directory()
    declare_sign_in_resolver(found.resolve)
    try:
        yield found
    finally:
        reset()


@pytest.fixture
async def client(tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[AsyncClient]:
    monkeypatch.setenv("TRANIBOR_DATABASE_URL", f"sqlite+aiosqlite:///{tmp_path}/tenants.db")
    monkeypatch.setenv("TRANIBOR_DEV_LOGIN_ENABLED", "false")
    monkeypatch.setenv("TRANIBOR_OIDC_ISSUER", INSTANCE)
    from tranibor_api.config import reset_settings_cache
    from tranibor_api.db import session as db_session
    from tranibor_api.db.models import Organization
    from tranibor_api.db.session import create_all, session_scope
    from tranibor_api.main import create_app
    from tranibor_api.routers.auth import forget_discovery

    reset_settings_cache()
    forget_discovery()
    await db_session.dispose_engine()
    application = create_app()
    await create_all()
    async with session_scope(orgs="*") as session:
        session.add_all([Organization(slug="acme", name="Acme"), Organization(slug="globex", name="Globex")])
    try:
        async with AsyncClient(transport=ASGITransport(app=application), base_url="http://test") as http:
            yield http
    finally:
        await db_session.dispose_engine()
        forget_discovery()
        reset_settings_cache()
        os.environ.pop("TRANIBOR_DATABASE_URL", None)


def _query(response: Any) -> dict[str, list[str]]:
    return parse_qs(urlparse(response.headers["location"]).query)


def _mock_discovery(mock: respx.MockRouter) -> None:
    mock.get(f"{INSTANCE}/.well-known/openid-configuration").mock(return_value=Response(200, json=DISCOVERY))
    mock.get(f"{ACME}/.well-known/openid-configuration").mock(return_value=Response(200, json=ACME_DISCOVERY))


async def _acme_sign_in(client: AsyncClient, userinfo: dict[str, Any]) -> tuple[Response, respx.Route]:
    """A whole sign-in through Acme's provider, which answers `userinfo`."""
    with respx.mock(assert_all_called=False) as mock:
        _mock_discovery(mock)
        token = mock.post(f"{ACME}/token").mock(
            return_value=Response(200, json={"access_token": "acme-access"})
        )
        mock.get(f"{ACME}/userinfo").mock(return_value=Response(200, json=userinfo))
        start = await client.get("/api/v1/auth/login", params={"login_hint": "bob@acme.example"})
        state = _query(start)["state"][0]
        done = await client.get("/api/v1/auth/callback", params={"code": "the-code", "state": state})
    return done, token


async def _memberships(client: AsyncClient) -> set[tuple[str, str]]:
    me = await client.get("/api/v1/me")
    assert me.status_code == 200, me.text
    return {(m["org"], m["role"]) for m in me.json()["memberships"]}


# ───────────────────────── which provider is asked ─────────────────────────


async def test_the_address_domain_picks_the_tenant_provider(
    client: AsyncClient, directory: Directory
) -> None:
    with respx.mock(assert_all_called=False) as mock:
        _mock_discovery(mock)
        response = await client.get("/api/v1/auth/login", params={"login_hint": "Bob@ACME.example"})
    assert response.status_code == 307
    assert response.headers["location"].startswith(f"{ACME}/authorize?")
    query = _query(response)
    assert query["client_id"] == ["acme-client"]
    assert query["login_hint"] == ["Bob@ACME.example"]
    assert directory.hints[-1].email_domain == "acme.example"


async def test_a_sign_in_link_per_organisation_picks_its_provider(
    client: AsyncClient, directory: Directory
) -> None:
    with respx.mock(assert_all_called=False) as mock:
        _mock_discovery(mock)
        response = await client.get("/api/v1/auth/login", params={"org": "acme"})
    assert response.headers["location"].startswith(f"{ACME}/authorize?")


async def test_another_protocol_starts_at_the_extension_route(
    client: AsyncClient, directory: Directory
) -> None:
    response = await client.get(
        "/api/v1/auth/login",
        params={"org": "globex", "redirect_to": "/p/globex", "login_hint": "a@globex.example"},
    )
    assert response.status_code == 307
    location = urlparse(response.headers["location"])
    assert location.path == SAML_START
    assert parse_qs(location.query) == {"redirect_to": ["/p/globex"], "login_hint": ["a@globex.example"]}


async def test_an_address_no_tenant_owns_goes_to_the_instance_provider(
    client: AsyncClient, directory: Directory
) -> None:
    with respx.mock(assert_all_called=False) as mock:
        _mock_discovery(mock)
        response = await client.get("/api/v1/auth/login", params={"login_hint": "carol@elsewhere.example"})
    assert response.headers["location"].startswith(f"{INSTANCE}/authorize?")
    assert _query(response)["client_id"] == ["choregos"]


async def test_without_a_resolver_the_instance_provider_answers(client: AsyncClient) -> None:
    with respx.mock(assert_all_called=False) as mock:
        _mock_discovery(mock)
        response = await client.get("/api/v1/auth/login", params={"org": "acme"})
    assert response.headers["location"].startswith(f"{INSTANCE}/authorize?")


async def test_a_resolver_answering_another_organisation_is_refused(
    client: AsyncClient, directory: Directory
) -> None:
    directory.tenants["globex"] = directory.tenants["acme"]
    response = await client.get("/api/v1/auth/login", params={"org": "globex"})
    assert response.status_code == 401


async def test_a_tenant_provider_without_discovery_fails_instead_of_being_guessed(
    client: AsyncClient, directory: Directory
) -> None:
    with respx.mock(assert_all_called=False) as mock:
        mock.get(f"{ACME}/.well-known/openid-configuration").mock(return_value=Response(404))
        response = await client.get("/api/v1/auth/login", params={"org": "acme"})
    assert response.status_code == 503
    assert "protocol/openid-connect" not in response.text


async def test_explicit_endpoints_need_no_discovery(client: AsyncClient, directory: Directory) -> None:
    from tranibor_api.tenant_sign_in import OidcProvider, TenantSignIn

    directory.tenants["acme"] = TenantSignIn(
        org="acme",
        oidc=OidcProvider(
            issuer=ACME,
            client_id="acme-client",
            authorization_endpoint="https://sso.acme.example/auth",
            token_endpoint="https://sso.acme.example/token",
            userinfo_endpoint="https://sso.acme.example/me",
        ),
    )
    with respx.mock(assert_all_called=True):  # no request at all is expected
        response = await client.get("/api/v1/auth/login", params={"org": "acme"})
    assert response.headers["location"].startswith("https://sso.acme.example/auth?")


# ───────────────────────── what a tenant provider may grant ─────────────────────────


async def test_a_tenant_sign_in_grants_roles_in_its_tenant_only(
    client: AsyncClient, directory: Directory
) -> None:
    from sqlalchemy import select
    from tranibor_api.db.models import Organization, User
    from tranibor_api.db.session import session_scope

    done, token = await _acme_sign_in(
        client,
        {
            "sub": "u-1",
            "email": "bob@acme.example",
            "name": "Bob",
            "groups": ["org-admins", "choregos:globex:org-admins"],
        },
    )
    assert done.status_code == 307, done.text
    # The code is exchanged with Acme's client, not the instance's.
    sent = parse_qs(token.calls.last.request.content.decode())
    assert sent["client_id"] == ["acme-client"] and sent["client_secret"] == ["acme-secret"]
    assert await _memberships(client) == {("acme", "org_admin")}
    async with session_scope(orgs="*") as session:
        acme = (await session.execute(select(Organization).where(Organization.slug == "acme"))).scalar_one()
        user = (await session.execute(select(User).where(User.email == "bob@acme.example"))).scalar_one()
    assert user.oidc_sub == f"tenant:{acme.id}:u-1"


async def test_a_tenant_provider_cannot_sign_in_another_tenant_address(
    client: AsyncClient, directory: Directory
) -> None:
    from sqlalchemy import select
    from tranibor_api.db.models import User
    from tranibor_api.db.session import session_scope

    done, _ = await _acme_sign_in(
        client, {"sub": "u-2", "email": "eve@globex.example", "groups": ["org-admins"]}
    )
    assert done.status_code == 401
    assert "does not belong to organisation 'acme'" in done.text
    assert client.cookies.get("tranibor_session") is None
    async with session_scope(orgs="*") as session:
        assert (await session.execute(select(User).where(User.email == "eve@globex.example"))).first() is None


async def test_a_tenant_provider_cannot_sign_in_an_address_no_tenant_owns(
    client: AsyncClient, directory: Directory
) -> None:
    done, _ = await _acme_sign_in(client, {"sub": "u-3", "email": "mallory@gmail.example"})
    assert done.status_code == 401


async def test_an_unverified_address_is_refused(client: AsyncClient, directory: Directory) -> None:
    done, _ = await _acme_sign_in(
        client, {"sub": "u-4", "email": "bob@acme.example", "email_verified": False}
    )
    assert done.status_code == 401
    assert "not verified" in done.text


async def test_a_tenant_provider_relinks_a_member_of_its_domain_and_audits_it(
    client: AsyncClient, directory: Directory
) -> None:
    """An organisation that switches to its own provider must not lock out the members it already has."""
    from sqlalchemy import select
    from tranibor_api.db.models import AuditLog, User
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        session.add(User(email="bob@acme.example", display_name="Bob", oidc_sub="instance-uuid-1"))
    done, _ = await _acme_sign_in(client, {"sub": "u-1", "email": "bob@acme.example"})
    assert done.status_code == 307, done.text
    async with session_scope(orgs="*") as session:
        user = (await session.execute(select(User).where(User.email == "bob@acme.example"))).scalar_one()
        actions = [row.action for row in (await session.execute(select(AuditLog))).scalars()]
    assert user.oidc_sub.startswith("tenant:") and user.oidc_sub.endswith(":u-1")
    assert "user.relink" in actions


async def test_a_tenant_provider_still_refuses_an_unverified_member_address(
    client: AsyncClient, directory: Directory
) -> None:
    from tranibor_api.db.models import User
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        session.add(User(email="bob@acme.example", display_name="Bob", oidc_sub="instance-uuid-1"))
    done, _ = await _acme_sign_in(
        client, {"sub": "u-1", "email": "bob@acme.example", "email_verified": False}
    )
    assert done.status_code == 401


async def test_a_tenant_that_lost_its_provider_mid_sign_in_is_refused(
    client: AsyncClient, directory: Directory
) -> None:
    with respx.mock(assert_all_called=False) as mock:
        _mock_discovery(mock)
        start = await client.get("/api/v1/auth/login", params={"org": "acme"})
        del directory.tenants["acme"]
        done = await client.get(
            "/api/v1/auth/callback", params={"code": "c", "state": _query(start)["state"][0]}
        )
    assert done.status_code == 401
    assert "no longer signs in with its own OIDC provider" in done.text


# ───────────────────────── another protocol, through the public finish ─────────────────────────


async def _finish(org: str | None, email: str, sub: str, groups: list[str]) -> int:
    from tranibor_api.db.session import session_scope
    from tranibor_api.errors import ApiError
    from tranibor_api.routers.auth import terminer_la_connexion

    try:
        async with session_scope(orgs="*") as session:
            response = await terminer_la_connexion(
                session, email=email, nom="", sujet=sub, groupes=groups, cible="/", canal="saml", org=org
            )
    except ApiError as refused:
        return refused.status_code
    return response.status_code


async def _roles_of(email: str) -> set[tuple[str, str]]:
    from sqlalchemy import select
    from tranibor_api.db.models import Membership, Organization, User
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        rows = await session.execute(
            select(Organization.slug, Membership.role)
            .join(Membership, Membership.org_id == Organization.id)
            .join(User, User.id == Membership.user_id)
            .where(User.email == email)
        )
        return {(slug, role) for slug, role in rows.all()}


async def test_a_saml_sign_in_is_confined_like_an_oidc_one(client: AsyncClient, directory: Directory) -> None:
    status = await _finish(
        "globex", "ann@globex.example", "saml-1", ["contributors", "choregos:acme:org-admins"]
    )
    assert status == 307
    assert await _roles_of("ann@globex.example") == {("globex", "contributor")}

    assert await _finish("globex", "bob@acme.example", "saml-2", ["org-admins"]) == 401
    assert await _roles_of("bob@acme.example") == set()


async def test_an_extension_sign_in_keeps_its_identity_handling(
    client: AsyncClient, directory: Directory
) -> None:
    """`terminer_la_connexion(org=...)` is not an OIDC sign-in: it does not bind to a subject (ADR 0100)."""
    from sqlalchemy import select
    from tranibor_api.db.models import User
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        session.add(User(email="ann@globex.example", display_name="Ann", oidc_sub="instance-uuid-2"))
    assert await _finish("globex", "ann@globex.example", "saml-1", ["contributors"]) == 307
    async with session_scope(orgs="*") as session:
        ann = (await session.execute(select(User).where(User.email == "ann@globex.example"))).scalar_one()
    assert ann.oidc_sub == "instance-uuid-2", "the extension path must not re-bind the account"


async def test_two_tenants_may_issue_the_same_subject(client: AsyncClient, directory: Directory) -> None:
    assert await _finish("globex", "ann@globex.example", "same", ["contributors"]) == 307
    assert await _finish("acme", "bob@acme.example", "same", ["contributors"]) == 307


async def test_without_an_organisation_the_finish_is_unchanged(client: AsyncClient) -> None:
    assert await _finish(None, "ops@instance.example", "s", ["choregos:acme:viewers"]) == 307
    assert await _roles_of("ops@instance.example") == {("acme", "viewer")}


# ───────────────────────── the seam itself ─────────────────────────


def test_a_tenant_sign_in_has_exactly_one_way_in() -> None:
    from tranibor_api.tenant_sign_in import OidcProvider, TenantSignIn

    provider = OidcProvider(issuer=ACME, client_id="c")
    with pytest.raises(ValueError, match="not both"):
        TenantSignIn(org="acme", oidc=provider, start_path=SAML_START)
    with pytest.raises(ValueError, match="not both"):
        TenantSignIn(org="acme")
    with pytest.raises(ValueError, match="path on this API"):
        TenantSignIn(org="acme", start_path="https://evil.example/login")
    with pytest.raises(ValueError, match="path on this API"):
        TenantSignIn(org="acme", start_path="//evil.example/login")
    with pytest.raises(ValueError, match="together"):
        OidcProvider(issuer=ACME, client_id="c", token_endpoint=f"{ACME}/token")


def test_the_email_domain_is_lowercased() -> None:
    from tranibor_api.tenant_sign_in import email_domain

    assert email_domain("Bob@ACME.Example ") == "acme.example"
    assert email_domain("bob") is None
    assert email_domain("bob@") is None
    assert email_domain(None) is None


async def test_a_groups_map_translates_the_provider_groups(client: AsyncClient, directory: Directory) -> None:
    from tranibor_api.tenant_sign_in import OidcProvider, TenantSignIn

    directory.tenants["acme"] = TenantSignIn(
        org="acme",
        oidc=OidcProvider(
            issuer=ACME,
            client_id="acme-client",
            groups_map={"5f1c-readers-guid": "viewers"},
        ),
    )
    done, _ = await _acme_sign_in(
        client,
        {"sub": "u-9", "email": "bob@acme.example", "groups": ["5f1c-readers-guid", "org-admins"]},
    )
    assert done.status_code == 307, done.text
    # The mapped id grants its role; `org-admins`, which the map does not list, does not count.
    assert await _memberships(client) == {("acme", "viewer")}


def test_the_mapped_groups_ignore_a_claim_that_is_not_a_list() -> None:
    from tranibor_api.tenant_sign_in import OidcProvider

    provider = OidcProvider(issuer=ACME, client_id="c", groups_map={"a": "viewers"})
    assert provider.mapped_groups("a") == []
    assert provider.mapped_groups(["a", "b"]) == ["viewers"]
    assert OidcProvider(issuer=ACME, client_id="c").mapped_groups(["x"]) == ["x"]


# ───────────────── the person's token, sealed and exchanged at the tenant's provider ─────────────────


@pytest.fixture
def sealed_store(monkeypatch: pytest.MonkeyPatch) -> Iterator[Any]:
    """An in-memory secret store, so a sign-in's sealed refresh token can be read back."""
    from tranibor_api import secret_store

    store = secret_store.FakeSecretStore()
    monkeypatch.setattr(secret_store, "_OVERRIDE", [store])
    yield store


async def _acme_sign_in_with_refresh(client: AsyncClient) -> tuple[str, str]:
    """A whole sign-in through Acme's provider, which hands a refresh token. Returns (user id, org id)."""
    from sqlalchemy import select
    from tranibor_api.db.models import Organization, User
    from tranibor_api.db.session import session_scope

    with respx.mock(assert_all_called=False) as mock:
        _mock_discovery(mock)
        mock.post(f"{ACME}/token").mock(
            return_value=Response(200, json={"access_token": "acme-access", "refresh_token": "acme-refresh"})
        )
        mock.get(f"{ACME}/userinfo").mock(
            return_value=Response(200, json={"sub": "u-1", "email": "bob@acme.example", "name": "Bob"})
        )
        start = await client.get("/api/v1/auth/login", params={"login_hint": "bob@acme.example"})
        state = _query(start)["state"][0]
        done = await client.get("/api/v1/auth/callback", params={"code": "the-code", "state": state})
    assert done.status_code == 307, done.text
    async with session_scope(orgs="*") as session:
        acme = (await session.execute(select(Organization).where(Organization.slug == "acme"))).scalar_one()
        user = (await session.execute(select(User).where(User.email == "bob@acme.example"))).scalar_one()
    return user.id, acme.id


async def test_a_tenant_sign_in_seals_the_providers_refresh_token_in_its_organisation_only(
    client: AsyncClient, directory: Directory, sealed_store: Any
) -> None:
    """Issue 2958: only the instance provider's branch sealed the token, so `user_exchange` could never find
    a tenant member's."""
    from tranibor_api.services.identity_exchange import refresh_secret_name

    user_id, org_id = await _acme_sign_in_with_refresh(client)

    assert list(sealed_store.values) == [(org_id, refresh_secret_name(user_id))]
    assert sealed_store.values[(org_id, refresh_secret_name(user_id))][0] == "acme-refresh"


async def test_a_tenant_members_token_is_refreshed_and_exchanged_at_the_tenants_provider(
    client: AsyncClient, directory: Directory, sealed_store: Any
) -> None:
    """The refresh token is Acme's: it goes to Acme's token endpoint with Acme's client, never to the
    instance's issuer, which could not honour it."""
    from types import SimpleNamespace

    from tranibor_adapters.fakes.identity_provider import FakeIdentityProvider
    from tranibor_adapters.token_exchange import claims_of
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.identity_exchange import (
        USER_EXCHANGE,
        Acting,
        exchanged_token,
        set_exchange_transport,
    )

    user_id, org_id = await _acme_sign_in_with_refresh(client)
    connector = SimpleNamespace(
        name="supplier",
        config={"identity_modes": ["user_exchange"], "token_exchange": {"audience": "supplier-mcp"}},
    )
    idp = FakeIdentityProvider(refresh_tokens={"acme-refresh": "u-1"})
    set_exchange_transport(idp.transport())
    try:
        async with session_scope(orgs="*") as session:
            token = await exchanged_token(
                session, connector, Acting(mode=USER_EXCHANGE, user_id=user_id, org_id=org_id)
            )
    finally:
        set_exchange_transport(None)

    assert claims_of(token)["aud"] == "supplier-mcp"
    # Acme's client asked, both for the refresh and for the exchange: the instance's client would be
    # refused by Acme's provider, and Acme's refresh token means nothing to the instance's.
    assert [f["grant_type"] for f in idp.requests] == [
        "refresh_token",
        "urn:ietf:params:oauth:grant-type:token-exchange",
    ]
    assert all(f["client_id"] == "acme-client" and f["client_secret"] == "acme-secret" for f in idp.requests)
    assert idp.requests[0]["refresh_token"] == "acme-refresh"


# ───────────────────────── an account the SCIM push created ─────────────────────────


async def _instance_sign_in(client: AsyncClient, userinfo: dict[str, Any]) -> Response:
    """A whole sign-in through the instance's provider, which answers `userinfo`."""
    with respx.mock(assert_all_called=False) as mock:
        _mock_discovery(mock)
        mock.post(f"{INSTANCE}/token").mock(
            return_value=Response(200, json={"access_token": "instance-access"})
        )
        mock.get(f"{INSTANCE}/userinfo").mock(return_value=Response(200, json=userinfo))
        start = await client.get("/api/v1/auth/login", params={"login_hint": "carol@elsewhere.example"})
        assert start.headers["location"].startswith(f"{INSTANCE}/authorize?")
        state = _query(start)["state"][0]
        return await client.get("/api/v1/auth/callback", params={"code": "the-code", "state": state})


async def _placeholder(email: str) -> None:
    from tranibor_api.db.models import User
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        session.add(User(email=email, display_name="Pushed", oidc_sub=f"scim|{email}"))


async def _subject_and_audit(email: str) -> tuple[str | None, list[str]]:
    from sqlalchemy import select
    from tranibor_api.db.models import AuditLog, User
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        user = (await session.execute(select(User).where(User.email == email))).scalar_one()
        actions = [
            row.action
            for row in (
                await session.execute(select(AuditLog).where(AuditLog.target_id == user.id))
            ).scalars()
        ]
    return user.oidc_sub, actions


async def test_a_tenant_provider_links_an_account_the_scim_push_created_in_its_domain_and_audits_it(
    client: AsyncClient, directory: Directory
) -> None:
    await _placeholder("bob@acme.example")
    done, _ = await _acme_sign_in(client, {"sub": "u-1", "email": "bob@acme.example"})
    assert done.status_code == 307, done.text
    sub, actions = await _subject_and_audit("bob@acme.example")
    assert sub is not None and sub.startswith("tenant:") and sub.endswith(":u-1")
    assert "user.link" in actions


async def test_a_tenant_provider_cannot_link_an_account_the_scim_push_created_in_another_tenant(
    client: AsyncClient, directory: Directory
) -> None:
    await _placeholder("eve@globex.example")
    done, _ = await _acme_sign_in(client, {"sub": "u-2", "email": "eve@globex.example"})
    assert done.status_code == 401
    assert "does not belong to organisation 'acme'" in done.text
    sub, actions = await _subject_and_audit("eve@globex.example")
    assert sub == "scim|eve@globex.example"
    assert "user.link" not in actions


async def test_the_instance_provider_cannot_link_an_account_the_scim_push_created_for_a_tenant_with_its_own(
    client: AsyncClient, directory: Directory
) -> None:
    """Acme's members sign in through Acme's provider: the instance's cannot take their placeholder."""
    await _placeholder("bob@acme.example")
    done = await _instance_sign_in(
        client, {"sub": "instance-bob", "email": "bob@acme.example", "email_verified": True}
    )
    assert done.status_code == 401, done.text
    assert "its organisation's own provider" in done.text
    sub, actions = await _subject_and_audit("bob@acme.example")
    assert sub == "scim|bob@acme.example"
    assert "user.link" not in actions


async def test_the_instance_provider_links_an_account_the_scim_push_created_in_a_domain_no_tenant_owns(
    client: AsyncClient, directory: Directory
) -> None:
    await _placeholder("carol@elsewhere.example")
    done = await _instance_sign_in(
        client, {"sub": "instance-carol", "email": "carol@elsewhere.example", "email_verified": True}
    )
    assert done.status_code == 307, done.text
    sub, actions = await _subject_and_audit("carol@elsewhere.example")
    assert sub == "instance-carol"
    assert "user.link" in actions
