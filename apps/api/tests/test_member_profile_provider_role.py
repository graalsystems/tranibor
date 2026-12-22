"""The profile says which role the identity provider sets at each sign-in (OR-1222-provider-role, ADR 0100).

`provider_role` is what the next sign-in applies: a role chosen by an administrator is replaced by it, a
removed person comes back with it. The first test signs the person in again to prove the announcement true.
"""

from __future__ import annotations

from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from .test_idp_membership_revocation import EMAIL, _memberships, _seed, _sign_in, idp

__all__ = ["idp"]


async def _user() -> Any:
    from tranibor_api.db.models import User
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        return (await session.execute(select(User).where(User.email == EMAIL))).scalar_one()


async def _role(subject: str | None, groups: list[str], default_org: str = "northwind") -> str | None:
    from tranibor_api.db.models import Organization, User
    from tranibor_api.db.session import session_scope
    from tranibor_api.group_roles import role_at_sign_in

    async with session_scope(orgs="*") as session:
        org = (
            await session.execute(select(Organization).where(Organization.slug == "northwind"))
        ).scalar_one()
        named = subject.replace("<org>", org.id) if subject else subject
        user = User(email="x@northwind.dev", display_name="x", oidc_sub=named, groups=groups)
        role = await role_at_sign_in(session, user, org, default_org)
        return str(role) if role else None


async def test_the_role_announced_is_the_one_the_next_sign_in_sets(
    client: AsyncClient, org: str, idp: dict[str, Any]
) -> None:
    await _seed("northwind", "org_admin", "manual", email="other@northwind.dev")
    groups = ["tranibor:northwind:org-admins"]
    await _sign_in(client, idp, groups)
    profile = f"/api/v1/orgs/northwind/members/{(await _user()).id}/profile"
    seen = (await client.get(profile)).json()
    assert (seen["org_role"], seen["provider_role"]) == ("org_admin", "org_admin")

    from tranibor_api.db.models import Membership
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        row = (
            await session.execute(select(Membership).where(Membership.user_id == (await _user()).id))
        ).scalar_one()
        row.role = "viewer"
    seen = (await client.get(profile)).json()
    assert (seen["org_role"], seen["provider_role"]) == ("viewer", "org_admin")
    await _sign_in(client, idp, groups)
    assert await _memberships(client) == {("northwind", "org_admin")}


async def test_groups_that_give_no_role_announce_none(
    client: AsyncClient, org: str, idp: dict[str, Any]
) -> None:
    await _seed("northwind", "contributor", "manual")
    await _sign_in(client, idp, ["maintainers", "tranibor:other:org-admins"])
    seen = (await client.get(f"/api/v1/orgs/northwind/members/{(await _user()).id}/profile")).json()
    assert seen["org_role"] == "contributor"
    assert seen["provider_role"] is None
    assert [g["slug"] for g in seen["groups"]] == ["maintainers"]


@pytest.mark.parametrize(
    ("subject", "groups", "default_org", "expected"),
    [
        ("u-1", ["viewers"], "northwind", "viewer"),
        ("u-1", ["viewers"], "other", None),
        ("u-1", ["viewers", "tranibor:northwind:approvers"], "northwind", "approver"),
        # The organisation's own provider: a bare group is the organisation's.
        ("tenant:<org>:u-1", ["viewers"], "other", "viewer"),
        # Another organisation's provider speaks for that one alone.
        ("tenant:elsewhere:u-1", ["tranibor:northwind:org-admins"], "northwind", None),
        # A development sign-in replaces no role, and a person never signed in has no group.
        ("dev|x@northwind.dev", ["viewers"], "northwind", None),
        (None, [], "northwind", None),
    ],
)
async def test_the_provider_that_signs_the_person_in_decides_what_a_group_gives(
    client: AsyncClient,
    org: str,
    subject: str | None,
    groups: list[str],
    default_org: str,
    expected: str | None,
) -> None:
    assert await _role(subject, groups, default_org) == expected
