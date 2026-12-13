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

Channels, to destinations nobody types: `teams` (a 1:1 message from the organisation's bot to the Entra
object id of the person's verified linked account of the bot's directory), `slack` (a direct message to the
Slack user id of the person's verified linked account of the connector's team), `email` (the person's own
address, through the organisation's named `notify` e-mail connector), `web_push` (ADR 0194's sender, not
plugged in here: always `not_reachable`). The organisation names which of its connectors carry notices in
`organizations.settings["notice_connectors"]` (`{"teams": <name>, "slack": <name>, "email": <name>}`), written
by `PUT /orgs/{org}/notice-connectors`; `offered` is what its members may put in their order.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Awaitable, Callable, Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Final, Literal, Protocol

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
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
    PushSubscription,
    User,
    WorkItem,
)
from ..db.models.notices import MOOT, QUEUED, SENT, UNDELIVERED
from ..db.session import in_platform_scope, release_connection, session_scope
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

CHANNELS: Final = ("web_push", "teams", "slack", "email")
#: The channels an organisation's connector carries: its kind and type, and the secret it cannot send without.
CONNECTOR_OF: Final[dict[str, tuple[str, str, str | None]]] = {
    "teams": ("chat", "teams", "client_secret"),
    "slack": ("chat", "slack", "bot_token"),
    "email": ("notify", "email", None),
}
SETTING: Final = "notice_connectors"
#: The channel whose copy no third party keeps readable first (ADR 0246 §4).
DEFAULT_ORDER: Final = CHANNELS
MAX_ATTEMPTS: Final = 5
BACKOFF_S: Final = 60
BATCH: Final = 200
#: A claimed row is leased this long: its owner commits each result as it goes, and a crash leaves the rest
#: to come due again after the lease.
LEASE_S: Final = 300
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


