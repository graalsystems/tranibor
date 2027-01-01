# SPDX-License-Identifier: Apache-2.0
"""Web Push from the installation: what is pushed, the payload, and the loop that sends it (S89-45, ADR 0194).

What is pushed is what already waits, read and not hooked (§3): for each person who holds a live
subscription the loop calls `pending_for`, the very function `GET /me/pending` answers with, so a device
is told only what its person may decide, by the rule of the route that decides it, under their rights at
that pass. A message is one row of `push_deliveries`, unique on (subscription, kind, reference): a second
replica or a replayed pass sends nothing twice. The payload holds references only (`payload_of`): never
`PendingItem.what`.

The loop reads committed rows and sends outside every database transaction: a push service that is down
or slow never blocks, delays or fails the decision, the step or the run that made something wait (§5).
"""

from __future__ import annotations

import asyncio
import hashlib
from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta
from typing import Any
from urllib.parse import urlsplit

import structlog
from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.postgresql import insert as postgresql_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_adapters.notify.web_push import (
    FakeWebPushSender,
    HttpWebPushSender,
    PushResult,
    WebPushSender,
)
from tranibor_adapters.notify.web_push import (
    PushSubscription as WireSubscription,
)
from tranibor_core import utcnow
from tranibor_core.plugins import app_cards
from tranibor_core.restricted import WITHHELD

from ..config import Settings, get_settings
from ..db.base import uuid7
from ..db.models import (
    AppInstallation,
    HumanRequest,
    Organization,
    PushDelivery,
    PushSubscription,
    User,
    UserSession,
    WorkItem,
)
from ..db.session import session_scope
from ..deps import principal_for_user
from ..schemas.pending import PendingItem
from . import plugin_files
from .apps import outbox as app_outbox
from .apps import signals as app_signals
from .my_pending import pending_for
from .notice_words import PUSH_TITLES_FR, language_of, language_of_user, translated

log = structlog.get_logger("tranibor.web_push")

#: What the payload's `v` says: a new shape is a new number (the schema is `additionalProperties: false`).
VERSION = 1
TITLES = {
    "human_step": "A step waits for your decision",
    "governed_action": "An action waits for your approval",
    "conversation_action": "An assistant proposes a change",
    "launch": "An assistant proposes a launch",
    "event_proposal": "An event proposes to start work",
    "several": "Several things wait for you",
    "runner_waiting": "Runs wait for your runner",
    "app_decisions": "Decisions wait for you in an app",
    "phone_outbox": "Messages wait to be sent from your phone",
    "test": "Test notification",
}
#: More new items than this for one device in one pass become one message of kind `several`.
SEVERAL_ABOVE = 3
#: Attempts at one message, then it is dropped and counted; the delay doubles from `RETRY_BASE`.
MAX_ATTEMPTS = 5
RETRY_BASE = timedelta(seconds=30)
#: A message taken by a replica that dies is taken again after this long.
LEASE = timedelta(minutes=5)
#: How many pending items one person's pass reads.
READ_LIMIT = 500
TEST_EVERY = timedelta(minutes=1)
#: What stands in a message's ledger for the items a `several` message covers.
COVERED = "covered"
MOOT = "moot"
#: What a device of an app is told, and nothing else (S112-27).
APP_DECISIONS = "app_decisions"
#: What a phone that sends is told: a message waits for it (S112-52). No number, no text.
PHONE_OUTBOX = "phone_outbox"
#: Without a daily summary, a device of an app gets one message per new decision, this far apart at least.
APP_DECISION_EVERY = timedelta(minutes=10)
#: Kinds that `/me/pending` lists: a message of such a kind is moot once its item has left the list.
LISTED_KINDS = ("human_step", "governed_action", "conversation_action", "launch", "event_proposal")

_sender: list[WebPushSender] = []


def set_sender(sender: WebPushSender | None) -> None:
    """For tests: the sender the loop and the test route use."""
    _sender.clear()
    if sender is not None:
        _sender.append(sender)


