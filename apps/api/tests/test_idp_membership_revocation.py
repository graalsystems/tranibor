"""An IdP sign-in revokes the organisation roles the IdP granted and no longer maps (S47-05, ADR 0100).

Only rows the provider created (`memberships.source = idp`) are ever revoked. Every test here fails
when the revocation, the provenance column or the last-admin guard is taken out.
"""

from __future__ import annotations

from typing import Any

import structlog.testing
from httpx import AsyncClient
from sqlalchemy import select

from .conftest import login
from .kits.idp_sign_in import EMAIL, ISSUER, idp, memberships, revocations, seed, sign_in, source

__all__ = ["idp"]


async def test_a_group_withdrawn_at_the_idp_withdraws_the_role(
    client: AsyncClient, org: str, idp: dict[str, Any]
) -> None:
    await sign_in(client, idp, ["choregos:northwind:approvers"])
    assert await memberships(client) == {("northwind", "approver")}
    assert await source("northwind") == "idp"
    await sign_in(client, idp, [])
    assert await memberships(client) == set()
    revoked = await revocations()
    assert len(revoked) == 1
    assert revoked[0].payload["role"] == "approver"


async def test_a_role_moved_to_another_org_at_the_idp_moves(
    client: AsyncClient, org: str, idp: dict[str, Any]
) -> None:
    from tranibor_api.db.models import Organization
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        session.add(Organization(slug="autre", name="Autre"))
    await sign_in(client, idp, ["choregos:northwind:contributors"])
    assert await memberships(client) == {("northwind", "contributor")}
    await sign_in(client, idp, ["choregos:autre:contributors"])
    assert await memberships(client) == {("autre", "contributor")}


async def test_a_manual_membership_survives_a_sign_in_without_groups(
    client: AsyncClient, org: str, idp: dict[str, Any]
) -> None:
    await seed("northwind", "org_admin", "manual")
    await sign_in(client, idp, [])
    assert await memberships(client) == {("northwind", "org_admin")}
    assert await revocations() == []


async def test_a_bootstrap_admin_mapped_by_the_idp_stays_manual(
    client: AsyncClient, org: str, idp: dict[str, Any]
) -> None:
    await seed("northwind", "org_admin", "manual")
    await seed("northwind", "org_admin", "manual", email="other@northwind.dev")
    await sign_in(client, idp, ["choregos:northwind:contributors"])
    assert await memberships(client) == {("northwind", "contributor")}  # the role follows the provider
    assert await source("northwind") == "manual"
    await sign_in(client, idp, [])
    assert await memberships(client) == {("northwind", "contributor")}
    assert await source("northwind") == "manual"
    assert await revocations() == []


async def test_the_last_org_admin_granted_by_the_idp_is_kept_and_logged(
    client: AsyncClient, org: str, idp: dict[str, Any]
) -> None:
    await sign_in(client, idp, ["choregos:northwind:org-admins"])
    assert await memberships(client) == {("northwind", "org_admin")}
    with structlog.testing.capture_logs() as logs:
        await sign_in(client, idp, [])
    assert await memberships(client) == {("northwind", "org_admin")}
    assert any(entry["event"] == "idp revocation skipped: last org_admin" for entry in logs)
    assert await revocations() == []


async def test_an_idp_org_admin_goes_when_another_administrator_exists(
    client: AsyncClient, org: str, idp: dict[str, Any]
) -> None:
    await seed("northwind", "org_admin", "manual", email="other@northwind.dev")
    await sign_in(client, idp, ["choregos:northwind:org-admins"])
    await sign_in(client, idp, [])
    assert await memberships(client) == set()
    assert len(await revocations()) == 1


async def test_the_development_login_revokes_nothing(client: AsyncClient, org: str) -> None:
    await seed("northwind", "approver", "idp", email="dev@northwind.dev")
    await login(client, "dev@northwind.dev")
    first = await memberships(client)
    await login(client, "dev@northwind.dev")
    assert await memberships(client) == first
    assert await source("northwind", "dev@northwind.dev") == "idp"
    assert await revocations() == []


async def test_an_instance_sign_in_leaves_an_organisation_with_its_own_provider_alone(
    client: AsyncClient, org: str, idp: dict[str, Any]
) -> None:
    """An instance sign-in does not speak for an organisation that has a provider of its own."""
    from tranibor_api import tenant_sign_in
    from tranibor_api.tenant_sign_in import OidcProvider, TenantSignIn

    await sign_in(client, idp, ["choregos:northwind:contributors"])

    async def resolver(_session: Any, hint: Any) -> TenantSignIn | None:
        if hint.org == "northwind":
            return TenantSignIn(org="northwind", oidc=OidcProvider(issuer=ISSUER, client_id="c"))
        return None

    tenant_sign_in.declare_sign_in_resolver(resolver)
    try:
        await sign_in(client, idp, [])
        assert await memberships(client) == {("northwind", "contributor")}
        assert await revocations() == []
    finally:
        tenant_sign_in.reset()


async def test_a_group_naming_a_former_slug_keeps_its_role(
    client: AsyncClient, org: str, idp: dict[str, Any]
) -> None:
    from .test_org_slug_aliases import _rename

    # The administrator who renames `northwind` signs in through the provider (the development login is off).
    await sign_in(client, idp, ["choregos:northwind:org-admins"])
    await _rename(client)
    await sign_in(client, idp, ["choregos:northwind:contributors"])
    await sign_in(client, idp, ["choregos:northwind:contributors"])
    assert await memberships(client) == {("fondation", "contributor")}
    assert await revocations() == []


async def test_a_revoked_role_withdraws_the_subscription_its_person_lent(
    client: AsyncClient, org: str, idp: dict[str, Any]
) -> None:
    """Out of the organisation, the person could no longer withdraw it themselves (#3174)."""
    from tranibor_api.db.models import Organization, User
    from tranibor_api.db.session import session_scope
    from tranibor_api.secret_store import get_secret_store, lent_subscription_name

    await sign_in(client, idp, ["tranibor:northwind:approvers"])
    store = get_secret_store()
    async with session_scope(orgs="*") as session:
        org_id = (
            await session.execute(select(Organization.id).where(Organization.slug == "northwind"))
        ).scalar_one()
        user_id = (await session.execute(select(User.id).where(User.email == EMAIL))).scalar_one()
        name = lent_subscription_name(user_id, "anthropic")
        await store.put(session, org_id, name, "lent-by-jo", user_id)
    await sign_in(client, idp, [])
    async with session_scope(orgs="*") as session:
        assert await store.meta(session, org_id, [name]) == {}
