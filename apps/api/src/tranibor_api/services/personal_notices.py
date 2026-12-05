# SPDX-License-Identifier: Apache-2.0
"""A person is told in person, by a link (ADR 0246): the notice outbox, its payload and its delivery.

- **`queue`** writes one row per (person, kind, reference) in the act's own transaction, inside a savepoint:
  its own failure is logged (`notice.queue_failed`) and the act commits. Nothing is sent from the act.
- **`payload_of`** is the one place a notice's words are built, for every channel: a closed title per kind, a
  line of references (the project's slug and the work item's key), a link on the organisation's console
  address. Never a step's question, a work item's title, an event's text; a marked work item (ADR 0114 §6)
  gets `WITHHELD` as its line.
- **`deliver_due`** is the API loop's: it claims the rows due (`FOR UPDATE SKIP LOCKED`), closes `moot` the
  ones whose thing no longer waits for the person, and tries the person's channels in their order. A channel
  answers `sent`, `not_reachable` (the next channel at once) or fails (retried with a growing delay, five
  attempts, then the next channel). A row no channel took is closed `undelivered`: recorded, never silent.
  More than `SEVERAL_ABOVE` rows due for one person in one pass become one message of kind `several`.

Channels, to destinations nobody types: `slack` (a direct message to the Slack user id of the person's
verified linked account of the connector's team), `email` (the person's own address, through the
organisation's named `notify` e-mail connector), `web_push` (ADR 0194's sender, not built yet: always
`not_reachable`). The organisation names which of its connectors carry notices in
`organizations.settings["notice_connectors"]` (`{"slack": <chat connector>, "email": <notify connector>}`).
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Iterable, Sequence
from contextlib import suppress
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Final, Literal, Protocol

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_core import Message, utcnow
from tranibor_core.restricted import WITHHELD, is_marked

from ..db.models import (
    HumanRequest,
    LinkedAccount,
    Membership,
    NoticeChannel,
    Organization,
    OrgConnector,
    PersonalNotice,
    Project,
    User,
    WorkItem,
)
from ..db.models.notices import MOOT, QUEUED, SENT, UNDELIVERED
from ..db.session import in_platform_scope
from ..logging import get_logger
from ..tenant_host import org_base_url
from .human_assignee import StepAssignee, assignee_of_the_request

log = get_logger("tranibor.personal_notices")

#: The kinds this build queues and delivers. ADR 0246 §1 lists six; each of the others joins with the story
#: that queues it (proposals S89-67, event notices S89-66, offers S89-76 on, waiting runs S89-55), with its
#: title and its line here.
HUMAN_STEP: Final = "human_step"
HUMAN_STEP_REMINDER: Final = "human_step_reminder"
SEVERAL: Final = "several"
KINDS: Final = (HUMAN_STEP, HUMAN_STEP_REMINDER)

TITLES: Final = {
    HUMAN_STEP: "A step is waiting for you",
    HUMAN_STEP_REMINDER: "A step is still waiting for you",
    SEVERAL: "Several things are waiting for you",
}

CHANNELS: Final = ("web_push", "slack", "email")
#: The channel whose copy no third party keeps readable first (ADR 0246 §4).
DEFAULT_ORDER: Final = CHANNELS
MAX_ATTEMPTS: Final = 5
BACKOFF_S: Final = 60
BATCH: Final = 200
SEVERAL_ABOVE: Final = 3
Outcome = Literal["sent", "not_reachable"]


# ───────────────────────────────── the payload ──────────────────────────────────


def payload_of(
    kind: str, *, project_slug: str, tracker_key: str, url: str, marked: bool, request_id: str | None = None
) -> dict[str, Any]:
    """The notice's words, for every channel: a title from the closed table, one line of references, a link.

    It takes no content: a step's question, a work item's title, an event's text have no parameter here."""
    if kind not in TITLES or kind == SEVERAL:
        raise ValueError(f"`{kind}` is not a personal notice kind")
    line = WITHHELD if marked else f"{project_slug} · {tracker_key}"
    return {
        "kind": kind,
        "title": TITLES[kind],
        "line": line,
        "url": url,
        "refs": {"request_id": request_id} if request_id else {},
    }


def several_of(count: int, url: str) -> dict[str, Any]:
    """One message for what is due in numbers: it names the count and links to the console, nothing else."""
    return {
        "kind": SEVERAL,
        "title": TITLES[SEVERAL],
        "line": f"{count} things are waiting for you.",
        "url": url,
        "refs": {},
    }


# ───────────────────────────────── queueing ─────────────────────────────────────


