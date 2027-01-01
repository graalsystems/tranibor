# SPDX-License-Identifier: Apache-2.0
"""What a phone says arrived on it, turned into work items (S112-51, ADR 0394).

Each event is taken in a transaction of its own: `received.receive` holds its key's lock until the commit,
and two phones that report the same numbers in opposite orders would otherwise wait for each other for ever.

Everything an event says was written by a stranger. The work item is opened by `trigger:phone`, a kind
whose text a model reads as data (S112-06): its fields and messages are fenced, its title kept on one line.

The group of a work item's key stands for the telephone number: 12 base-32 characters of
HMAC-SHA256(installation's id, number) under a key derived from the deployment's secret for this one purpose.
It protects against whoever reads a key (an address, an export, a log line) or the database alone: numbers are
few enough to be all tried against a digest, or against a keyed one by who holds the installation's id only,
which is no secret. It does not protect against who holds the deployment's secret, and it says, to anyone,
that two work items of one installation are of the same number. It hides no number the manifest maps to a
field: the work item then holds it, for who may read it. A changed secret changes the group, so the next
event of a number opens a new work item instead of joining the open one.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Final

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from sqlalchemy import case, or_, update
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_core import utcnow
from tranibor_core.plugins import app_cards

from ...app_sessions import AppContext
from ...config import Settings
from ...db.models import AppDevice, AppInstallation
from ...db.session import release_connection
from ...errors import ApiError
from ...logging import get_logger
from ...schemas.app_devices import AppPhoneEvent, AppPhoneEventReceipt
from .. import received, work_item_messages
from ..mail_requests import line, prose
from . import devices

log = get_logger(__name__)

PURPOSE: Final = b"tranibor/app-phone-group/v1"
SOURCE: Final = "phone"
PER_DEVICE_HOUR: Final = 300
PER_INSTALLATION_DAY: Final = 1000
#: An older event is refused.
OLDEST: Final = timedelta(days=7)
#: How far ahead a phone's clock may run.
SKEW: Final = timedelta(minutes=5)
MAX_NAME: Final = 120
MAX_TEXT: Final = work_item_messages.MAX_TEXT
_E164: Final = re.compile(r"\+[1-9][0-9]{5,14}")
#: The event's kind: the manifest's and the device's name for it, the title's words, the message's `via`.
_KINDS: Final[Mapping[str, tuple[str, str, work_item_messages.Via]]] = {
    "message": ("messages", "Message", "message"),
    "missed_call": ("missed_calls", "Missed call", "call"),
}


def group_of(installation_id: str, number: str, settings: Settings) -> str:
    """What stands for `number` in the key of this installation's work item; see the module."""
    key = HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=PURPOSE).derive(
        settings.session_secret.encode()
    )
    digest = hmac.new(key, f"{installation_id}\0{number}".encode(), hashlib.sha256).digest()
    return base64.b32encode(digest).decode()[:12]


def _name(said: str | None, number: str) -> str:
    """The contact's name; none when it is the number again, which phones give for who is no contact. A
    title is read in events and lists, where no number goes."""
    name = line(said, MAX_NAME)
    digits = "".join(c for c in name if c.isdigit())
    if not any(c.isalpha() for c in name) or number[-6:] in digits:
        return ""
    return name


@dataclass(frozen=True, slots=True)
class _Run:
    """What every event of one batch is judged by."""

    ctx: AppContext
    settings: Settings
    declared: Mapping[str, Any]
    words: app_cards.Words
    switched_on: frozenset[str]
    device_id: str


def _refusal(run: _Run, event: AppPhoneEvent, now: datetime) -> str | None:
    switch = _KINDS[event.kind][0]
    if not run.declared.get(switch):
        return "not_declared"
    if switch not in run.switched_on:
        return "switched_off"
    if event.at < now - OLDEST:
        return "too_old"
    if event.at > now + SKEW:
        return "in_the_future"
    if _E164.fullmatch(event.number) is None:
        return "bad_number"
    return None


