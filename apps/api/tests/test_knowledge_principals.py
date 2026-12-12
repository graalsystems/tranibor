"""The principals a person holds in an external knowledge index (S93-03, ADR 0291, contracts C1 and C5)."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

from httpx import AsyncClient

from .test_knowledge_rights import _uid


async def _org_id() -> str:
    from sqlalchemy import select
    from tranibor_api.db.models import Organization
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        return str(
            (
                await session.execute(select(Organization.id).where(Organization.slug == "northwind"))
            ).scalar_one()
        )


async def _user(email: str) -> Any:
    from sqlalchemy import select
    from tranibor_api.db.models import User
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        user = (await session.execute(select(User).where(User.email == email))).scalar_one()
        session.expunge(user)
        return user


async def _principals(email: str | None, **base: Any) -> tuple[str, ...]:
    from tranibor_api.db.session import session_scope
    from tranibor_api.knowledge.principals import principals_of

    org_id = await _org_id()
    user = await _user(email) if email else None
    async with session_scope(orgs="*") as session:
        return await principals_of(
            session, org_id=org_id, user=user, base=SimpleNamespace(index_config=base or None)
        )


async def _group(slug: str, external_id: str | None, members: list[str]) -> None:
    from tranibor_api.db.models import OrgGroup, OrgGroupMember
    from tranibor_api.db.session import session_scope

    org_id = await _org_id()
    async with session_scope(orgs="*") as session:
        group = OrgGroup(
            org_id=org_id,
            slug=slug,
            name=slug,
            source="scim" if external_id else "internal",
            external_id=external_id,
        )
        session.add(group)
        await session.flush()
        for user_id in members:
            session.add(OrgGroupMember(org_id=org_id, group_id=group.id, user_id=user_id))


async def _connected(
    email: str, connector: str, subject: str | None, *, url: str, name: str | None = None
) -> None:
    from tranibor_api.db.models import ConnectedAccount, OrgConnector
    from tranibor_api.db.session import session_scope

    org_id = await _org_id()
    user = await _user(email)
    async with session_scope(orgs="*") as session:
        session.add(
            OrgConnector(
                org_id=org_id, name=connector, kind="mcp", type="mcp", config={"url": url}, status="ok"
            )
        )
        await session.flush()
        session.add(
            ConnectedAccount(
                org_id=org_id,
                user_id=user.id,
                connector=connector,
                # gitleaks:allow
                secret_ref="store:x",
                subject=subject,
            )
        )


async def test_a_person_holds_their_lowercased_email(client: AsyncClient, admin: str) -> None:
    from tranibor_api.db.models import User
    from tranibor_api.db.session import session_scope
    from tranibor_api.knowledge.principals import principals_of

    assert await _principals("admin@northwind.dev") == ("user:admin@northwind.dev",)
    # The index compares exactly: an address stored in mixed case is sent in lower case.
    org_id = await _org_id()
    async with session_scope(orgs="*") as session:
        loud = User(email="Alice.Martin@Northwind.DEV", display_name="A")
        found = await principals_of(session, org_id=org_id, user=loud, base=None)
    assert found == ("user:alice.martin@northwind.dev",)


async def test_nobody_holds_no_principal_even_with_an_everyone_principal(
    client: AsyncClient, admin: str
) -> None:
    from tranibor_api.db.session import session_scope
    from tranibor_api.knowledge.principals import Reader, principals_of

    org_id = await _org_id()
    async with session_scope(orgs="*") as session:
        base = SimpleNamespace(index_config={"everyone_principal": "org:all"})
        assert await principals_of(session, org_id=org_id, user=None, base=base) == ()
        assert await Reader.nobody(org_id).principals(session, base) == ()


async def test_a_person_holds_the_directory_groups_they_belong_to(client: AsyncClient, admin: str) -> None:
    alice = await _uid(client, "alice@northwind.dev", org_role="viewer")
    bob = await _uid(client, "bob@northwind.dev", org_role="viewer")
    await _group("eng", "entra-eng", [alice, bob])
    await _group("ops", "entra-ops", [bob])
    await _group("internal", None, [alice])
    # An internal group has no directory identifier: it is not a principal in the index.
    assert await _principals("alice@northwind.dev") == ("user:alice@northwind.dev", "group:entra-eng")
    assert await _principals("bob@northwind.dev") == (
        "user:bob@northwind.dev",
        "group:entra-eng",
        "group:entra-ops",
    )


async def test_a_group_of_another_organisation_or_a_left_membership_is_not_a_principal(
    client: AsyncClient, admin: str
) -> None:
    from sqlalchemy import delete
    from tranibor_api.db.models import Membership, Organization, OrgGroup, OrgGroupMember
    from tranibor_api.db.session import session_scope

    alice = await _uid(client, "alice@northwind.dev", org_role="viewer")
    async with session_scope(orgs="*") as session:
        other = Organization(slug="other", name="Other")
        session.add(other)
        await session.flush()
        group = OrgGroup(org_id=other.id, slug="eng", name="eng", source="scim", external_id="elsewhere")
        session.add(group)
        await session.flush()
        session.add(OrgGroupMember(org_id=other.id, group_id=group.id, user_id=alice))
    await _group("eng", "entra-eng", [alice])
    assert await _principals("alice@northwind.dev") == ("user:alice@northwind.dev", "group:entra-eng")
    # The membership counts only while the person belongs to the organisation.
    async with session_scope(orgs="*") as session:
        await session.execute(delete(Membership).where(Membership.user_id == alice))
    assert await _principals("alice@northwind.dev") == ("user:alice@northwind.dev",)


async def test_an_atlassian_connected_account_gives_its_subject_and_no_other_does(
    client: AsyncClient, admin: str
) -> None:
    await _uid(client, "alice@northwind.dev", org_role="viewer")
    await _connected("alice@northwind.dev", "atlassian", "712020:abc", url="https://mcp.atlassian.com/v1/sse")
    await _connected("alice@northwind.dev", "other", "someone", url="https://mcp.example.org/v1/sse")
    await _connected("alice@northwind.dev", "lookalike", "x", url="https://atlassian.com.evil.example/mcp")
    assert await _principals("alice@northwind.dev") == (
        "user:alice@northwind.dev",
        "atlassian:712020:abc",
    )


async def test_an_atlassian_account_without_a_subject_adds_nothing(client: AsyncClient, admin: str) -> None:
    await _uid(client, "alice@northwind.dev", org_role="viewer")
    await _connected("alice@northwind.dev", "atlassian", None, url="https://mcp.atlassian.com/v1/sse")
    assert await _principals("alice@northwind.dev") == ("user:alice@northwind.dev",)


async def test_the_everyone_principal_of_the_base_is_added_once(client: AsyncClient, admin: str) -> None:
    assert await _principals("admin@northwind.dev", everyone_principal="org:all") == (
        "user:admin@northwind.dev",
        "org:all",
    )
    assert await _principals("admin@northwind.dev", everyone_principal=" ") == ("user:admin@northwind.dev",)
    assert await _principals("admin@northwind.dev", everyone_principal=None) == ("user:admin@northwind.dev",)
