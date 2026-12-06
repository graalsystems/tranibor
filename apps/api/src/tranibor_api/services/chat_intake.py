# SPDX-License-Identifier: Apache-2.0
"""What the chat door does with a delivery its connector verified (S89-64, ADR 0267 §5, §7 and §8).

The door verifies at the installation (the connector's verifier), then this intake, in ONE transaction and
within `DEADLINE_S`: it claims the vendor's event id (a replay is `duplicate`), addresses the event to the
members whose PROVEN account is named in it, asks each member's rules what to do (`event_rules.decide`,
S89-66) and writes one journal row per addressee. Nothing leaves the transaction: what reaches outside
(a workflow, a notice, a Notion page) runs after the commit from the rows written here.

Addressing reads verified links only (`LinkedAccount.verified`), of the connector's provider and instance, and
only for a person who is still a member of the organisation. A declared link, a link of another instance, a
guest of a shared channel, a former member: `unmatched`, and the vendor id of that person is written nowhere.
The text of the event is never read here: the journal says what was decided.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Final

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_contracts import ChatEvent
from tranibor_core import utcnow

from ..db.models import ChatEventRecord, LinkedAccount, WebhookDelivery
from . import event_rules, triggers
from .linked_accounts import is_member

#: Slack answers within three seconds or retries (ADR 0267 §5). What the transaction holds is local; past this
#: the delivery is answered 503 and rolled back, so the vendor's retry finds nothing claimed.
DEADLINE_S: Final = 2.5
DELIVERY_SOURCE: Final = "chat"
OUTCOMES: Final = ("routed", "no_rule", "unmatched", "duplicate", "refused", "throttled", "ignored")
#: The longest event id kept in the dedup key (Slack's are a dozen characters).
MAX_EVENT_ID: Final = 120


@dataclass(frozen=True, slots=True)
class Decision:
    """What one addressee's rules decided: the outcome and the rule that acted."""

    outcome: str
    rule_id: str | None = None
    #: A code, set when a matching rule could not do what it says (`refused`).
    reason: str | None = None


def journal(
    session: AsyncSession, org_id: str, connector: str, source: str, outcome: str, **fields: str | None
) -> None:
    """One row: what was decided, never a payload, a text, a header or a person's vendor id. `fields` are
    the row's optional columns: `event_id`, `kind`, `user_id`, `rule_id`, `reason`."""
    session.add(
        ChatEventRecord(
            org_id=org_id,
            connector=connector,
            source=source,
            outcome=outcome,
            received_at=utcnow(),
            **fields,
        )
    )


async def journal_once_a_minute(
    session: AsyncSession,
    org_id: str,
    connector: str,
    source: str,
    outcome: str,
    reason: str | None = None,
    **fields: str | None,
) -> None:
    """Writes the row unless this connector already journaled the same outcome (and reason) this minute.
    Anyone can post to the door, and a signed workspace can post what it likes (buttons, replays): the
    journal must not grow with them. The first row of the minute says it happened, the minute's rate is
    bounded by one row a minute per connector, outcome and reason."""
    since = utcnow().replace(second=0, microsecond=0)
    seen = (
        await session.execute(
            select(ChatEventRecord.id)
            .where(
                ChatEventRecord.org_id == org_id,
                ChatEventRecord.connector == connector,
                ChatEventRecord.outcome == outcome,
                ChatEventRecord.reason == reason,
                ChatEventRecord.received_at >= since,
            )
            .limit(1)
        )
    ).first()
    if seen is None:
        journal(session, org_id, connector, source, outcome, reason=reason, **fields)


async def journal_refusal(
    session: AsyncSession, org_id: str, connector: str, source: str, reason: str
) -> None:
    """A delivery nobody vouches for: once a minute per connector and reason."""
    await journal_once_a_minute(session, org_id, connector, source, "refused", reason)


async def claim(session: AsyncSession, org_id: str, connector: str, event_id: str) -> bool:
    """Writes the delivery's dedup row; False when it is already there (a retry, a replay, a second replica).
    The row lives and dies with the transaction: a delivery rolled back is claimed by nobody."""
    scoped = f"{org_id}:{connector}:{event_id}"
    row = WebhookDelivery(
        source=DELIVERY_SOURCE, delivery_id=scoped, event_type="chat", ts=utcnow(), payload_digest=None
    )
    try:
        async with session.begin_nested():
            session.add(row)
            await session.flush()
    except IntegrityError:
        return False
    return True


async def addressed_members(session: AsyncSession, org_id: str, event: ChatEvent) -> list[str | None]:
    """One entry per addressee, in the event's order: the member's id, or `None` when no proven link names
    them. The link must be VERIFIED, of this provider and of the connector's instance (a person's own
    instance, when the delivery says one, must be it too), and its member must still be in the organisation.
    A member has one link per provider and instance (a unique key), and the connector's parse lists each
    mentioned id once, so a member is never addressed twice by one event."""
    found: list[str | None] = []
    for addressee in event.addressed:
        member: str | None = None
        if addressee.instance == event.instance:
            link = (
                await session.execute(
                    select(LinkedAccount).where(
                        LinkedAccount.org_id == org_id,
                        LinkedAccount.provider == event.source,
                        LinkedAccount.base_url == event.instance,
                        LinkedAccount.external_id == addressee.id,
                        LinkedAccount.verified.is_(True),
                    )
                )
            ).scalar_one_or_none()
            if link is not None and await is_member(session, org_id, link.user_id):
                member = link.user_id
        found.append(member)
    return found


async def route(session: AsyncSession, org_id: str, event: ChatEvent) -> str:
    """Journals the event's outcomes, one row per addressee: `accepted`, or `duplicate` for a replay."""
    if not await claim(session, org_id, event.connector, event.event_id[:MAX_EVENT_ID]):
        await journal_once_a_minute(
            session, org_id, event.connector, event.source, "duplicate", event_id=event.event_id
        )
        return "duplicate"
    members = await addressed_members(session, org_id, event) or [None]
    for member in members:
        if member is None:
            journal(
                session, org_id, event.connector, event.source, "unmatched",
                event_id=event.event_id, kind=event.kind,
            )  # fmt: skip
            continue
        decision = await event_rules.decide(session, org_id, event, member, now=utcnow())
        if decision.outcome == "no_rule":
            # The person's own rules did nothing: a project's trigger bound to this connector may offer them
            # work (S89-87, ADR 0267 section 15). Their rule, when it acts, has decided.
            outcome, reason = await triggers.from_chat(session, org_id, event, member)
            decision = Decision(outcome, None, reason)
        journal(
            session, org_id, event.connector, event.source, decision.outcome,
            event_id=event.event_id, kind=event.kind, user_id=member, rule_id=decision.rule_id,
            reason=decision.reason,
        )  # fmt: skip
    return "accepted"


async def intake(session: AsyncSession, org_id: str, event: ChatEvent) -> str:
    """`route`, within the vendor's deadline: `TimeoutError` rolls the request back (answered 503)."""
    async with asyncio.timeout(DEADLINE_S):
        return await route(session, org_id, event)


__all__ = [
    "DEADLINE_S",
    "Decision",
    "intake",
    "journal",
    "journal_once_a_minute",
    "journal_refusal",
    "route",
]
