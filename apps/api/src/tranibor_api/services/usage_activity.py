# SPDX-License-Identifier: Apache-2.0
"""Who was active in an organisation, by which door, in which month (ADR 0383).

A person is active when they write to an assistant or start work. Reading, approving, deciding and signing in
do not count. One row of `usage_activity` per (organisation, UTC month, person, door) says so: when it was
first and last true in the month, and how many times.

Two halves, so that no caller has to tell a person from a machine:

- the DOOR is stated once, where the person is authenticated (`state_door`: the REST API's identity in `deps`,
  the MCP transport), on the database session that serves them. A schedule, a trigger, a webhook, a worker, a
  run acting for a person and a machine account authenticate nobody there, so no door is stated;
- the ACTION is recorded where it is written (`record_activity`), in the same transaction. Without a door
  stated for that very person, it records nothing.

A turn that runs in a session of its own is handed the door by the request that starts it (`person_door`).
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from typing import Any, Final

from sqlalchemy import select
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_core import utcnow

from ..db.models.usage import UsageActivity
from .row_transfer import Tally

CONSOLE: Final = "console"
EMBED: Final = "embed"
CLI: Final = "cli"
EDITOR: Final = "editor"
CODE_SESSION: Final = "code_session"
API: Final = "api"
MCP: Final = "mcp"
#: An app a partner ships (ADR 0391). Its people are the partner's customers: counted at this door and not
#: among the active people (`usage_months.members_among`).
APP: Final = "app"
#: Every door a person acts through, in the order the reports show them.
DOORS: Final = (CONSOLE, EMBED, CLI, EDITOR, CODE_SESSION, API, MCP, APP)

#: Initiators (`services.initiator`) under which a person started the work item themselves.
STARTED_BY_THE_PERSON: Final = frozenset({"person", "mcp"})

_DOOR: Final = "tranibor.person_door"


def month_of(moment: datetime) -> date:
    """The first day of the UTC month `moment` is in."""
    return moment.astimezone(UTC).date().replace(day=1)


def state_door(session: AsyncSession, user_id: str, door: str | None) -> None:
    """This session serves a person who came through `door`. `None` states nothing."""
    if door is None:
        return
    if door not in DOORS:
        raise ValueError(f"unknown door `{door}`")
    session.info[_DOOR] = (user_id, door)


def person_door(session: AsyncSession, user_id: str) -> str | None:
    """The door `user_id` came through, or `None` when this session does not serve them at a door."""
    stated: tuple[str, str] | None = session.info.get(_DOOR)
    return stated[1] if stated is not None and stated[0] == user_id else None


async def record_activity(
    session: AsyncSession, org_id: str, user_id: str | None, *, through: str | None = None
) -> bool:
    """One more action of `user_id` in `org_id`, in the caller's transaction; whether it was counted.

    `through` names a narrower door than the one the person was authenticated at (a code session, opened from
    the CLI). It still takes a stated door: it never makes a person of a platform job."""
    if user_id is None or (door := person_door(session, user_id)) is None:
        return False
    now = utcnow()
    insert: Any = postgresql.insert if session.get_bind().dialect.name == "postgresql" else sqlite.insert
    fresh = insert(UsageActivity).values(
        org_id=org_id,
        month=month_of(now),
        user_id=user_id,
        door=through or door,
        first_at=now,
        last_at=now,
        actions=1,
    )
    await session.execute(
        fresh.on_conflict_do_update(
            index_elements=["org_id", "month", "user_id", "door"],
            set_={"last_at": fresh.excluded.last_at, "actions": UsageActivity.actions + 1},
        )
    )
    return True


async def record_app_visit(session: AsyncSession, org_id: str, user_id: str) -> None:
    """A person of an app opened it: they came in this month (S112-47). No action is counted. It is read
    first, so that a person is written once a month and not at each of their requests. The people of apps are
    in no count of the organisation's active people, so ADR 0383's "a reader is not active" stands."""
    month = month_of(utcnow())
    if await session.get(UsageActivity, (org_id, month, user_id, APP)) is not None:
        return
    now = utcnow()
    insert: Any = postgresql.insert if session.get_bind().dialect.name == "postgresql" else sqlite.insert
    await session.execute(
        insert(UsageActivity)
        .values(org_id=org_id, month=month, user_id=user_id, door=APP, first_at=now, last_at=now, actions=0)
        .on_conflict_do_nothing(index_elements=["org_id", "month", "user_id", "door"])
    )


async def record_started_work(
    session: AsyncSession, org_id: str, user_id: str, initiated_by: str | None
) -> bool:
    """A work item was created: the person was active when they started it themselves. One born of a schedule,
    a trigger, a finding, another work item, an eval, a trial or the demonstration is nobody's activity."""
    kind = (initiated_by or "").split(":", 1)[0]
    return kind in STARTED_BY_THE_PERSON and await record_activity(session, org_id, user_id)


async def merge_activity(session: AsyncSession, tally: Tally, source: str, target: str) -> None:
    """Two accounts of one person become one (ADR 0325): the source's rows are the target's. Where both were
    active in the same month by the same door, one row says so, with both their actions: a month still open
    counts the person once. A closed month's figures stay as they were."""
    rows = (
        await session.execute(select(UsageActivity).where(UsageActivity.user_id.in_((source, target))))
    ).scalars()
    held: dict[tuple[str, date, str], UsageActivity] = {}
    moving: list[UsageActivity] = []
    for row in rows:
        if row.user_id == target:
            held[(row.org_id, row.month, row.door)] = row
        else:
            moving.append(row)
    for row in moving:
        same = held.get((row.org_id, row.month, row.door))
        if same is None:
            row.user_id = target
            tally.add(tally.moved, "usage_activity")
            continue
        same.first_at = min(same.first_at, row.first_at)
        same.last_at = max(same.last_at, row.last_at)
        same.actions += row.actions
        await session.delete(row)
        tally.add(tally.dropped, "usage_activity")
    await session.flush()