def payload_of_test(url: str) -> dict[str, Any]:
    """What an administrator sends themself to try a channel: no reference, nothing waits behind it."""
    return {
        "kind": "test",
        "title": "Test notice",
        "line": "Personal notices reach you on this channel.",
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
    """Queue one notice; `True` when a row was written or a `moot` one reopened. A second call with the same
    person, kind and reference writes nothing (the unique constraint is the guard). It never raises: a failure
    is logged and the caller's act goes on."""
    if kind not in KINDS:
        log.warning("notice.queue_failed", kind=kind, error="unknown kind")
        return False
    try:
        async with session.begin_nested(), in_platform_scope(session):
            stand = (
                await session.execute(
                    select(PersonalNotice).where(
                        PersonalNotice.user_id == user_id,
                        PersonalNotice.kind == kind,
                        PersonalNotice.reference == reference,
                    )
                )
            ).scalar_one_or_none()
            if stand is not None:
                if stand.status != MOOT:
                    return False  # told, waiting to be told, or given up on: once is enough
                # It closed `moot` because the thing stopped waiting for the person (a request moved to
                # someone else); it waits for them again (moved back), so they are told after all.
                stand.status = QUEUED
                stand.closed_at = None
                stand.channel_index = 0
                stand.attempts = 0
                stand.payload = payload
                stand.next_attempt_at = now or utcnow()
                await session.flush()
                return True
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

    kind, type_name, _ = CONNECTOR_OF[channel]
    notifier: Notifier = build(kind, type_name, configuration)
    return notifier


def _message(payload: dict[str, Any]) -> Message:
    """A link and words, never an action: a notice is no decision (ADR 0246 §6)."""
    return Message(title=str(payload["title"]), body=str(payload["line"]), url=str(payload["url"]))


def named_connector(organisation: Organization, channel: str) -> str | None:
    """The name of the connector the organisation chose for a channel, whether or not it still exists."""
    named = ((organisation.settings or {}).get(SETTING) or {}).get(channel)
    return named if isinstance(named, str) and named else None


async def connector_of(
    session: AsyncSession, organisation: Organization, channel: str, name: str
) -> OrgConnector | None:
    """The organisation's connector `name`, when it is of the type the channel goes through."""
    kind, type_name, _ = CONNECTOR_OF[channel]
    return (
        await session.execute(
            select(OrgConnector).where(
                OrgConnector.org_id == organisation.id,
                OrgConnector.name == name,
                OrgConnector.kind == kind,
                OrgConnector.type == type_name,
            )
        )
    ).scalar_one_or_none()


def can_send(connector: OrgConnector, channel: str) -> bool:
    """Whether the connector holds the secret the channel sends with (a Slack connector may only listen)."""
    needed = CONNECTOR_OF[channel][2]
    return needed is None or needed in (connector.secret_refs or {})


async def _connector(session: AsyncSession, organisation: Organization, channel: str) -> OrgConnector | None:
    named = named_connector(organisation, channel)
    return await connector_of(session, organisation, channel, named) if named else None


async def offered(session: AsyncSession, organisation: Organization) -> list[str]:
    """The channels the organisation's members may be told on, in the default order: `web_push` where the
    installation sends it, each other one where the organisation named a connector that exists and can
    send."""
    from .web_push import enabled as web_push_enabled

    found = ["web_push"] if web_push_enabled() else []
    for channel in CONNECTOR_OF:
        connector = await _connector(session, organisation, channel)
        if connector is not None and can_send(connector, channel):
            found.append(channel)
    return found


def _instance(connector: OrgConnector, channel: str) -> str | None:
    """The instance a person's linked account must belong to: the connector's own team or directory."""
    if channel == "teams":
        from tranibor_adapters.notify.teams_bot import instance_of_config

        return (
            instance_of_config(connector.config or {}) if (connector.config or {}).get("tenant_id") else None
        )
    team = str((connector.config or {}).get("team_id") or "")
    return f"https://slack.com/{team}" if team else None


#: The provider of the linked account (ADR 0273 §2) that proves who the person is in the chat tool.
ACCOUNT_PROVIDER: Final = {"teams": "entra", "slack": "slack"}


async def _proven_account(
    session: AsyncSession, who: Recipient, connector: OrgConnector, channel: str
) -> LinkedAccount | None:
    """The person's VERIFIED linked account in the connector's own instance; a declared one, or another
    team's or directory's, is none."""
    instance = _instance(connector, channel)
    if instance is None:
        return None
    return (
        await session.execute(
            select(LinkedAccount).where(
                LinkedAccount.org_id == who.organisation.id,
                LinkedAccount.user_id == who.user.id,
                LinkedAccount.provider == ACCOUNT_PROVIDER[channel],
                LinkedAccount.base_url == instance,
                LinkedAccount.verified.is_(True),
            )
        )
    ).scalar_one_or_none()


Reach = Literal["ready", "link_account", "no_device"]


async def reach_of(session: AsyncSession, who: Recipient, channel: str) -> Reach:
    """What an offered channel still needs from the person: nothing, their linked account, or a device."""
    if channel == "web_push":
        device = await session.execute(
            select(PushSubscription.id).where(PushSubscription.user_id == who.user.id).limit(1)
        )
        return "ready" if device.first() is not None else "no_device"
    if channel == "email":
        return "ready"
    connector = await _connector(session, who.organisation, channel)
    account = await _proven_account(session, who, connector, channel) if connector is not None else None
    return "ready" if account is not None else "link_account"


async def _resolved(session: AsyncSession, connector: OrgConnector) -> dict[str, Any] | None:
    from ..secret_store import resolved_configuration

    try:
        return await resolved_configuration(
            session, connector.org_id, connector.kind, connector.type, connector.config, connector.secret_refs
        )
    except Exception as error:  # a connector that cannot be read has nothing to send through
        log.info("notice.connector_unreadable", connector=connector.name, error=type(error).__name__)
        return None


class ChatChannel:
    """A message to the person alone from the organisation's own application in a chat tool, to the id their
    VERIFIED linked account holds in the connector's team or directory. No such account, or a connector
    without its secret, is `not_reachable`. Never through a project's `notify` connector, which posts to a
    channel several people read."""

    def __init__(self, name: Literal["teams", "slack"]) -> None:
        self._name = name

    async def send(self, session: AsyncSession, who: Recipient, payload: dict[str, Any]) -> Outcome:
        from tranibor_adapters.notify.teams_bot import TeamsBotNotInstalledError

        connector = await _connector(session, who.organisation, self._name)
        if connector is None:
            return "not_reachable"
        account = await _proven_account(session, who, connector, self._name)
        if account is None:
            return "not_reachable"
        configuration = await _resolved(session, connector)
        if not configuration or not configuration.get(str(CONNECTOR_OF[self._name][2])):
            return "not_reachable"
        from .egress import egress_scope

        async with egress_scope(session, who.organisation, "api", "personal.notice"):
            try:
                await _notifier(self._name, configuration).send(account.external_id, _message(payload))
            except TeamsBotNotInstalledError:
                # Teams will refuse this person until an administrator installs the bot for them: the next
                # channel at once, not five attempts.
                return "not_reachable"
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
    "teams": ChatChannel("teams"),
    "slack": ChatChannel("slack"),
    "email": EmailChannel(),
    "web_push": WebPushChannel(),
}