async def queue(
    session: AsyncSession,
    *,
    org_id: str,
    user_id: str,
    kind: str,
    reference: str,
    payload: dict[str, Any],
    now: datetime | None = None,
) -> bool:
    """Queue one notice; `True` when a row was written. A second call with the same person, kind and reference
    writes nothing. It never raises: a failure is logged and the caller's act goes on."""
    if kind not in KINDS:
        log.warning("notice.queue_failed", kind=kind, error="unknown kind")
        return False
    try:
        async with session.begin_nested(), in_platform_scope(session):
            exists = (
                await session.execute(
                    select(PersonalNotice.id).where(
                        PersonalNotice.user_id == user_id,
                        PersonalNotice.kind == kind,
                        PersonalNotice.reference == reference,
                    )
                )
            ).first()
            if exists is not None:
                return False
            session.add(
                PersonalNotice(
                    org_id=org_id,
                    user_id=user_id,
                    kind=kind,
                    reference=reference,
                    payload=payload,
                    next_attempt_at=now or utcnow(),
                )
            )
            await session.flush()
        return True
    except IntegrityError:
        return False  # another replica queued it first
    except Exception as error:  # a notice never fails the act
        log.warning("notice.queue_failed", kind=kind, error=f"{type(error).__name__}: {error}"[:200])
        return False


async def member_by_address(session: AsyncSession, org_id: str, address: str) -> User | None:
    """The member of the organisation an address names, or `None`."""
    async with in_platform_scope(session):
        return (
            await session.execute(
                select(User)
                .join(Membership, Membership.user_id == User.id)
                .where(Membership.org_id == org_id, func.lower(User.email) == address.strip().lower())
                .limit(1)
            )
        ).scalar_one_or_none()


async def tell_the_step(
    session: AsyncSession,
    *,
    item: WorkItem,
    row: HumanRequest,
    kind: str = HUMAN_STEP,
    assignee: StepAssignee | None = None,
) -> bool:
    """Queue the notice of a request for the person it is addressed to (`assignee`, else the request's own),
    and nobody else: a step addressed to a group alone queues nothing, an address that names no member is
    journaled `notice.no_addressee`. Never raises."""
    try:
        who = assignee if assignee is not None else await assignee_of_the_request(session, item, row)
        if who is None or not who.user:
            return False
        project = await session.get(Project, item.project_id)
        if project is None:
            return False
        member = await member_by_address(session, project.org_id, who.user)
        if member is None:
            log.info("notice.no_addressee", request_id=row.id, kind=kind)
            return False
        organisation = await session.get(Organization, project.org_id)
        base = await org_base_url(organisation.slug if organisation is not None else None)
        payload = payload_of(
            kind,
            project_slug=project.slug,
            tracker_key=item.tracker_key,
            url=f"{base}/p/{project.slug}/items/{item.id}",
            marked=is_marked(item),
            request_id=row.id,
        )
        return await queue(
            session, org_id=project.org_id, user_id=member.id, kind=kind, reference=row.id, payload=payload
        )
    except Exception as error:
        log.warning("notice.queue_failed", kind=kind, error=f"{type(error).__name__}: {error}"[:200])
        return False


# ───────────────────────────────── the channels ─────────────────────────────────


@dataclass(frozen=True)
class Recipient:
    organisation: Organization
    user: User


class Channel(Protocol):
    async def send(self, session: AsyncSession, who: Recipient, payload: dict[str, Any]) -> Outcome: ...


class Notifier(Protocol):
    async def send(self, channel: str, message: Message) -> None: ...


#: For tests: `{channel name: Channel}` in place of the real channels, and a notifier factory in place of the
#: adapters' (`(channel, configuration) -> Notifier`).
_CHANNELS: dict[str, Channel] = {}
_NOTIFIERS: list[Callable[[str, dict[str, Any]], Notifier]] = []


def set_channels(channels: dict[str, Channel] | None) -> None:
    _CHANNELS.clear()
    if channels:
        _CHANNELS.update(channels)


def set_notifier_factory(factory: Callable[[str, dict[str, Any]], Notifier] | None) -> None:
    _NOTIFIERS.clear()
    if factory is not None:
        _NOTIFIERS.append(factory)


def _notifier(channel: str, configuration: dict[str, Any]) -> Notifier:
    if _NOTIFIERS:
        return _NOTIFIERS[0](channel, configuration)
    if channel == "slack":
        from tranibor_adapters.notify.slack import SlackNotifier

        return SlackNotifier(bot_token=str(configuration["bot_token"]))
    from tranibor_adapters import build

    notifier: Notifier = build("notify", "email", configuration)
    return notifier


def _message(payload: dict[str, Any]) -> Message:
    """A link and words, never an action: a notice is no decision (ADR 0246 §6)."""
    return Message(title=str(payload["title"]), body=str(payload["line"]), url=str(payload["url"]))