def enabled(settings: Settings | None = None) -> bool:
    return bool((settings or get_settings()).web_push_vapid_private_key)


def sender_for(settings: Settings) -> WebPushSender:
    if _sender:
        return _sender[0]
    if settings.fakes:
        fake = FakeWebPushSender()
        _sender.append(fake)
        return fake
    from .web_fetch import get_resolver

    subject = settings.web_push_subject or settings.public_url
    return HttpWebPushSender(settings.web_push_vapid_private_key, subject, resolver=get_resolver())


def _path_of(url: str) -> str:
    parts = urlsplit(url)
    return (
        (parts.path or "/")
        + (f"?{parts.query}" if parts.query else "")
        + (f"#{parts.fragment}" if parts.fragment else "")
    )


def payload_of(
    kind: str,
    *,
    org: str | None = None,
    line: str,
    ref_kind: str | None = None,
    ref_id: str | None = None,
    url: str = "/",
    at: datetime | None = None,
) -> dict[str, Any]:
    """The one function that builds a payload (ADR 0194 §4): a kind, the title of its kind, one line made of
    references, a reference and a console path. It takes no free text but `line`, which its callers build from
    slugs, keys and counts."""
    return {
        "v": VERSION,
        "kind": kind,
        "title": TITLES[kind],
        "line": line,
        "org": org,
        "ref": {"kind": ref_kind or kind, "id": ref_id or ""},
        "url": url,
        "at": (at or utcnow()).isoformat(),
    }


def _line_of(item: PendingItem, marked: set[str]) -> str:
    where = item.where
    if where.work_item_id and where.work_item_id in marked:
        return WITHHELD
    if item.kind == "human_step":
        return (
            f"{where.project_slug} / {where.work_item_key}"
            if where.work_item_key
            else f"{where.project_slug}"
        )
    if item.kind in ("governed_action", "event_proposal"):
        return f"in {where.project_slug}"
    return f"in {where.org}" if where.org else "in a conversation"


async def payload_for_item(session: AsyncSession, item: PendingItem) -> dict[str, Any]:
    marked: set[str] = set()
    if item.where.work_item_id:
        work_item = await session.get(WorkItem, item.where.work_item_id)
        if work_item is not None and work_item.restricted_knowledge:
            marked.add(work_item.id)
    return payload_of(
        item.kind,
        org=item.where.org,
        line=_line_of(item, marked),
        ref_kind=item.kind,
        ref_id=item.id,
        url=_path_of(item.decision.url),
    )


def payload_several(count: int) -> dict[str, Any]:
    return payload_of(
        "several",
        line=f"{count} items wait for you" if count != 1 else "1 item waits for you",
        url="/me/pending",
    )


def payload_test() -> dict[str, Any]:
    return payload_of("test", line="Notifications work on this device", url="/")


def _insert(session: AsyncSession) -> Any:
    return postgresql_insert if session.get_bind().dialect.name == "postgresql" else sqlite_insert


async def queue(
    session: AsyncSession,
    subscription: PushSubscription,
    kind: str,
    reference: str,
    *,
    status: str = "queued",
    now: datetime | None = None,
) -> bool:
    """One row, once: `ON CONFLICT DO NOTHING` on (subscription, kind, reference); whether it was new."""
    row = {
        "id": uuid7(),
        "subscription_id": subscription.id,
        "user_id": subscription.user_id,
        "kind": kind,
        "reference": reference[:80],
        "status": status,
        "attempts": 0,
        "next_attempt_at": now or utcnow(),
        "created_at": now or utcnow(),
    }
    statement = (
        _insert(session)(PushDelivery)
        .values(**row)
        .on_conflict_do_nothing(index_elements=["subscription_id", "kind", "reference"])
    )
    result = await session.execute(statement)
    return bool(getattr(result, "rowcount", 0))


def _aware(moment: datetime) -> datetime:
    from tranibor_core.domain import aware

    return aware(moment) or moment


