# SPDX-License-Identifier: Apache-2.0
"""A person is told before a connected account ends (S100-23, ADR 0388).

A source that renews no token (LinkedIn, for an ordinary application) is connected until that token ends, some
sixty days later. From `REMIND_BEFORE` before that end, its person receives one personal notice
(`account_ending`, ADR 0246) that names the connector and the day, and links to the page that connects it
again. Once per connection: the notice's reference holds the instant the connection ends, so connecting again
opens a new one, and closes a notice not sent yet (`still_ends`, read at delivery).

An account whose source renews its token has no end its person must know (`connected_accounts.ends_at`), and
one that has already ended is not told here: the console and the call that needs it say "reconnect".

The task loop calls `sweep_when_due` each minute; a replica sweeps at most once per `EVERY`.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any, Final

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_core import utcnow

from ..db.models import ConnectedAccount, Membership, Organization, OrgConnector
from ..tenant_host import org_base_url
from . import personal_notices
from .connected_accounts import CONNECTED, connect_url, ends_at

#: How long before the end the person is told. Shorter than the shortest token kept (seven days,
#: `connected_accounts.LASTING_ACCESS_S`), so that nobody is told on the day they connect.
REMIND_BEFORE: Final = timedelta(days=5)
#: How often a replica sweeps.
EVERY: Final = timedelta(hours=1)

_last_sweep: datetime | None = None


def _end_of(row: ConnectedAccount) -> datetime | None:
    ends = ends_at(row)
    return ends if ends is None or ends.tzinfo else ends.replace(tzinfo=UTC)


async def sweep(session: AsyncSession, *, now: datetime | None = None) -> int:
    """Tell each person whose connected account ends within `REMIND_BEFORE`; the number of notices queued."""
    moment = now or utcnow()
    rows = await session.execute(
        select(ConnectedAccount, Organization.slug)
        .join(Organization, Organization.id == ConnectedAccount.org_id)
        # A connector removed since has no page to connect it again.
        .join(
            OrgConnector,
            (OrgConnector.org_id == ConnectedAccount.org_id)
            & (OrgConnector.name == ConnectedAccount.connector),
        )
        .join(
            Membership,
            (Membership.org_id == ConnectedAccount.org_id) & (Membership.user_id == ConnectedAccount.user_id),
        )
        .where(
            ConnectedAccount.status == CONNECTED,
            ConnectedAccount.expires_at > moment,
            ConnectedAccount.expires_at <= moment + REMIND_BEFORE,
        )
        .order_by(ConnectedAccount.expires_at, ConnectedAccount.id)
    )
    told = 0
    for row, slug in rows.tuples().all():
        ends = _end_of(row)
        if ends is None:
            continue
        told += await personal_notices.queue(
            session,
            org_id=row.org_id,
            user_id=row.user_id,
            kind=personal_notices.ACCOUNT_ENDING,
            reference=f"{row.id}:{int(ends.timestamp())}",
            payload=personal_notices.account_ending_of(
                url=connect_url(slug, row.connector, console=await org_base_url(slug)),
                connector=row.connector,
                account_id=row.id,
                ends=ends,
            ),
        )
    return told


async def still_ends(session: AsyncSession, account_id: str, ends: Any) -> bool:
    """Whether the connection a notice tells of is still the one the person has: not disconnected, and not
    connected again since."""
    row = await session.get(ConnectedAccount, account_id)
    end = _end_of(row) if row is not None else None
    return end is not None and int(end.timestamp()) == ends


async def sweep_when_due(*, now: datetime | None = None) -> int:
    """The task loop's call: a sweep at most once per `EVERY` in this replica, in a session of its own."""
    from ..db.session import ALL_ORGS, session_scope

    global _last_sweep  # noqa: PLW0603 - the replica's own clock of its last sweep
    moment = now or utcnow()
    if _last_sweep is not None and moment - _last_sweep < EVERY:
        return 0
    _last_sweep = moment
    async with session_scope(orgs=ALL_ORGS) as session:
        return await sweep(session, now=moment)


def forget_the_last_sweep() -> None:
    """For a test: the next `sweep_when_due` sweeps."""
    global _last_sweep  # noqa: PLW0603
    _last_sweep = None