async def _connector(session: AsyncSession, organisation: Organization, channel: str) -> OrgConnector | None:
    named = ((organisation.settings or {}).get("notice_connectors") or {}).get(channel)
    if not isinstance(named, str) or not named:
        return None
    kind, type_name = ("chat", "slack") if channel == "slack" else ("notify", "email")
    return (
        await session.execute(
            select(OrgConnector).where(
                OrgConnector.org_id == organisation.id,
                OrgConnector.name == named,
                OrgConnector.kind == kind,
                OrgConnector.type == type_name,
            )
        )
    ).scalar_one_or_none()


async def _resolved(session: AsyncSession, connector: OrgConnector) -> dict[str, Any] | None:
    from ..secret_store import resolved_configuration

    try:
        return await resolved_configuration(
            session, connector.org_id, connector.kind, connector.type, connector.config, connector.secret_refs
        )
    except Exception as error:  # a connector that cannot be read has nothing to send through
        log.info("notice.connector_unreadable", connector=connector.name, error=type(error).__name__)
        return None


class SlackChannel:
    """A direct message from the organisation's Slack app to the Slack user id of the person's VERIFIED
    linked account whose team is the connector's. A declared account, another team's, or a connector with no
    bot token is `not_reachable`. Never through a project's `notify` connector."""

    async def send(self, session: AsyncSession, who: Recipient, payload: dict[str, Any]) -> Outcome:
        connector = await _connector(session, who.organisation, "slack")
        if connector is None:
            return "not_reachable"
        team = str((connector.config or {}).get("team_id") or "")
        if not team:
            return "not_reachable"
        account = (
            await session.execute(
                select(LinkedAccount).where(
                    LinkedAccount.org_id == who.organisation.id,
                    LinkedAccount.user_id == who.user.id,
                    LinkedAccount.provider == "slack",
                    LinkedAccount.base_url == f"https://slack.com/{team}",
                    LinkedAccount.verified.is_(True),
                )
            )
        ).scalar_one_or_none()
        if account is None:
            return "not_reachable"
        configuration = await _resolved(session, connector)
        if not configuration or not configuration.get("bot_token"):
            return "not_reachable"
        from .egress import egress_scope

        async with egress_scope(session, who.organisation, "api", "personal.notice"):
            await _notifier("slack", configuration).send(account.external_id, _message(payload))
        return "sent"


class EmailChannel:
    """The person's own address as the platform knows it (`users.email`), through the `notify` e-mail
    connector the organisation names for notices. No route takes an address."""

    async def send(self, session: AsyncSession, who: Recipient, payload: dict[str, Any]) -> Outcome:
        connector = await _connector(session, who.organisation, "email")
        if connector is None or not who.user.email:
            return "not_reachable"
        configuration = await _resolved(session, connector)
        if configuration is None:
            return "not_reachable"
        from .egress import egress_scope

        async with egress_scope(session, who.organisation, "api", "personal.notice"):
            await _notifier("email", configuration).send(who.user.email, _message(payload))
        return "sent"


class WebPushChannel:
    """ADR 0194's sender, which is S89-45's and is not built: nothing is sent, the next channel is tried."""

    async def send(self, session: AsyncSession, who: Recipient, payload: dict[str, Any]) -> Outcome:
        return "not_reachable"


_DEFAULT_CHANNELS: Final[dict[str, Channel]] = {
    "slack": SlackChannel(),
    "email": EmailChannel(),
    "web_push": WebPushChannel(),
}


def _channel(name: str) -> Channel:
    return _CHANNELS.get(name) or _DEFAULT_CHANNELS[name]


async def order_of(session: AsyncSession, org_id: str, user_id: str) -> list[str]:
    """The person's own order, or the default; an empty list tells them nothing outside the console."""
    row = (
        await session.execute(
            select(NoticeChannel).where(NoticeChannel.org_id == org_id, NoticeChannel.user_id == user_id)
        )
    ).scalar_one_or_none()
    if row is None:
        return list(DEFAULT_ORDER)
    return [c for c in row.channels if c in CHANNELS]


# ───────────────────────────────── delivery ─────────────────────────────────────


async def _still_waits(session: AsyncSession, notice: PersonalNotice, user: User) -> bool:
    """Whether the thing the notice tells of still waits for the person, by the rule of the route that
    decides it (`own_requests`): the request is undecided and still addressed to them."""
    request_id = (notice.payload.get("refs") or {}).get("request_id")
    if not request_id:
        return True
    row = await session.get(HumanRequest, request_id)
    if row is None or row.decided_at is not None:
        return False
    item = await session.get(WorkItem, row.work_item_id)
    if item is None:
        return False
    who = await assignee_of_the_request(session, item, row)
    return bool(who is not None and who.user and user.email and who.user == user.email.strip().lower())