@dataclass(slots=True)
class Work:
    """A message taken for sending: what the sender needs, held outside the database transaction."""

    delivery_id: str
    subscription_id: str
    wire: WireSubscription
    kind: str
    reference: str
    payload: dict[str, Any]
    attempts: int


async def sweep(session: AsyncSession, settings: Settings, now: datetime) -> None:
    """Delete what will never be sent to: a session that ended is handled where it ends (`forget_session`);
    here a subscription not confirmed for `web_push_confirm_days` (ADR 0194 §6), or one whose
    session is revoked."""
    stale = now - timedelta(days=settings.web_push_confirm_days)
    await session.execute(delete(PushSubscription).where(PushSubscription.confirmed_at < stale))
    ended = select(UserSession.id).where(UserSession.revoked_at.is_not(None))
    await session.execute(delete(PushSubscription).where(PushSubscription.session_id.in_(ended)))


async def enqueue_pending(session: AsyncSession, now: datetime) -> None:
    """For each person with a live subscription, what waits for them and was not yet told to each device."""
    subscriptions = (await session.execute(select(PushSubscription))).scalars().all()
    by_user: dict[str, list[PushSubscription]] = {}
    for subscription in subscriptions:
        if subscription.installation_id is None:
            by_user.setdefault(subscription.user_id, []).append(subscription)
        else:
            await _enqueue_app(session, subscription, now)
    for user_id, devices in by_user.items():
        user = await session.get(User, user_id)
        if user is None:
            continue
        principal = await principal_for_user(session, user, narrow=False)
        items = await pending_for(session, principal, limit=READ_LIMIT)
        for device in devices:
            wanted = [
                item
                for item in items
                if _aware(item.since) >= _aware(device.created_at)
                and (not device.kinds or item.kind in device.kinds)
            ]
            told = set(
                (
                    await session.execute(
                        select(PushDelivery.reference).where(
                            PushDelivery.subscription_id == device.id, PushDelivery.kind.in_(LISTED_KINDS)
                        )
                    )
                ).scalars()
            )
            fresh = [item for item in wanted if item.id not in told]
            if len(fresh) > SEVERAL_ABOVE:
                digest = hashlib.sha256("\0".join(sorted(i.id for i in fresh)).encode()).hexdigest()[:32]
                for item in fresh:
                    await queue(session, device, item.kind, item.id, status=COVERED, now=now)
                await queue(session, device, "several", digest, now=now)
                continue
            for item in fresh:
                await queue(session, device, item.kind, item.id, now=now)


async def _enqueue_app(session: AsyncSession, device: PushSubscription, now: datetime) -> None:
    """One device of an app. A failure is journaled and stops no other device."""
    try:
        # A savepoint: on PostgreSQL a failed statement would abort the whole pass's transaction.
        async with session.begin_nested():
            await _tell_phone(session, device, now)
            await _tell_app(session, device, now)
    except Exception as error:
        log.warning("web_push.app_failed", subscription_id=device.id, error=type(error).__name__)


async def _tell_phone(session: AsyncSession, device: PushSubscription, now: datetime) -> None:
    """One message to a phone that sends, for each newest message that waits for it."""
    if device.kinds and PHONE_OUTBOX not in device.kinds:
        return
    if device.installation_id is None or device.user_id is None or device.session_id is None:
        return
    newest = await app_outbox.to_send(session, device.installation_id, device.user_id, device.session_id)
    if newest is not None:
        await queue(session, device, PHONE_OUTBOX, newest, now=now)


async def _phone_payload(session: AsyncSession, subscription: PushSubscription) -> dict[str, Any] | None:
    """That something waits to be sent, and the app's address. `None` once nothing does."""
    installation = await session.get(AppInstallation, subscription.installation_id)
    if installation is None or subscription.user_id is None or subscription.session_id is None:
        return None
    organisation = await session.get(Organization, installation.org_id)
    waits = await app_outbox.to_send(session, installation.id, subscription.user_id, subscription.session_id)
    if organisation is None or waits is None:
        return None
    payload = payload_of(
        PHONE_OUTBOX,
        org=organisation.slug,
        line="Open the app to send",
        ref_id=installation.id,
        url=f"/a/{organisation.slug}/{installation.slug}/s",
    )
    return translated(payload, installation.language, titles=PUSH_TITLES_FR)