def channel_named(name: str) -> Channel:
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
    decides it (`own_requests`): the request is undecided and still addressed to them. When it does and the
    work item has been marked since the notice was queued (ADR 0114 §6), the line is withheld now: the mark is
    read at delivery, not only at queue time."""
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
    waits = bool(who is not None and who.user and user.email and who.user == user.email.strip().lower())
    if waits and is_marked(item) and notice.payload.get("line") != WITHHELD:
        notice.payload = {**notice.payload, "line": WITHHELD}
    return waits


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
            outcome = await channel_named(name).send(session, who, payload)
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


def _poisoned(unit: Sequence[PersonalNotice], error: Exception, now: datetime) -> None:
    """A row the pass could not even judge: counted as a failed attempt with the growing delay, closed
    `undelivered` after `MAX_ATTEMPTS`, so one bad row never blocks or replays the others."""
    reason = type(error).__name__
    log.warning("notice.row_failed", error=f"{reason}: {error}"[:200])
    for notice in unit:
        _outcome(notice, "pass", "failed", now, reason)
        notice.attempts += 1
        if notice.attempts >= MAX_ATTEMPTS:
            _close(notice, UNDELIVERED, now)
        else:
            notice.next_attempt_at = now + timedelta(seconds=BACKOFF_S * 2 ** (notice.attempts - 1))


async def _isolated(
    session: AsyncSession, unit: Sequence[PersonalNotice], now: datetime, work: Callable[[], Awaitable[str]]
) -> str:
    """Run one unit's work in a savepoint, and commit what it decided at once: a `sent` mark is durable the
    moment the message has left, whatever happens to the rows after it. A failure rolls back its unit only."""
    try:
        async with session.begin_nested():
            result = await work()
    except Exception as error:
        for notice in unit:
            await session.refresh(notice)
        _poisoned(unit, error, now)
        result = "waiting" if all(n.status == QUEUED for n in unit) else UNDELIVERED
    await release_connection(session)
    return result


async def _renew(session: AsyncSession, notices: Sequence[PersonalNotice], now: datetime) -> None:
    """Lease the rows again from the clock now, and commit it: a pass slower than `LEASE_S` (many rows, slow
    channels) must not let a second replica find the rows it has not reached, or the one in flight, due. A
    row already decided is left alone."""
    until = max(now, utcnow()) + timedelta(seconds=LEASE_S)
    for notice in notices:
        if notice.status == QUEUED:
            notice.next_attempt_at = until
    await release_connection(session)


async def deliver_due(session: AsyncSession, *, now: datetime | None = None) -> dict[str, int]:
    """One pass of the API's loop, at the platform scope: what each row became, counted.

    The rows due are claimed (`FOR UPDATE SKIP LOCKED`), leased and committed, so a second replica finds them
    taken. Each notice, then each unit sent, is judged and walked in its own savepoint and committed as it is
    decided: one failing row is retried alone, and what has left is never sent again by a pass that ends.

    Delivery is at least once: a crash between a message leaving and its commit, or a failure after it left
    but inside the unit's savepoint, sends it again when the lease runs out. The lease is renewed per person
    and per unit, so a slow pass does not hand its unreached rows to another replica."""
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
    for notice in due:
        notice.next_attempt_at = now + timedelta(seconds=LEASE_S)
    await release_connection(session)
    by_person: dict[str, list[PersonalNotice]] = defaultdict(list)
    for notice in due:
        by_person[notice.user_id].append(notice)
    for user_id, notices in by_person.items():
        await _serve_person(session, user_id, notices, now, counts)
    return counts


async def _serve_person(
    session: AsyncSession, user_id: str, notices: list[PersonalNotice], now: datetime, counts: dict[str, int]
) -> None:
    await _renew(session, notices, now)
    holder: dict[str, Any] = {}

    async def load() -> str:
        holder["user"] = await session.get(User, user_id)
        holder["organisation"] = await session.get(Organization, notices[0].org_id)
        if holder["user"] is None or holder["organisation"] is None:
            for notice in notices:
                _close(notice, MOOT, now)
            return MOOT
        holder["order"] = await order_of(session, notices[0].org_id, user_id)
        holder["base"] = await org_base_url(holder["organisation"].slug)
        return "ready"

    if await _isolated(session, notices, now, load) == MOOT:
        counts[MOOT] += len(notices)
        return
    if "order" not in holder:  # the person's own context failed: every row of theirs is counted a failure
        for notice in notices:
            counts[UNDELIVERED if notice.status == UNDELIVERED else "waiting"] += 1
        return
    user, organisation = holder["user"], holder["organisation"]
    live: list[PersonalNotice] = []
    for notice in notices:
        verdict: dict[str, bool] = {}

        async def judge(notice: PersonalNotice = notice, verdict: dict[str, bool] = verdict) -> str:
            verdict["waits"] = await _still_waits(session, notice, user)
            if not verdict["waits"]:
                _close(notice, MOOT, now)
            return "judged"

        await _isolated(session, [notice], now, judge)
        if notice.status == MOOT:
            counts[MOOT] += 1
        elif verdict.get("waits"):
            live.append(notice)
        else:  # the judgement failed: `_isolated` has already scheduled its retry
            counts[UNDELIVERED if notice.status == UNDELIVERED else "waiting"] += 1
    who = Recipient(organisation, user)
    for unit, payload in _units(live, holder["base"]):
        await _renew(session, unit, now)

        async def walk(unit: list[PersonalNotice] = unit, payload: dict[str, Any] = payload) -> str:
            return await _walk(session, unit, payload, who, holder["order"], now)

        result = await _isolated(session, unit, now, walk)
        counts[result if result != "sent" else SENT] += len(unit)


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
    await session.flush()
    return len(old)


async def run_pass(*, now: datetime | None = None) -> None:
    """What the API's loop runs each minute: the delivery, then the forgetting, each in a scope of its own, so
    a failure of one never undoes the other and never reaches the loop."""
    for step in (deliver_due, forget_old):
        try:
            async with session_scope(orgs="*") as session:
                await step(session, now=now)
        except Exception as error:
            log.warning(
                "notice.pass_failed", step=step.__name__, error=f"{type(error).__name__}: {error}"[:200]
            )
