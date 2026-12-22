# SPDX-License-Identifier: Apache-2.0
"""A member's space comes with their membership, and every member has one (S105-03, ADR 0348 §3).

Each path that makes a person a member writes their space in the same transaction; a migration creates the
missing ones and can be replayed; `space_of` reads a member's space and refuses anyone else.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from .conftest import login


async def _user(email: str, **extra: Any) -> Any:
    from tranibor_api.db.models import User
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        found = (await session.execute(select(User).where(User.email == email))).scalar_one_or_none()
        if found is not None:
            return found
        user = User(email=email, display_name=email.split("@", 1)[0], **extra)
        session.add(user)
        await session.flush()
        return user


async def _organisation(slug: str = "northwind") -> Any:
    from tranibor_api.db.models import Organization
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        return (await session.execute(select(Organization).where(Organization.slug == slug))).scalar_one()


async def _spaces(org_slug: str = "northwind") -> dict[str, str]:
    """owner id → slug of the organisation's spaces, read without the module under test."""
    from tranibor_api.db.models import Organization, Project
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        rows = await session.execute(
            select(Project.owner_user_id, Project.slug)
            .join(Organization, Organization.id == Project.org_id)
            .where(Organization.slug == org_slug, Project.kind == "personal")
        )
        return {str(owner): str(slug) for owner, slug in rows.all()}


async def _member_without_space(email: str, org_slug: str = "northwind", **extra: Any) -> Any:
    """A membership written the way a release before S105-03 (or an extension) did: no space with it."""
    from tranibor_api.db.models import Membership
    from tranibor_api.db.session import session_scope

    user = await _user(email, **extra)
    organisation = await _organisation(org_slug)
    async with session_scope(orgs="*") as session:
        session.add(Membership(user_id=user.id, org_id=organisation.id, role="viewer"))
    return user


# -- each membership path -----------------------------------------------------------------------------------


async def test_an_administrator_s_addition_creates_the_space(client: AsyncClient, admin: str) -> None:
    from tranibor_api.services.spaces import personal_slug

    added = await client.post(
        "/api/v1/orgs/northwind/members", json={"email": "ada@northwind.dev", "role": "viewer"}
    )
    assert added.status_code == 201, added.text
    ada = await _user("ada@northwind.dev")
    assert (await _spaces())[ada.id] == personal_slug(ada.id)


