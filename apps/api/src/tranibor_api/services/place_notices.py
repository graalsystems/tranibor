# SPDX-License-Identifier: Apache-2.0
"""A project is told of what happens in it, by a link (ADR 0294 §8): the outbox of its destinations.

`personal_notices` tells one person; this module tells a place several people read. It keeps the same
promises (ADR 0246):

- **`tell_project`** writes one row per destination in the act's own transaction, inside a savepoint: its
  failure is logged (`place_notice.queue_failed`) and the act commits. Nothing is sent from the act, and an
  activity replayed writes nothing twice.
- **A notice is references, one title and a link.** Its title is the caller's closed words and references.
  Its `line` carries the one free text, a work item's or a finding's title, which is `WITHHELD` when the
  work item is marked (ADR 0114 §6), read again at delivery. No caller has a parameter for an evidence, a
  question or a log.
- **`deliver_due`** is the API loop's: it sends each row due, and retries a failure with a growing delay,
  five attempts, then closes it `undelivered`: recorded, never silent.

A project has one destination today, `DEFAULT`: its `notify` connector, and `notify.emails` or
`notify.slack_channel`. Both are read at delivery: a channel corrected while a notice waits is the one used.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta
from typing import Any, Final, Literal

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_adapters import build
from tranibor_adapters.errors import NotReachableError
from tranibor_contracts import ProjectConfig
from tranibor_core import Message, utcnow
from tranibor_core.restricted import WITHHELD, is_marked

from ..db.models import Connector, HumanRequest, Organization, PlaceNotice, Project, WorkItem
from ..db.models.notices import MOOT, QUEUED, SENT, UNDELIVERED
from ..db.session import in_platform_scope, release_connection, session_scope
from ..logging import get_logger

log = get_logger("tranibor.place_notices")

#: The destination of a project that declares none: its `notify` connector.
DEFAULT: Final = "default"
MAX_ATTEMPTS: Final = 5
BACKOFF_S: Final = 60
BATCH: Final = 200
LEASE_S: Final = 300
Severity = Literal["info", "warning", "error", "success"]

#: What sends: `(kind, type, configuration, address, message)`.
Sender = Callable[[str, str, dict[str, Any], str, Message], Awaitable[None]]
_SENDERS: list[Sender] = []


def set_sender(sender: Sender | None) -> None:
    """For tests: a sender in place of the adapters'."""
    _SENDERS.clear()
    if sender is not None:
        _SENDERS.append(sender)


async def _send(
    kind: str, type_name: str, configuration: dict[str, Any], address: str, message: Message
) -> None:
    await build(kind, type_name, configuration).send(address, message)


# ───────────────────────────────── queueing ─────────────────────────────────────


async def tell_project(  # noqa: PLR0913 - a notice, field by field, keyword-only
    session: AsyncSession,
    project: Project,
    event: str,
    reference: str,
    *,
    title: str,
    line: str = "",
    url: str = "",
    severity: Severity = "info",
    item: WorkItem | None = None,
    request_id: str | None = None,
) -> bool:
    """Queue one notice for the project's destinations; whether one of them can be told. `line` is withheld
    when `item` is marked. `request_id` is the decision it asks for: decided before the delivery, the notice
    is `moot`. It never raises: a failure is logged and the caller's act goes on."""
    try:
        async with session.begin_nested(), in_platform_scope(session):
            stand = await _standing(session, project.id, event, reference, DEFAULT)
            if stand is not None:  # the activity is replayed: the answer it had
                return stand.status != UNDELIVERED
            refs = {"work_item_id": item.id if item is not None else None, "request_id": request_id}
            now = utcnow()
            notice = PlaceNotice(
                org_id=project.org_id,
                project_id=project.id,
                event=event,
                reference=reference,
                destination=DEFAULT,
                payload={
                    "title": title,
                    "line": WITHHELD if item is not None and is_marked(item) else line,
                    "url": url,
                    "severity": severity,
                    "refs": {name: value for name, value in refs.items() if value},
                },
                next_attempt_at=now,
            )
            reachable = await _connector(session, project.id) is not None
            if not reachable:
                _outcome(notice, "no_connector", now)
                _close(notice, UNDELIVERED, now)
            session.add(notice)
            await session.flush()
        return reachable
    except IntegrityError:
        return True  # another worker queued it first
    except Exception as error:  # a notice never fails the act
        log.warning("place_notice.queue_failed", notice=event, error=f"{type(error).__name__}: {error}"[:200])
        return False


async def _standing(
    session: AsyncSession, project_id: str, event: str, reference: str, destination: str
) -> PlaceNotice | None:
    return (
        await session.execute(
            select(PlaceNotice).where(
                PlaceNotice.project_id == project_id,
                PlaceNotice.event == event,
                PlaceNotice.reference == reference,
                PlaceNotice.destination == destination,
            )
        )
    ).scalar_one_or_none()


async def _connector(session: AsyncSession, project_id: str) -> Connector | None:
    return (
        await session.execute(
            select(Connector).where(Connector.project_id == project_id, Connector.kind == "notify")
        )
    ).scalar_one_or_none()


def _address(project: Project, connector: Connector) -> str:
    """The addresses for an e-mail connector, else the channel; empty, the connector's own target."""
    notify = ProjectConfig.model_validate(project.config).notify
    if connector.type == "email" and notify.emails:
        return ",".join(notify.emails)
    return notify.slack_channel or ""


