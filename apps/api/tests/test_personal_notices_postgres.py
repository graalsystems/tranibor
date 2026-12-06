"""Row-level security of the personal notice tables, on a real PostgreSQL (S89-68, ADR 0246 §1).

A person's own session and the platform scope read a notice; another member of the same organisation, and the
organisation's administrator scope without that person, read none. Runs with `TRANIBOR_TEST_DATABASE_URL`.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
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


async def _seed(count: int, *, user: str = "lea") -> list[str]:
    """One organisation, one member, `count` due notices `r0`, `r1`, ... in that order of due time."""
    from tranibor_api.db.models import Membership, Organization, PersonalNotice, User
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        org = Organization(slug="a", name="A")
        session.add(org)
        await session.flush()
        member = User(email=f"{user}@a.test", display_name=user)
        session.add(member)
        await session.flush()
        session.add(Membership(org_id=org.id, user_id=member.id, role="member"))
        started = datetime.now(UTC) - timedelta(hours=1)
        for n in range(count):
            session.add(
                PersonalNotice(
                    org_id=org.id,
                    user_id=member.id,
                    kind="human_step",
                    reference=f"r{n}",
                    payload={"title": "t", "line": "l", "url": "u", "refs": {"n": f"r{n}"}},
                    next_attempt_at=started + timedelta(seconds=n),
                )
            )
    return [f"r{n}" for n in range(count)]


async def _status() -> dict[str, str]:
    from tranibor_api.db.models import PersonalNotice
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        return {r.reference: r.status for r in (await session.execute(select(PersonalNotice))).scalars()}


class _Scripted:
    """Sends everything, except the references named in `breaks`, which run `breaks[ref]` first."""

    def __init__(self, breaks: dict[str, Any]) -> None:
        self.breaks = breaks
        self.sent: list[str] = []

    async def send(self, session: Any, who: Any, payload: dict[str, Any]) -> str:
        ref = payload["refs"]["n"]
        if ref in self.breaks:
            await self.breaks[ref](session)
        self.sent.append(ref)
        return "sent"


async def test_a_database_error_in_one_unit_costs_only_that_unit(pg_app: Any) -> None:
    """A real database error aborts the transaction it happens in. Only the unit's savepoint keeps the abort
    from taking the sent mark of the row before it and the pass itself (red without `begin_nested`)."""
    from sqlalchemy import text
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import personal_notices

    await _seed(3)

    async def divide_by_zero(session: Any) -> None:
        await session.execute(text("SELECT 1/0"))

    channel = _Scripted({"r1": divide_by_zero})
    personal_notices.set_channels({"web_push": channel, "slack": channel, "email": channel})
    try:
        async with session_scope(orgs="*") as session:
            counts = await personal_notices.deliver_due(session)
    finally:
        personal_notices.set_channels(None)
    assert counts["sent"] == 2 and counts["waiting"] == 1
    assert channel.sent == ["r0", "r2"], "the row after the failing one is still served"
    assert await _status() == {"r0": "sent", "r1": "queued", "r2": "sent"}


class _Abort(BaseException):
    """What no `except Exception` catches: a cancellation, a shutdown."""


async def test_a_sent_mark_is_durable_before_the_next_unit_is_tried(pg_app: Any) -> None:
    """The pass dies on the second unit with something nothing catches, and its scope rolls back: the first
    row, already sent, stays `sent` in a fresh session (red without the commit after each unit)."""
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import personal_notices

    await _seed(2)

    async def die(session: Any) -> None:
        raise _Abort

    channel = _Scripted({"r1": die})
    personal_notices.set_channels({"web_push": channel, "slack": channel, "email": channel})
    try:
        with pytest.raises(_Abort):
            async with session_scope(orgs="*") as session:
                await personal_notices.deliver_due(session)
    finally:
        personal_notices.set_channels(None)
    status = await _status()
    assert status["r0"] == "sent", "the message left and its mark is committed"
    assert status["r1"] == "queued"


async def test_the_claim_skips_rows_another_transaction_holds(pg_app: Any) -> None:
    """`FOR UPDATE SKIP LOCKED` itself: a row locked by an open transaction is passed over, not waited for
    (the lease covers the committed claim; this covers a claim still in flight). Red without `skip_locked`."""
    from sqlalchemy import text
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import personal_notices

    await _seed(3)
    channel = _Scripted({})
    personal_notices.set_channels({"web_push": channel, "slack": channel, "email": channel})
    try:
        async with session_scope(orgs="*") as holder:
            await holder.execute(text("SELECT id FROM personal_notices WHERE reference = 'r0' FOR UPDATE"))

            async def other() -> dict[str, int]:
                async with session_scope(orgs="*") as session:
                    return await personal_notices.deliver_due(session)

            counts = await asyncio.wait_for(other(), timeout=10)
    finally:
        personal_notices.set_channels(None)
    assert counts["sent"] == 2 and sorted(channel.sent) == ["r1", "r2"]
    assert (await _status())["r0"] == "queued"


async def test_a_slow_pass_keeps_the_lease_of_the_rows_it_has_not_reached(pg_app: Any) -> None:
    """A pass that started long ago (its claim's lease is nearly spent) re-extends a person's rows before it
    serves them, so a second replica does not find them due while the first is still sending."""
    from tranibor_api.db.models import PersonalNotice
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import personal_notices

    await _seed(2)
    seen: dict[str, datetime] = {}

    async def look(session: Any) -> None:
        async with session_scope(orgs="*") as other:
            rows = (
                await other.execute(select(PersonalNotice).where(PersonalNotice.reference == "r1"))
            ).scalars()
            seen["r1"] = next(iter(rows)).next_attempt_at

    channel = _Scripted({"r0": look})
    personal_notices.set_channels({"web_push": channel, "slack": channel, "email": channel})
    try:
        async with session_scope(orgs="*") as session:
            stale = datetime.now(UTC) - timedelta(seconds=personal_notices.LEASE_S - 20)
            await personal_notices.deliver_due(session, now=stale)
    finally:
        personal_notices.set_channels(None)
    soon = datetime.now(UTC) + timedelta(seconds=personal_notices.LEASE_S - 60)
    assert seen["r1"].replace(tzinfo=None) > soon.replace(tzinfo=None), (
        "its lease was renewed, not nearly spent"
    )
