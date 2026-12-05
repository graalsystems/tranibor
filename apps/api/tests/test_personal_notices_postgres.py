"""Row-level security of the personal notice tables, on a real PostgreSQL (S89-68, ADR 0246 §1).

A person's own session and the platform scope read a notice; another member of the same organisation, and the
organisation's administrator scope without that person, read none. Runs with `TRANIBOR_TEST_DATABASE_URL`.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from typing import Any

import pytest
from sqlalchemy import select, text

from .conftest import without_postgres

pytestmark = [without_postgres, pytest.mark.asyncio]


async def test_rls_hides_a_notice_from_another_user(pg_app: Any) -> None:
    from tranibor_api.db.models import Membership, NoticeChannel, Organization, PersonalNotice, User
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
                    next_attempt_at=datetime.now(UTC),
                )
            )
            session.add(NoticeChannel(org_id=org.id, user_id=user_id, channels=[f"c-{name}"]))

    async def seen(scope: Any, as_user: str | None) -> set[str]:
        async with session_scope(orgs=scope) as session:
            if as_user is not None:
                await session.execute(text("SELECT set_config('app.current_user', :u, true)"), {"u": as_user})
            return {r.reference for r in (await session.execute(select(PersonalNotice))).scalars()}

    assert await seen("*", None) == {"r-lea", "r-bob"}, "the platform scope reads the loop's rows"
    assert await seen(["a"], users["lea"]) == {"r-lea"}
    assert await seen(["a"], users["bob"]) == {"r-bob"}
    assert await seen(["a"], None) == set(), "an administrator of the organisation reads no one's notices"

    async def orders(scope: Any, as_user: str | None) -> set[str]:
        async with session_scope(orgs=scope) as session:
            if as_user is not None:
                await session.execute(text("SELECT set_config('app.current_user', :u, true)"), {"u": as_user})
            return {c for r in (await session.execute(select(NoticeChannel))).scalars() for c in r.channels}

    assert await orders("*", None) == {"c-lea", "c-bob"}
    assert await orders(["a"], users["lea"]) == {"c-lea"}
    assert await orders(["a"], users["bob"]) == {"c-bob"}
    assert await orders(["a"], None) == set(), "nor anyone's order of channels"


class _SlowChannel:
    """Takes its time to send, so the two loops overlap; keeps what it sent."""

    def __init__(self) -> None:
        self.sent: list[str] = []

    async def send(self, session: Any, who: Any, payload: dict[str, Any]) -> str:
        await asyncio.sleep(0.3)
        self.sent.append(payload["refs"]["n"])
        return "sent"


async def test_two_loops_send_once(pg_app: Any) -> None:
    """Two replicas' loops over the same rows (`FOR UPDATE SKIP LOCKED`): each row leaves exactly once."""
    from tranibor_api.db.models import Membership, Organization, PersonalNotice, User
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import personal_notices

    async with session_scope(orgs="*") as session:
        org = Organization(slug="a", name="A")
        session.add(org)
        await session.flush()
        user = User(email="lea@a.test", display_name="lea")
        session.add(user)
        await session.flush()
        session.add(Membership(org_id=org.id, user_id=user.id, role="member"))
        for n in range(3):
            session.add(
                PersonalNotice(
                    org_id=org.id,
                    user_id=user.id,
                    kind="human_step",
                    reference=f"r{n}",
                    payload={"title": "t", "line": "l", "url": "u", "refs": {"n": f"r{n}"}},
                    next_attempt_at=datetime.now(UTC),
                )
            )
    channel = _SlowChannel()
    personal_notices.set_channels({"web_push": channel, "slack": channel, "email": channel})
    try:

        async def loop() -> dict[str, int]:
            async with session_scope(orgs="*") as session:
                return await personal_notices.deliver_due(session)

        first, second = await asyncio.gather(loop(), loop())
    finally:
        personal_notices.set_channels(None)
    assert sorted(channel.sent) == ["r0", "r1", "r2"], "no row is sent twice"
    assert first["sent"] + second["sent"] == 3
    async with session_scope(orgs="*") as session:
        rows = (await session.execute(select(PersonalNotice))).scalars().all()
    assert {r.status for r in rows} == {"sent"}