async def _tell_app(session: AsyncSession, device: PushSubscription, now: datetime) -> None:
    """With `summary_at` in the app's manifest: one message a day, at that time of the customer's zone, when
    something waits then. Without it: one message per new decision, ten minutes apart at least. A device is
    told once per reference: the local date of a summary, the request's id of a decision."""
    if device.kinds and APP_DECISIONS not in device.kinds:
        return
    installation = await session.get(AppInstallation, device.installation_id)
    user = await session.get(User, device.user_id)
    if installation is None or user is None:
        return
    files = await plugin_files.app_at(
        session, installation.org_id, installation.plugin_digest, installation.app_name
    )
    if files is None:
        return
    notifications = files.document.get("notifications") or {}
    if not notifications.get("decisions", True):
        return
    of_device = (PushDelivery.subscription_id == device.id, PushDelivery.kind == APP_DECISIONS)
    if at := notifications.get("summary_at"):
        zone = app_cards.zone_of(installation.time_zone)
        today = app_cards.today_in(installation.time_zone, now)
        due = datetime.combine(today, time.fromisoformat(at), zone).astimezone(UTC)
        if now < due or due < _aware(device.created_at):
            return
        said = select(PushDelivery.id).where(*of_device, PushDelivery.reference == today.isoformat())
        if (await session.execute(said)).first() is not None:
            return
        waits = await app_signals.waiting(session, installation, user)
        # Nothing waits at that time: the day is noted all the same, so nothing is said later in it.
        status = "queued" if waits.count else MOOT
        await queue(session, device, APP_DECISIONS, today.isoformat(), status=status, now=now)
        return
    last = (
        await session.execute(
            select(func.max(PushDelivery.created_at)).where(*of_device, PushDelivery.status != MOOT)
        )
    ).scalar_one()
    if last is not None and now - _aware(last) < APP_DECISION_EVERY:
        return
    waits = await app_signals.waiting(session, installation, user)
    if waits.newest is None or waits.newest_at is None or waits.newest_at < _aware(device.created_at):
        return
    # New means asked after all that was said: deciding the newest makes an older one the newest, not new.
    told = select(PushDelivery.reference).where(*of_device)
    said_until = (
        await session.execute(select(func.max(HumanRequest.requested_at)).where(HumanRequest.id.in_(told)))
    ).scalar_one()
    if said_until is not None and waits.newest_at <= _aware(said_until):
        return
    await queue(session, device, APP_DECISIONS, waits.newest, now=now)


async def _app_payload(session: AsyncSession, subscription: PushSubscription) -> dict[str, Any] | None:
    """What a device of an app is told: a count, in the installation's language, and the app's own address.
    No name, no value, no title of what waits. `None` when nothing waits any more."""
    installation = await session.get(AppInstallation, subscription.installation_id)
    user = await session.get(User, subscription.user_id)
    if installation is None or user is None:
        return None
    count = (await app_signals.waiting(session, installation, user)).count
    organisation = await session.get(Organization, installation.org_id)
    if not count or organisation is None:
        return None
    payload = payload_of(
        APP_DECISIONS,
        org=organisation.slug,
        line=f"{count} to decide",
        ref_id=installation.id,
        url=f"/a/{organisation.slug}/{installation.slug}/s",
    )
    words = {"key": "push_decide", "params": {"count": count}}
    said = translated({**payload, "words": words}, installation.language, titles=PUSH_TITLES_FR)
    return {key: value for key, value in said.items() if key != "words"}


