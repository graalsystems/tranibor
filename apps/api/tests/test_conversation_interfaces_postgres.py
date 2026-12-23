# SPDX-License-Identifier: Apache-2.0
"""On PostgreSQL the DATABASE keeps what a service's card is fed with to the discussion's owner (ADR 0353,
migration `20261222_1300_conversation_interfaces`): a call's arguments and its whole result, read as them.

Every statement is plain SQL through a session scoped as a request scopes it: no application check stands
between the session and the rows. Runs only against a real PostgreSQL (`TRANIBOR_TEST_DATABASE_URL`, see
`docs/development.md`).
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.exc import DBAPIError

from .conftest import without_postgres

pytestmark = without_postgres


async def _kept_call() -> dict[str, str]:
    """Organisations `a` and `b`; in `a`, the owner's discussion with one kept call, and another member."""
    from tranibor_api.db.models import AgentSessionRecord, ConversationInterface, Organization, Project, User
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        org, elsewhere = Organization(slug="a", name="A"), Organization(slug="b", name="B")
        owner = User(oidc_sub="dev|owner@a.test", email="owner@a.test", display_name="owner")
        other = User(oidc_sub="dev|other@a.test", email="other@a.test", display_name="other")
        session.add_all([org, elsewhere, owner, other])
        await session.flush()
        project = Project(org_id=org.id, slug="p", name="p", status="active", config={"org": "a"})
        session.add(project)
        await session.flush()
        record = AgentSessionRecord(
            org_id=org.id,
            project_id=project.id,
            user_id=owner.id,
            kind="conversation",
            agent_slug="ask",
            agent_version=1,
            expires_at=datetime.now(UTC) + timedelta(hours=1),
        )
        session.add(record)
        await session.flush()
        session.add(
            ConversationInterface(
                org_id=org.id,
                conversation_id=record.id,
                user_id=owner.id,
                connector="tickets",
                operation="get_ticket",
                resource_uri="ui://tickets/ticket.html",
                arguments={"key": "OPS-1"},
                result={"content": []},
            )
        )
        return {"org": org.id, "record": record.id, "owner": owner.id, "other": other.id}


async def test_only_the_owner_and_the_platform_read_or_write_a_kept_call(pg_app: Any) -> None:
    from tranibor_api.db.models import ConversationInterface
    from tranibor_api.db.session import name_the_user, session_scope

    ids = await _kept_call()

    async def seen(user: str | None, orgs: Any) -> int:
        async with session_scope(orgs=orgs) as session:
            if user is not None:
                await name_the_user(session, user)
            return len((await session.execute(select(ConversationInterface.id))).scalars().all())

    assert await seen(ids["owner"], ["a"]) == 1
    assert await seen(ids["other"], ["a"]) == 0, "a colleague, whatever their role"
    assert await seen(None, ["a"]) == 0, "a session that names no one"
    assert await seen(ids["owner"], ["b"]) == 0, "another organisation"
    assert await seen(None, "*") == 1

    with pytest.raises(DBAPIError, match="row-level security"):
        async with session_scope(orgs=["a"]) as session:
            await name_the_user(session, ids["other"])
            session.add(
                ConversationInterface(
                    org_id=ids["org"],
                    conversation_id=ids["record"],
                    user_id=ids["owner"],
                    connector="tickets",
                    operation="get_ticket",
                    resource_uri="ui://tickets/ticket.html",
                )
            )