async def test_an_addition_to_one_project_creates_the_space(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    added = await client.post(
        "/api/v1/orgs/northwind/members",
        json={"email": "bo@northwind.dev", "role": "contributor", "project_slug": project["slug"]},
    )
    assert added.status_code == 201, added.text
    assert (await _user("bo@northwind.dev")).id in await _spaces()


async def test_an_addition_that_fails_leaves_no_space(client: AsyncClient, admin: str) -> None:
    """A refused addition (an unknown project) writes no space."""
    refused = await client.post(
        "/api/v1/orgs/northwind/members",
        json={"email": "cy@northwind.dev", "role": "contributor", "project_slug": "nowhere"},
    )
    assert refused.status_code == 404, refused.text
    assert len(await _spaces()) == 1  # the administrator's, from their own sign-in


async def test_a_sign_in_that_makes_a_member_creates_the_space(client: AsyncClient, org: str) -> None:
    await login(client, "admin@northwind.dev")
    admin = await _user("admin@northwind.dev")
    assert admin.id in await _spaces()


async def test_the_bootstrap_creates_its_administrators_spaces(app: Any) -> None:
    from tranibor_api.bootstrap import bootstrap_installation
    from tranibor_api.config import Settings

    await bootstrap_installation(
        Settings(
            bootstrap_org="acme", bootstrap_org_name="ACME", bootstrap_admins="alice@acme.test, bob@acme.test"
        )
    )
    alice, bob = await _user("alice@acme.test"), await _user("bob@acme.test")
    assert set(await _spaces("acme")) == {alice.id, bob.id}


async def test_a_new_organisation_s_creator_has_their_space_in_it(client: AsyncClient, admin: str) -> None:
    from tranibor_api import edition
    from tranibor_api.services import org_setup

    edition.declare(edition.ENTERPRISE, features=frozenset({"multi-org"}))
    try:
        created = await client.post("/api/v1/orgs", json={"slug": "fresh", "name": "Fresh"})
        assert created.status_code == 201, created.text
    finally:
        edition.reset()
    await org_setup.drain()
    assert (await _user(admin)).id in await _spaces("fresh")


async def test_a_merge_gives_the_target_its_space_in_the_organisations_it_joins(
    client: AsyncClient, admin: str
) -> None:
    source = await _member_without_space("ada@old.test")
    target = await _user("ada@new.test")
    merged = await client.post(f"/api/v1/platform/users/{source.id}/merge-into/{target.id}")
    assert merged.status_code == 200, merged.text
    spaces = await _spaces()
    assert target.id in spaces and source.id not in spaces


async def test_a_machine_account_gets_no_space(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    created = await client.post(f"/api/v1/projects/{project['id']}/machine-accounts", json={"slug": "ci-bot"})
    assert created.status_code == 201, created.text
    assert set(await _spaces()) == {(await _user(admin)).id}


# -- space_of -----------------------------------------------------------------------------------------------


async def test_space_of_refuses_a_non_member_and_a_machine(client: AsyncClient, admin: str) -> None:
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.spaces import NOT_A_MEMBER, NotAMemberError, space_of

    organisation = await _organisation()
    stranger = await _user("stranger@elsewhere.test")
    robot = await _member_without_space("robot@northwind.dev", is_service=True)
    for who in (stranger, robot):
        async with session_scope(orgs="*") as session:
            with pytest.raises(NotAMemberError) as refused:
                await space_of(session, organisation, who)
        assert refused.value.status_code == 404
        assert refused.value.extra["code"] == NOT_A_MEMBER
    assert stranger.id not in await _spaces() and robot.id not in await _spaces()


async def test_space_of_reads_a_member_s_space(client: AsyncClient, admin: str) -> None:
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.spaces import space_of

    organisation, user = await _organisation(), await _user(admin)
    before = await _spaces()
    async with session_scope(orgs="*") as session:
        assert (await space_of(session, organisation, user)).slug == before[user.id]
    assert await _spaces() == before


def test_the_lookup_that_answered_nothing_is_gone() -> None:
    from tranibor_api.services import spaces

    assert not hasattr(spaces, "find_personal_space")
    assert not hasattr(spaces, "personal_space")


# -- the migration ------------------------------------------------------------------------------------------

MIGRATION = (
    Path(__file__).resolve().parents[1]
    / "src/tranibor_api/migrations/versions/20261221_1300_s105_03_spaces_for_members.py"
)


def _migration() -> Any:
    spec = importlib.util.spec_from_file_location("s105_03_spaces_for_members", MIGRATION)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


async def test_the_migration_creates_the_missing_spaces_and_replays_to_nothing(
    client: AsyncClient, admin: str
) -> None:
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.spaces import personal_slug

    migration = _migration()
    ada = await _member_without_space("ada@northwind.dev")
    robot = await _member_without_space("robot@northwind.dev", is_service=True)
    stranger = await _user("stranger@elsewhere.test")
    before = await _spaces()
    assert ada.id not in before

    async with session_scope(orgs="*") as session:
        connection = await session.connection()
        created = await connection.run_sync(migration.upgrade_rows)
    assert created == 1
    after = await _spaces()
    assert after == {**before, ada.id: personal_slug(ada.id)}
    assert robot.id not in after and stranger.id not in after

    async with session_scope(orgs="*") as session:
        connection = await session.connection()
        assert await connection.run_sync(migration.upgrade_rows) == 0
    assert await _spaces() == after


async def test_space_of_creates_a_missing_space_and_says_so(client: AsyncClient, admin: str) -> None:
    """A membership written without `after_membership_started` (an extension, a replica of the previous
    release): the member still gets their space, and the log names the organisation and the person."""
    import structlog.testing
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.spaces import space_of

    user = await _member_without_space("late@northwind.dev")
    organisation = await _organisation()
    assert user.id not in await _spaces()
    with structlog.testing.capture_logs() as logs:
        async with session_scope(orgs="*") as session:
            space = await space_of(session, organisation, user)
    assert (await _spaces())[user.id] == space.slug
    (said,) = [entry for entry in logs if entry["event"] == "spaces.created_on_read"]
    assert said["org"] == "northwind" and said["user"] == user.id
    with structlog.testing.capture_logs() as again:
        async with session_scope(orgs="*") as session:
            await space_of(session, organisation, user)
    assert not [entry for entry in again if entry["event"] == "spaces.created_on_read"]