async def take(session: AsyncSession, now: datetime) -> list[Work]:
    """The messages due, each taken by a compare-and-swap on its due time, so that two replicas
    never take one. A message that cannot be built is marked `failed` and stops no other."""
    due = (
        (
            await session.execute(
                select(PushDelivery)
                .where(PushDelivery.status.in_(("queued", "sending")), PushDelivery.next_attempt_at <= now)
                .order_by(PushDelivery.created_at)
                .limit(200)
            )
        )
        .scalars()
        .all()
    )
    taken: list[Work] = []
    for row in due:
        subscription = await session.get(PushSubscription, row.subscription_id)
        if subscription is None:
            continue
        claimed = await session.execute(
            update(PushDelivery)
            .where(PushDelivery.id == row.id, PushDelivery.next_attempt_at == row.next_attempt_at)
            .values(status="sending", next_attempt_at=now + LEASE)
        )
        if not getattr(claimed, "rowcount", 0):
            continue
        try:
            # A savepoint: on PostgreSQL a failed statement would abort the whole pass's transaction.
            async with session.begin_nested():
                payload = await _payload_of_row(session, subscription, row)
                if payload is not None:
                    payload = await _in_their_language(session, subscription, payload)
        except Exception as error:
            await _failed(session, subscription, row, type(error).__name__, now)
            continue
        if payload is None:
            await session.execute(update(PushDelivery).where(PushDelivery.id == row.id).values(status=MOOT))
            continue
        taken.append(
            Work(
                row.id,
                subscription.id,
                WireSubscription(subscription.endpoint, subscription.p256dh, subscription.auth),
                row.kind,
                row.reference,
                payload,
                row.attempts,
            )
        )
    return taken


async def _failed(
    session: AsyncSession, subscription: PushSubscription, row: PushDelivery, error: str, now: datetime
) -> None:
    """A message that cannot be built is not tried again; My account shows it as the device's last failure."""
    await session.execute(update(PushDelivery).where(PushDelivery.id == row.id).values(status="failed"))
    subscription.last_failure_at, subscription.last_failure = now, f"payload {error}"[:120]
    log.warning("web_push.payload_failed", delivery_id=row.id, kind=row.kind, error=error)


async def _payload_of_row(
    session: AsyncSession, subscription: PushSubscription, row: PushDelivery
) -> dict[str, Any] | None:
    """The payload to send now, or `None` when the item has left what the person may decide (`moot`)."""
    if subscription.installation_id is not None:
        if row.kind == PHONE_OUTBOX:
            return await _phone_payload(session, subscription)
        return await _app_payload(session, subscription) if row.kind == APP_DECISIONS else None
    if row.kind == "test":
        return payload_test()
    if row.kind == "several":
        count = await _covered(session, subscription)
        return payload_several(count) if count else None
    if row.kind in LISTED_KINDS:
        user = await session.get(User, subscription.user_id)
        if user is None:
            return None
        principal = await principal_for_user(session, user, narrow=False)
        for item in await pending_for(session, principal, limit=READ_LIMIT):
            if item.kind == row.kind and item.id == row.reference:
                return await payload_for_item(session, item)
        return None
    return payload_of(row.kind, line="Open the console", url="/")


async def _in_their_language(
    session: AsyncSession, subscription: PushSubscription, payload: dict[str, Any]
) -> dict[str, Any]:
    """The message in its organisation's language (ADR 0376); of no one organisation, the person's. An
    app's is already in its installation's."""
    if subscription.installation_id is not None:
        return payload
    if payload["org"]:
        found = await session.execute(select(Organization).where(Organization.slug == payload["org"]))
        language = language_of(found.scalar_one_or_none())
    else:
        language = await language_of_user(session, subscription.user_id)
    line, words = str(payload["line"]), None
    if line.startswith("in ") and line != "in a conversation":
        words = {"key": "push_in", "params": {"where": line[3:]}}
    elif payload["kind"] == "several":
        count = line.split(" ", 1)[0]
        words = {"key": "push_one" if count == "1" else "push_several", "params": {"count": count}}
    said = translated({**payload, "words": words}, language, titles=PUSH_TITLES_FR)
    # The message's shape is closed (`additionalProperties: false`): `words` never leaves.
    return {key: value for key, value in said.items() if key != "words"}


