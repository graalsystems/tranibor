# SPDX-License-Identifier: Apache-2.0
"""A platform administrator changes an address and merges two accounts of one person (#1679, ADR 0325)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from httpx import AsyncClient
from sqlalchemy import func, select
from tranibor_api.db.models import (
    ApiToken,
    ArtifactHead,
    AuditLog,
    ConnectedAccount,
    EventRule,
    Membership,
    NoticeChannel,
    Organization,
    OrgGroup,
    OrgGroupMember,
    User,
    UserAvatar,
    UserSession,
)
from tranibor_api.db.session import session_scope

BASE = "/api/v1/platform/users"


async def _user(email: str, **extra: object) -> str:
    async with session_scope(orgs="*") as session:
        user = User(email=email, display_name=email.split("@", maxsplit=1)[0], **extra)
        session.add(user)
        await session.flush()
        return user.id


async def _org_id() -> str:
    async with session_scope(orgs="*") as session:
        return (await session.execute(select(Organization.id))).scalar_one()


async def _row(user_id: str) -> User:
    async with session_scope(orgs="*") as session:
        return (await session.execute(select(User).where(User.id == user_id))).scalar_one()


async def _roles(user_id: str) -> dict[str | None, str]:
    async with session_scope(orgs="*") as session:
        rows = (await session.execute(select(Membership).where(Membership.user_id == user_id))).scalars()
        return {row.project_id: row.role for row in rows}


async def _audits(action: str) -> list[AuditLog]:
    async with session_scope(orgs="*") as session:
        return list((await session.execute(select(AuditLog).where(AuditLog.action == action))).scalars())


async def test_an_address_is_changed_normalised_and_audited(client: AsyncClient, admin: str) -> None:
    person = await _user("ada@old.test")
    response = await client.patch(f"{BASE}/{person}", json={"email": "  Ada@New.TEST "})
    assert response.status_code == 200, response.text
    assert response.json()["email"] == "ada@new.test"
    assert (await _row(person)).email == "ada@new.test"
    (entry,) = await _audits("user.email.change")
    assert entry.target_id == person
    assert entry.payload["before"] == "ada@old.test"
    assert entry.payload["after"] == "ada@new.test"


async def test_an_address_another_account_holds_is_refused_letter_case_aside(
    client: AsyncClient, admin: str
) -> None:
    await _user("Bob@Held.test")
    person = await _user("bob@other.test")
    response = await client.patch(f"{BASE}/{person}", json={"email": "bob@held.TEST"})
    assert response.status_code == 409
    assert response.json()["code"] == "email_taken"
    assert (await _row(person)).email == "bob@other.test"


async def test_a_malformed_address_and_a_machine_account_are_refused(client: AsyncClient, admin: str) -> None:
    person = await _user("eve@x.test")
    machine = await _user("robot@x.test", is_service=True)
    bad = await client.patch(f"{BASE}/{person}", json={"email": "not an address"})
    assert (bad.status_code, bad.json()["code"]) == (422, "email_invalid")
    refused = await client.patch(f"{BASE}/{machine}", json={"email": "robot2@x.test"})
    assert (refused.status_code, refused.json()["code"]) == (422, "machine_account")
    assert (await client.patch(f"{BASE}/nobody", json={"email": "a@b.test"})).status_code == 404


async def test_only_a_platform_administrator_may(client: AsyncClient, org: str) -> None:
    from .conftest import login

    person = await _user("ada@old.test")
    await login(client, "someone@northwind.dev")
    assert (await client.patch(f"{BASE}/{person}", json={"email": "a@b.test"})).status_code == 403
    assert (await client.post(f"{BASE}/{person}/merge-into/{person}")).status_code == 403
    assert (await client.get(BASE, params={"q": "ad"})).status_code == 403


async def test_the_search_finds_by_address_or_name(client: AsyncClient, admin: str) -> None:
    await _user("grace@hopper.test")
    body = (await client.get(BASE, params={"q": "HOPPER"})).json()
    assert [row["email"] for row in body["items"]] == ["grace@hopper.test"]
    assert body["truncated"] is False


async def _two_accounts() -> tuple[str, str]:
    """The source holds more than the target on every axis the merge decides."""
    org_id = await _org_id()
    source = await _user("ada@Old.test", oidc_sub="sub-old")
    target = await _user("ada@new.test")
    async with session_scope(orgs="*") as session:
        session.add(Membership(user_id=source, org_id=org_id, role="org_admin"))
        session.add(Membership(user_id=target, org_id=org_id, role="viewer"))
        group = OrgGroup(org_id=org_id, slug="crew", name="crew")
        session.add(group)
        await session.flush()
        for user in (source, target):
            session.add(OrgGroupMember(org_id=org_id, group_id=group.id, user_id=user))
        session.add(NoticeChannel(org_id=org_id, user_id=source, channels=["web_push"]))
        session.add(UserAvatar(user_id=source, content_type="image/webp", digest="d" * 64, content=b"x"))
        session.add(ApiToken(user_id=source, name="cli", hash="h" * 64, scopes=[]))
        session.add(ArtifactHead(org_id=org_id, owner_user_id=source, name="notes", origin="assistant"))
        # Owner-only tables (RLS on PostgreSQL): a rule moves, a connected account is ended.
        session.add(EventRule(org_id=org_id, user_id=source, name="mine", action="notify"))
        session.add(ConnectedAccount(org_id=org_id, user_id=source, connector="forge", secret_ref="store:x"))
        later = datetime.now(UTC) + timedelta(days=1)
        session.add(UserSession(user_id=source, channel="oidc", expires_at=later))
    return source, target


async def test_a_dry_run_reports_and_changes_nothing(client: AsyncClient, admin: str) -> None:
    source, target = await _two_accounts()
    response = await client.post(f"{BASE}/{source}/merge-into/{target}", params={"dry_run": "true"})
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["dry_run"] is True
    assert body["moved"]["notice_channels"] == 1
    assert body["dropped"]["api_tokens"] == 1
    assert (await _row(source)).email == "ada@Old.test"
    assert await _roles(target) == {None: "viewer"}
    assert not await _audits("user.merge")
    async with session_scope(orgs="*") as session:
        count = (await session.execute(select(func.count()).select_from(ApiToken))).scalar_one()
    assert count == 1


async def test_a_merge_moves_what_the_source_owns_and_retires_it(client: AsyncClient, admin: str) -> None:
    source, target = await _two_accounts()
    response = await client.post(f"{BASE}/{source}/merge-into/{target}")
    assert response.status_code == 200, response.text
    body = response.json()

    # The highest role of the two is kept, in one membership.
    assert await _roles(target) == {None: "org_admin"}
    assert await _roles(source) == {}
    async with session_scope(orgs="*") as session:
        # Moved: what the person chose; dropped on a clash: the target's own group membership stays.
        notice = (await session.execute(select(NoticeChannel))).scalar_one()
        assert notice.user_id == target
        assert (await session.execute(select(UserAvatar))).scalar_one().user_id == target
        members = (await session.execute(select(OrgGroupMember.user_id))).scalars().all()
        assert members == [target]
        # Ended, never moved: the tokens and the sessions.
        assert (await session.execute(select(func.count()).select_from(ApiToken))).scalar_one() == 0
        assert (await session.execute(select(func.count()).select_from(ConnectedAccount))).scalar_one() == 0
        assert (await session.execute(select(EventRule))).scalar_one().user_id == target
        assert (await session.execute(select(ArtifactHead))).scalar_one().owner_user_id == target
        ended = (
            (await session.execute(select(UserSession).where(UserSession.user_id == source))).scalars().all()
        )
        assert ended
        assert all(row.revoked_at is not None for row in ended)
    assert body["dropped"]["memberships"] == 1

    # The source is retired: no subject, an address nobody can assert; the subject goes to the target.
    retired = await _row(source)
    assert retired.oidc_sub is None
    assert retired.email == f"merged-{source}@merged.invalid"
    assert (await _row(target)).oidc_sub == "sub-old"
    (entry,) = await _audits("user.merge")
    assert (entry.target_id, entry.payload["source"]) == (target, source)
    assert entry.org_id is None

    # A retired account cannot be merged again, nor merged into.
    again = await client.post(f"{BASE}/{source}/merge-into/{target}")
    assert (again.status_code, again.json()["code"]) == (409, "already_merged")


async def test_a_merge_refuses_itself_and_machine_accounts(client: AsyncClient, admin: str) -> None:
    person = await _user("ada@x.test")
    machine = await _user("robot@x.test", is_service=True)
    own = await client.post(f"{BASE}/{person}/merge-into/{person}")
    assert (own.status_code, own.json()["code"]) == (422, "merge_into_self")
    for path in (f"{machine}/merge-into/{person}", f"{person}/merge-into/{machine}"):
        refused = await client.post(f"{BASE}/{path}")
        assert (refused.status_code, refused.json()["code"]) == (422, "machine_account")
    assert (await client.post(f"{BASE}/{person}/merge-into/ghost")).status_code == 404