async def _count(session: AsyncSession, run: _Run, now: datetime) -> None:
    """Counts one event on the device and on the installation, each in one statement so that every replica
    counts alike; 429 over either limit, with nothing counted. The counts are of this transaction."""
    hour = now.astimezone(UTC).replace(minute=0, second=0, microsecond=0)
    # A replica whose clock is behind counts in the newer hour, and never starts it again.
    same_hour = AppDevice.events_hour >= hour
    device = await session.execute(
        update(AppDevice)
        .where(
            AppDevice.id == run.device_id,
            or_(
                AppDevice.events_hour.is_(None),
                AppDevice.events_hour < hour,
                AppDevice.events_this_hour < PER_DEVICE_HOUR,
            ),
        )
        .values(
            events_this_hour=case((same_hour, AppDevice.events_this_hour + 1), else_=1),
            events_hour=case((same_hour, AppDevice.events_hour), else_=hour),
            last_seen_at=now,
        )
        .returning(AppDevice.id)
        .execution_options(synchronize_session=False)
    )
    if device.first() is None:
        await _over(session, hour + timedelta(hours=1), now, "this phone sent too much in an hour")
    day = hour.date()
    same_day = AppInstallation.events_day >= day
    installation = await session.execute(
        update(AppInstallation)
        .where(
            AppInstallation.id == run.ctx.installation.id,
            or_(
                AppInstallation.events_day.is_(None),
                AppInstallation.events_day < day,
                AppInstallation.events_today < PER_INSTALLATION_DAY,
            ),
        )
        .values(
            events_today=case((same_day, AppInstallation.events_today + 1), else_=1),
            events_day=case((same_day, AppInstallation.events_day), else_=day),
            # A count is no change of the installation.
            updated_at=AppInstallation.updated_at,
        )
        .returning(AppInstallation.id)
        .execution_options(synchronize_session=False)
    )
    if installation.first() is None:
        tomorrow = hour.replace(hour=0) + timedelta(days=1)
        await _over(session, tomorrow, now, "the phones of this app sent too much today")


async def _over(session: AsyncSession, until: datetime, now: datetime, detail: str) -> None:
    await session.rollback()
    wait = max(1, int((until - now).total_seconds()))
    raise ApiError(429, "Too Many Requests", detail, retry_after=wait)


async def _take(session: AsyncSession, run: _Run, event: AppPhoneEvent) -> AppPhoneEventReceipt:
    """One event, in one transaction, committed on return."""
    now = utcnow()
    reason = _refusal(run, event, now)
    if reason is not None:
        return AppPhoneEventReceipt(id=event.id, outcome="refused", reason=reason)
    ctx = run.ctx
    switch, word, via = _KINDS[event.kind]
    mapping = run.declared[switch]
    name = _name(event.name, event.number)
    said_text = prose(event.text, MAX_TEXT) if event.kind == "message" else ""
    at = event.at.astimezone(UTC)
    said = {
        "number": event.number,
        "name": name,
        "text": said_text,
        "at": at.isoformat(),
        "kind": event.kind,
    }
    await _count(session, run, now)
    title = run.words(word)
    # A device is one per session: after a new sign-in the phone sends again what it had not confirmed.
    delivery = f"{ctx.installation.id}:{ctx.principal.user_id}:{event.id}"
    try:
        receipt = await received.receive(
            session,
            ctx.project,
            source=SOURCE,
            workflow=mapping["workflow"],
            group=group_of(ctx.installation.id, event.number, run.settings),
            # The id is the phone's: whatever it put there is not written anywhere.
            delivery=hashlib.sha256(delivery.encode("utf-8", "surrogatepass")).hexdigest(),
            fields={target: said[source] for target, source in mapping["fields"].items() if said[source]},
            title=f"{title} · {name}" if name else title,
            body="",
            message=work_item_messages.Received(via=via, sender=name or event.number, text=said_text, at=at),
            when_open=mapping.get("when_open", "append"),
        )
    except ApiError as refused:
        if refused.status_code != 422:
            raise
        # Of this event, and for good: the workflow does not take what it says. Its detail quotes it.
        await release_connection(session)
        log.info("apps.phone.event_not_accepted", app=ctx.app, kind=event.kind)
        return AppPhoneEventReceipt(id=event.id, outcome="refused", reason="not_accepted")
    await release_connection(session)
    return AppPhoneEventReceipt(id=event.id, outcome=receipt.outcome)


async def report(
    session: AsyncSession, ctx: AppContext, sid: str, events: list[AppPhoneEvent], settings: Settings
) -> list[AppPhoneEventReceipt]:
    """One receipt per event, in the order sent. When one cannot be taken for a reason that may pass (a
    limit, the project), the receipts of those already committed are answered and the phone keeps the rest;
    with none committed, the request is refused."""
    device = await devices.of_session(session, ctx, sid)
    if device is None:
        raise ApiError(409, "Conflict", "register this phone first", extra={"code": "no_device"})
    files = await devices.app_files(session, ctx)
    run = _Run(
        ctx=ctx,
        settings=settings,
        declared=files.document.get("phone") or {},
        words=app_cards.translator(files.texts, ctx.installation.language),
        switched_on=frozenset(switch for switch, _word, _via in _KINDS.values() if getattr(device, switch)),
        device_id=device.id,
    )
    await release_connection(session)
    receipts: dict[int, AppPhoneEventReceipt] = {}
    # Oldest first, whatever order the phone sends: the first of a number is what its work item is made of.
    for position, event in sorted(enumerate(events), key=lambda one: (one[1].at, one[1].id)):
        try:
            receipts[position] = await _take(session, run, event)
        except Exception as failed:
            if not receipts:
                raise
            await session.rollback()
            # The class only: the message of an error may quote the event.
            log.warning("apps.phone.batch_stopped", app=ctx.app, error=type(failed).__name__)
            break
    return [receipts[position] for position in sorted(receipts)]