async def _covered(session: AsyncSession, subscription: PushSubscription) -> int:
    """How many of the items a `several` message stands for still wait: the covered references that
    `/me/pending` lists now, so a burst decided earlier is not counted again."""
    covered = set(
        (
            await session.execute(
                select(PushDelivery.reference).where(
                    PushDelivery.subscription_id == subscription.id, PushDelivery.status == COVERED
                )
            )
        ).scalars()
    )
    user = await session.get(User, subscription.user_id)
    if user is None or not covered:
        return 0
    principal = await principal_for_user(session, user, narrow=False)
    waiting = await pending_for(session, principal, limit=READ_LIMIT)
    return len({item.id for item in waiting} & covered)


async def record(session: AsyncSession, work: Work, result: PushResult, now: datetime) -> None:
    """What the push service answered: delivered, gone (the subscription is deleted, S81-03), retried with a
    growing delay then dropped, or refused (recorded as the subscription's last failure, shown on
    My account)."""
    subscription = await session.get(PushSubscription, work.subscription_id)
    if result.outcome == "gone":
        if subscription is not None:
            await session.delete(subscription)
        log.info("web_push.gone", host=result.host, kind=work.kind)
        return
    attempts = work.attempts + 1
    values: dict[str, Any] = {"attempts": attempts}
    if result.outcome == "delivered":
        values.update(status="sent")
        if subscription is not None:
            subscription.last_success_at = now
    elif result.outcome == "retry" and attempts < MAX_ATTEMPTS:
        values.update(status="queued", next_attempt_at=now + RETRY_BASE * (2 ** (attempts - 1)))
        if subscription is not None:
            subscription.last_failure_at, subscription.last_failure = (
                now,
                f"retry {result.status or 'network'}",
            )
    else:
        values.update(status="dropped")
        if subscription is not None:
            subscription.last_failure_at = now
            subscription.last_failure = f"{result.outcome} {result.status or ''}".strip()
    await session.execute(update(PushDelivery).where(PushDelivery.id == work.delivery_id).values(**values))
    log.info("web_push.sent", host=result.host, kind=work.kind, outcome=result.outcome, status=result.status)


async def run_pass(settings: Settings | None = None, sender: WebPushSender | None = None) -> int:
    """One pass: sweep, enqueue what waits, take what is due, send outside the transaction, record.
    Returns how
    many messages were handed to the sender."""
    settings = settings or get_settings()
    sender = sender or sender_for(settings)
    now = utcnow()
    async with session_scope(orgs="*") as session:
        await sweep(session, settings, now)
        await enqueue_pending(session, now)
    async with session_scope(orgs="*") as session:
        work = await take(session, now)
    for item in work:
        try:
            result = await sender.send(
                item.wire,
                _encode(item.payload),
                kind=item.kind,
                reference=item.reference,
                urgent=item.kind in (*LISTED_KINDS, APP_DECISIONS, PHONE_OUTBOX),
            )
        except Exception as error:
            log.warning("web_push.send_failed", kind=item.kind, error=type(error).__name__)
            result = PushResult("retry", None, "")
        async with session_scope(orgs="*") as session:
            await record(session, item, result, utcnow())
    return len(work)


def _encode(payload: dict[str, Any]) -> bytes:
    import json

    return json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode()


async def web_push_loop(settings: Settings | None = None) -> None:
    """The API's task: a pass every `web_push_interval_s`. A failed pass does not stop the API."""
    settings = settings or get_settings()
    while True:
        try:
            await run_pass(settings)
        except asyncio.CancelledError:
            raise
        except Exception as error:
            log.warning("web_push.pass_failed", error=type(error).__name__)
        await asyncio.sleep(settings.web_push_interval_s)