# ───────────────────────────────── delivery ─────────────────────────────────────


def _outcome(notice: PlaceNotice, outcome: str, now: datetime, error: str | None = None) -> None:
    entry: dict[str, Any] = {"outcome": outcome, "at": now.isoformat()}
    if error:
        entry["error"] = error
    notice.outcomes = [*(notice.outcomes or []), entry]


def _close(notice: PlaceNotice, status: str, now: datetime) -> None:
    notice.status = status
    notice.closed_at = now


async def _words(session: AsyncSession, notice: PlaceNotice) -> Message | None:
    """What leaves now: nothing when the decision it asks for is taken, no title when its work item has been
    marked since."""
    payload = notice.payload
    refs = payload.get("refs") or {}
    if refs.get("request_id"):
        request = await session.get(HumanRequest, refs["request_id"])
        if request is None or request.decided_at is not None:
            return None
    if refs.get("work_item_id"):
        item = await session.get(WorkItem, refs["work_item_id"])
        if (item is None or is_marked(item)) and payload.get("line") != WITHHELD:
            notice.payload = payload = {**payload, "line": WITHHELD}
    return Message(
        title=str(payload["title"]),
        body=str(payload.get("line") or ""),
        url=str(payload["url"]) if payload.get("url") else None,
        severity=payload.get("severity") or "info",
    )


async def _deliver(session: AsyncSession, notice: PlaceNotice, now: datetime) -> str:
    """Send one notice: the state it closes in. Any error it raises is a failed attempt."""
    from ..secret_store import resolved_configuration
    from .egress import egress_scope

    message = await _words(session, notice)
    if message is None:
        return MOOT
    project = await session.get(Project, notice.project_id) if notice.project_id else None
    organisation = await session.get(Organization, notice.org_id)
    connector = await _connector(session, project.id) if project is not None else None
    if project is None or organisation is None or connector is None:
        _outcome(notice, "no_connector", now)
        return UNDELIVERED
    configuration = await resolved_configuration(
        session,
        notice.org_id,
        connector.kind,
        connector.type,
        connector.config,
        connector.secret_refs,
        connector.secret_ref,
    )
    sender = _SENDERS[0] if _SENDERS else _send
    try:
        async with egress_scope(session, organisation, "api", "project.notice"):
            await sender(connector.kind, connector.type, configuration, _address(project, connector), message)
    except NotReachableError:
        _outcome(notice, "not_reachable", now)
        return UNDELIVERED
    _outcome(notice, SENT, now)
    return SENT


async def deliver_due(session: AsyncSession, *, now: datetime | None = None) -> dict[str, int]:
    """One pass of the API's loop, at the platform scope: what each row became, counted.

    The rows due are claimed, leased and committed, so a second replica finds them taken; the lease is
    renewed before each one. Each is sent in a savepoint and committed at once, so one bad row neither
    blocks nor replays the others. Delivery is at least once, as `personal_notices.deliver_due` says."""
    now = now or utcnow()
    counts = {SENT: 0, MOOT: 0, UNDELIVERED: 0, "waiting": 0}
    due = (
        (
            await session.execute(
                select(PlaceNotice)
                .where(PlaceNotice.status == QUEUED, PlaceNotice.next_attempt_at <= now)
                .order_by(PlaceNotice.next_attempt_at)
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
    for notice in due:
        notice.next_attempt_at = max(now, utcnow()) + timedelta(seconds=LEASE_S)
        await release_connection(session)
        try:
            async with session.begin_nested():
                became = await _deliver(session, notice, now)
                _close(notice, became, now)
        except Exception as error:
            reason = type(error).__name__
            await session.refresh(notice)
            log.warning("place_notice.failed", notice=notice.event, error=f"{reason}: {error}"[:200])
            became = _failed(notice, reason, now)
        counts[became] += 1
        await release_connection(session)
    return counts


def _failed(notice: PlaceNotice, reason: str, now: datetime) -> str:
    _outcome(notice, "failed", now, reason)
    notice.attempts += 1
    if notice.attempts >= MAX_ATTEMPTS:
        _close(notice, UNDELIVERED, now)
        return UNDELIVERED
    notice.next_attempt_at = now + timedelta(seconds=BACKOFF_S * 2 ** (notice.attempts - 1))
    return "waiting"


async def forget_old(session: AsyncSession, *, now: datetime | None = None, days: int = 30) -> int:
    """Delete the rows closed more than `days` days ago, as the personal ones."""
    cutoff = (now or utcnow()) - timedelta(days=days)
    old = (await session.execute(select(PlaceNotice).where(PlaceNotice.closed_at < cutoff))).scalars().all()
    for notice in old:
        await session.delete(notice)
    await session.flush()
    return len(old)


async def run_pass(*, now: datetime | None = None) -> None:
    """What the API's loop runs each minute, each step in a scope of its own."""
    for step in (deliver_due, forget_old):
        try:
            async with session_scope(orgs="*") as session:
                await step(session, now=now)
        except Exception as error:
            log.warning(
                "place_notice.pass_failed", step=step.__name__, error=f"{type(error).__name__}: {error}"[:200]
            )