def _outcome(
    notice: PersonalNotice, channel: str, outcome: str, now: datetime, error: str | None = None
) -> None:
    entry: dict[str, Any] = {"channel": channel, "outcome": outcome, "at": now.isoformat()}
    if error:
        entry["error"] = error
    notice.outcomes = [*(notice.outcomes or []), entry]


def _close(notice: PersonalNotice, status: str, now: datetime) -> None:
    notice.status = status
    notice.closed_at = now


async def _walk(
    session: AsyncSession,
    unit: Sequence[PersonalNotice],
    payload: dict[str, Any],
    who: Recipient,
    order: list[str],
    now: datetime,
) -> Literal["sent", "waiting", "undelivered"]:
    """Try the person's channels from where the unit stands. A unit is one notice, or the rows folded into a
    `several` message; they stand and move together."""
    lead = unit[0]
    while lead.channel_index < len(order):
        name = order[lead.channel_index]
        try:
            outcome = await _channel(name).send(session, who, payload)
        except Exception as error:  # a channel's failure is retried, never lost, and never reaches an act
            reason = type(error).__name__
            for notice in unit:
                _outcome(notice, name, "failed", now, reason)
                notice.attempts += 1
            log.warning("notice.channel_failed", channel=name, error=f"{reason}: {error}"[:200])
            if lead.attempts >= MAX_ATTEMPTS:
                for notice in unit:
                    notice.channel_index += 1
                    notice.attempts = 0
                continue
            for notice in unit:
                notice.next_attempt_at = now + timedelta(seconds=BACKOFF_S * 2 ** (lead.attempts - 1))
            return "waiting"
        for notice in unit:
            _outcome(notice, name, outcome, now)
        if outcome == "sent":
            for notice in unit:
                notice.channel = name
                _close(notice, SENT, now)
            return "sent"
        for notice in unit:
            notice.channel_index += 1
            notice.attempts = 0
    for notice in unit:
        _close(notice, UNDELIVERED, now)
    return "undelivered"


async def deliver_due(session: AsyncSession, *, now: datetime | None = None) -> dict[str, int]:
    """One pass of the API's loop, at the platform scope: what each row became, counted."""
    now = now or utcnow()
    counts = {SENT: 0, MOOT: 0, UNDELIVERED: 0, "waiting": 0}
    due = (
        (
            await session.execute(
                select(PersonalNotice)
                .where(PersonalNotice.status == QUEUED, PersonalNotice.next_attempt_at <= now)
                .order_by(PersonalNotice.next_attempt_at)
                .limit(BATCH)
                .with_for_update(skip_locked=True)
            )
        )
        .scalars()
        .all()
    )
    by_person: dict[str, list[PersonalNotice]] = defaultdict(list)
    for notice in due:
        by_person[notice.user_id].append(notice)
    for user_id, notices in by_person.items():
        user = await session.get(User, user_id)
        organisation = await session.get(Organization, notices[0].org_id)
        if user is None or organisation is None:
            for notice in notices:
                _close(notice, MOOT, now)
                counts[MOOT] += 1
            continue
        live: list[PersonalNotice] = []
        for notice in notices:
            if await _still_waits(session, notice, user):
                live.append(notice)
            else:
                _close(notice, MOOT, now)
                counts[MOOT] += 1
        who = Recipient(organisation, user)
        order = await order_of(session, organisation.id, user_id)
        for unit, payload in _units(live, await org_base_url(organisation.slug)):
            result = await _walk(session, unit, payload, who, order, now)
            counts[result if result != "sent" else SENT] += len(unit)
    await session.flush()
    return counts


def _units(
    live: list[PersonalNotice], base_url: str
) -> Iterable[tuple[list[PersonalNotice], dict[str, Any]]]:
    """One unit per notice, or, above `SEVERAL_ABOVE` rows standing on the same channel for the person, one
    unit of all of them with a `several` message that names the count and links to the console."""
    standing: dict[int, list[PersonalNotice]] = defaultdict(list)
    for notice in live:
        standing[notice.channel_index].append(notice)
    for rows in standing.values():
        if len(rows) > SEVERAL_ABOVE:
            yield rows, several_of(len(rows), f"{base_url}/inbox")
        else:
            for notice in rows:
                yield [notice], notice.payload


async def forget_old(session: AsyncSession, *, now: datetime | None = None, days: int = 30) -> int:
    """Delete the rows closed more than `days` days ago (ADR 0246 §1)."""
    cutoff = (now or utcnow()) - timedelta(days=days)
    old = (
        (await session.execute(select(PersonalNotice).where(PersonalNotice.closed_at < cutoff)))
        .scalars()
        .all()
    )
    for notice in old:
        await session.delete(notice)
    with suppress(SQLAlchemyError):
        await session.flush()
    return len(old)
