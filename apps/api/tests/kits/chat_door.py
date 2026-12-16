"""What the chat door's tests and the Socket Mode tests share (S89-64, S89-65): the organisation, the
workspace, a member, a proven link and the journal's rows. Test modules never import each other."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select

ORG = "/api/v1/orgs/northwind"
TEAM = "T0NORTH"
INSTANCE = f"https://slack.com/{TEAM}"
BOT = "U0BOT"


async def _member(client: AsyncClient, email: str) -> str:
    added = await client.post(f"{ORG}/members", json={"email": email, "role": "contributor"})
    assert added.status_code == 201, added.text
    return str(added.json()["user_id"])


async def _link(
    user_id: str,
    slack_id: str,
    *,
    verified: bool = True,
    instance: str = INSTANCE,
    org_slug: str = "northwind",
    provider: str = "slack",
) -> None:
    from tranibor_api.db.models import LinkedAccount, Organization
    from tranibor_api.db.session import session_scope
    from tranibor_core import utcnow

    async with session_scope() as session:
        org_id = (
            await session.execute(select(Organization.id).where(Organization.slug == org_slug))
        ).scalar_one()
        session.add(
            LinkedAccount(
                org_id=org_id,
                user_id=user_id,
                provider=provider,
                base_url=instance,
                external_id=slack_id,
                login=slack_id,
                verified=verified,
                verified_at=utcnow() if verified else None,
                connector=provider if verified else None,
                created_by="x@northwind.dev",
            )
        )


async def _rows() -> list[Any]:
    from tranibor_api.db.models import ChatEventRecord
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        found = (
            await session.execute(select(ChatEventRecord).order_by(ChatEventRecord.received_at))
        ).scalars()
        return list(found)


def _by(rows: list[Any], outcome: str) -> list[Any]:
    return [r for r in rows if r.outcome == outcome]


@dataclass
class IntakeClock:
    """The intake's clock, still unless a test moves it: the journal keeps one row a minute per outcome, so a
    clock that runs would write a second row whenever a test's requests cross a minute (#3210)."""

    now: datetime

    def advance(self, by: timedelta) -> None:
        self.now += by


def pin_the_intake_clock(monkeypatch: pytest.MonkeyPatch) -> IntakeClock:
    """Stops `chat_intake.utcnow` in the middle of the current minute; the test moves it with `advance`."""
    from tranibor_api.services import chat_intake
    from tranibor_core import utcnow

    clock = IntakeClock(utcnow().replace(second=30, microsecond=0))
    monkeypatch.setattr(chat_intake, "utcnow", lambda: clock.now)
    return clock
