"""Row-level security of the personal notice tables, on a real PostgreSQL (S89-68, ADR 0246 §1).

A person's own session and the platform scope read a notice; another member of the same organisation, and the
organisation's administrator scope without that person, read none. Runs with `TRANIBOR_TEST_DATABASE_URL`.
"""

from __future__ import annotations

from typing import Any

import pytest
from sqlalchemy import select, text

from .conftest import without_postgres

pytestmark = [without_postgres, pytest.mark.asyncio]


async def test_rls_hides_a_notice_from_another_user(pg_app: Any) -> None:
    from tranibor_api.db.models import Membership, Organization, PersonalNotice, User
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        org = Organization(slug="a", name="A")
        session.add(org)
        await session.flush()
        users = {}
        for name in ("lea", "bob"):
            user = User(email=f"{name}@a.test", display_name=name)
            session.add(user)
            await session.flush()
            session.add(Membership(org_id=org.id, user_id=user.id, role="member"))
            users[name] = user.id
        for name, user_id in users.items():
            session.add(
                PersonalNotice(
                    org_id=org.id,
                    user_id=user_id,
                    kind="human_step",
                    reference=f"r-{name}",
                    payload={},
                    next_attempt_at=__import__("datetime").datetime.now(__import__("datetime").UTC),
                )
            )

    async def seen(scope: Any, as_user: str | None) -> set[str]:
        async with session_scope(orgs=scope) as session:
            if as_user is not None:
                await session.execute(text("SELECT set_config('app.current_user', :u, true)"), {"u": as_user})
            return {r.reference for r in (await session.execute(select(PersonalNotice))).scalars()}

    assert await seen("*", None) == {"r-lea", "r-bob"}, "the platform scope reads the loop's rows"
    assert await seen(["a"], users["lea"]) == {"r-lea"}
    assert await seen(["a"], users["bob"]) == {"r-bob"}
    assert await seen(["a"], None) == set(), "an administrator of the organisation reads no one's notices"
